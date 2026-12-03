"""Groq client with caching, retries and quota tracking."""
import asyncio
import hashlib
import json
import time

import httpx
from pydantic import ValidationError

from ..config import MODELS, ModelSpec, Settings
from ..schemas import AnswerField, LLMResult, ModelSolution
from .prompts import PROMPT_VERSION, build_messages
from .salvage import salvage
from .store import Store


class LLMError(Exception):
    """Base class for failures the router must handle."""


class NotConfigured(LLMError):
    """Missing or rejected API key."""


class QuotaExhausted(LLMError):
    def __init__(self, model: str, retry_after: float):
        super().__init__(f"{model}: rate limit, retry after {retry_after:.0f}s")
        self.retry_after = retry_after


class ModelUnavailable(LLMError):
    """The model could not be reached or refused the request."""


def solution_schema(fields: list[AnswerField] | None = None) -> dict:
    def strip_titles(node):
        if isinstance(node, dict):
            return {k: strip_titles(v) for k, v in node.items() if k != "title"}
        if isinstance(node, list):
            return [strip_titles(v) for v in node]
        return node

    schema = strip_titles(ModelSolution.model_json_schema())
    if fields:  # the model can only use the requested answer names
        schema["$defs"]["ModelAnswer"]["properties"]["name"]["enum"] = [
            f.name for f in fields]
    return schema


class GroqClient:
    def __init__(self, settings: Settings | None = None,
                 transport: httpx.AsyncBaseTransport | None = None,
                 sleep=asyncio.sleep):
        self.settings = settings or Settings()
        self.store = Store(self.settings.db_path)
        self._transport = transport
        self._sleep = sleep
        self._limits: dict[str, dict] = {}

    def _payload(self, spec: ModelSpec, question: str,
                 fields: list[AnswerField]) -> dict:
        return {
            "model": spec.model_id,
            "messages": build_messages(question, fields),
            "temperature": 0,
            "max_completion_tokens": self.settings.max_completion_tokens,
            "response_format": {
                "type": "json_schema",
                "json_schema": {"name": "solution", "strict": True,
                                "schema": solution_schema(fields)},
            },
            **spec.params,
        }

    @staticmethod
    def cache_key(payload: dict) -> str:
        blob = json.dumps({"v": PROMPT_VERSION, "payload": payload}, sort_keys=True)
        return hashlib.sha256(blob.encode()).hexdigest()

    def quota(self, model_key: str) -> dict:
        """Latest rate-limit headers plus our own 24-hour token count."""
        model = MODELS[model_key].model_id
        return {**self._limits.get(model, {}),
                "tokens_last_24h": self.store.tokens_last_24h(model)}

    def cached(self, model_key: str, question: str,
               fields: list[AnswerField] | None = None) -> LLMResult | None:
        """Return a saved result without ever calling the API."""
        payload = self._payload(MODELS[model_key], question, fields or [])
        hit = self.store.get(self.cache_key(payload))
        if hit is None:
            return None
        return LLMResult.model_validate_json(hit).model_copy(update={"cached": True})

    async def solve(self, model_key: str, question: str,
                    fields: list[AnswerField] | None = None,
                    use_cache: bool = True) -> LLMResult:
        payload = self._payload(MODELS[model_key], question, fields or [])
        key = self.cache_key(payload)
        if use_cache and (hit := self.store.get(key)):
            return LLMResult.model_validate_json(hit).model_copy(
                update={"cached": True})
        if not self.settings.api_key:
            raise NotConfigured("GROQ_API_KEY is empty. Add it to .env")
        result = await self._request(payload)
        if result.error == "truncated":
            result = await self._retry_truncated(payload, result)
        # Model replies are cached, including rejected output, so evaluations
        # count them. Network and quota failures raise and are never cached.
        self.store.put(key, result.model_dump_json())
        return result

    async def retry_truncated(self, model_key: str, question: str,
                              fields: list[AnswerField] | None = None) -> LLMResult | None:
        """Re-run one cached reply that was cut off, and replace it under the same key.

        Returns None if there is no cached truncated reply for this question."""
        payload = self._payload(MODELS[model_key], question, fields or [])
        key = self.cache_key(payload)
        hit = self.store.get(key)
        first = LLMResult.model_validate_json(hit) if hit else None
        if first is None or first.error != "truncated" or first.retried:
            return None
        if not self.settings.api_key:
            raise NotConfigured("GROQ_API_KEY is empty. Add it to .env")
        result = await self._retry_truncated(payload, first)
        self.store.put(key, result.model_dump_json())
        return result

    async def _retry_truncated(self, payload: dict, first: LLMResult) -> LLMResult:
        """One retry with a bigger cap. Tokens and time of both tries are added up,
        so the cost reported for this question is what it really took."""
        bigger = self.settings.retry_max_completion_tokens
        if bigger <= payload["max_completion_tokens"]:
            return first
        second = await self._request({**payload, "max_completion_tokens": bigger})
        return second.model_copy(update={
            "retried": True,
            "prompt_tokens": first.prompt_tokens + second.prompt_tokens,
            "completion_tokens": first.completion_tokens + second.completion_tokens,
            "latency_ms": first.latency_ms + second.latency_ms})

    async def _request(self, payload: dict) -> LLMResult:
        model = payload["model"]
        headers = {"Authorization": f"Bearer {self.settings.api_key}"}
        problem = ""
        async with httpx.AsyncClient(base_url=self.settings.base_url,
                                     timeout=self.settings.timeout_s,
                                     transport=self._transport) as http:
            for attempt in range(self.settings.max_attempts):
                last = attempt == self.settings.max_attempts - 1
                start = time.perf_counter()
                try:
                    response = await http.post("/chat/completions",
                                               json=payload, headers=headers)
                except httpx.HTTPError as exc:
                    problem = type(exc).__name__
                    if not last:
                        await self._sleep(2 ** attempt)
                    continue
                latency = round((time.perf_counter() - start) * 1000)
                self._remember_limits(model, response.headers)
                code = response.status_code

                if code == 200:
                    return self._parse(model, response, latency)
                if code in (401, 403):
                    raise NotConfigured(f"Groq rejected the request ({code}). "
                                        "Check your API key and model access.")
                if code == 429:
                    wait = _number(response.headers.get("retry-after"), 2 ** attempt)
                    if wait > self.settings.max_wait_s or last:
                        raise QuotaExhausted(model, wait)
                    await self._sleep(wait)
                    continue
                if code >= 500:
                    problem = f"HTTP {code}"
                    if not last:
                        await self._sleep(2 ** attempt)
                    continue
                if code == 400 and "json_validate_failed" in response.text:
                    solution = salvage(response.text)
                    if solution is not None:
                        return LLMResult(model=model, solution=solution, salvaged=True,
                                         raw=response.text[:2000], latency_ms=latency)
                    return LLMResult(model=model, error="invalid_output_rejected",
                                     raw=response.text[:2000], latency_ms=latency)
                raise ModelUnavailable(f"{model}: HTTP {code}: {response.text[:300]}")
        raise ModelUnavailable(f"{model}: gave up after retries ({problem})")

    def _parse(self, model: str, response: httpx.Response,
               latency: int) -> LLMResult:
        try:
            body = response.json()
            choice = body["choices"][0]
            raw = choice["message"].get("content") or ""
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise ModelUnavailable(f"{model}: unreadable response") from exc
        usage = body.get("usage") or {}
        result = LLMResult(model=model, raw=raw, latency_ms=latency,
                           prompt_tokens=usage.get("prompt_tokens", 0),
                           completion_tokens=usage.get("completion_tokens", 0))
        self.store.log_call(model, result.total_tokens, latency)
        if choice.get("finish_reason") == "length":
            result.error = "truncated"
            return result
        try:
            result.solution = ModelSolution.model_validate_json(raw)
        except ValidationError:
            result.error = "invalid_output"
        return result

    def _remember_limits(self, model: str, headers: httpx.Headers) -> None:
        found = {name.removeprefix("x-ratelimit-").replace("-", "_"): value
                 for name, value in headers.items()
                 if name.startswith("x-ratelimit-")}
        if found:
            self._limits[model] = found


def _number(text: str | None, default: float) -> float:
    try:
        return float(text)
    except (TypeError, ValueError):
        return float(default)
