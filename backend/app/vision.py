"""Read a question from a picture (photo of a textbook page, screenshot, handwriting).

This only turns an image into text. The text is shown to the user to check and edit, and
is then solved by the normal router. It is not part of the routing rules, it is not in
FROZEN.json, and no reported result uses it.

Why the user must check it: if the model misreads a number, the verifiers cannot notice,
because they only see the misread question. The route would be consistent and wrong.
"""
import json
import re
import time

import httpx
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .config import MODELS
from .llm import ModelUnavailable, NotConfigured, QuotaExhausted

# Groq accepts base64 images up to 4 MB in a request.
MAX_DATA_URL_CHARS = 4_000_000
DATA_URL = re.compile(r"^data:image/(png|jpeg|webp);base64,[A-Za-z0-9+/=]+$")

PROMPT = """Read the physics or mathematics problem in the image.
Copy the question text exactly, keeping every number, unit and symbol as written.
Do not solve it. Do not fix or guess anything you cannot read: set "unreadable" to true instead.
Also suggest what the question asks for: one entry per requested quantity, with a short
lowercase name using underscores (such as speed, final_velocity) and a plain-text unit
(such as m/s, kg, J, dimensionless).
Set "numeric" to false if the answer is not a number with a unit: a multiple-choice question,
a proof or explanation, or a problem whose values are only given in a figure.
Reply with JSON only, in this shape:
{"question": "...", "answer_fields": [{"name": "...", "unit": "..."}], "unreadable": false, "numeric": true}"""


class ExtractRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    image: str = Field(max_length=MAX_DATA_URL_CHARS)


class SuggestedField(BaseModel):
    name: str
    unit: str


class Extraction(BaseModel):
    question: str = ""
    answer_fields: list[SuggestedField] = Field(default_factory=list)
    unreadable: bool = False
    numeric: bool = True


class ExtractResponse(BaseModel):
    question: str
    answer_fields: list[SuggestedField]
    unreadable: bool
    numeric: bool = True
    model: str
    tokens: int
    latency_ms: int


class BadImage(ValueError):
    """The upload is not a supported image."""


def parse_reply(text: str) -> Extraction:
    """The model is asked for bare JSON; tolerate a code fence or stray words around it."""
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        raise ModelUnavailable("the vision model did not return JSON")
    try:
        data = Extraction.model_validate(json.loads(text[start:end + 1]))
    except (ValueError, ValidationError) as exc:
        raise ModelUnavailable("the vision model returned an unusable reply") from exc
    data.question = data.question.strip()
    data.answer_fields = [SuggestedField(name=f.name.strip(), unit=f.unit.strip())
                          for f in data.answer_fields if f.name.strip() and f.unit.strip()]
    return data


async def extract(client, image: str) -> ExtractResponse:
    """`client` is the app's GroqClient (settings, test transport and the call log)."""
    if not DATA_URL.match(image):
        raise BadImage("Use a PNG, JPEG or WebP image.")
    settings = client.settings
    if not settings.api_key:
        raise NotConfigured("GROQ_API_KEY is empty. Add it to .env")
    spec = MODELS["second"]  # qwen/qwen3.8-27b: a Groq model that reads images
    payload = {
        "model": spec.model_id, "temperature": 0, "max_completion_tokens": 1024,
        "messages": [{"role": "user", "content": [
            {"type": "text", "text": PROMPT},
            {"type": "image_url", "image_url": {"url": image}}]}],
        **spec.params,
    }
    start = time.perf_counter()
    try:
        async with httpx.AsyncClient(base_url=settings.base_url, timeout=settings.timeout_s,
                                     transport=client._transport) as http:
            response = await http.post(
                "/chat/completions", json=payload,
                headers={"Authorization": f"Bearer {settings.api_key}"})
    except httpx.HTTPError as exc:
        raise ModelUnavailable(f"{spec.model_id}: {type(exc).__name__}") from exc
    latency = round((time.perf_counter() - start) * 1000)

    code = response.status_code
    if code in (401, 403):
        raise NotConfigured(f"Groq rejected the request ({code}). Check your API key and model access.")
    if code == 429:
        try:
            wait = float(response.headers.get("retry-after", 5))
        except ValueError:
            wait = 5.0
        raise QuotaExhausted(spec.model_id, wait)
    if code != 200:
        raise ModelUnavailable(f"{spec.model_id}: HTTP {code}: {response.text[:300]}")
    try:
        body = response.json()
        text = body["choices"][0]["message"].get("content") or ""
        usage = body.get("usage") or {}
    except (ValueError, KeyError, IndexError, TypeError) as exc:
        raise ModelUnavailable(f"{spec.model_id}: unreadable response") from exc

    tokens = usage.get("prompt_tokens", 0) + usage.get("completion_tokens", 0)
    client.store.log_call(spec.model_id, tokens, latency)
    found = parse_reply(text)
    if not found.question:
        found.unreadable = True
    return ExtractResponse(question=found.question, answer_fields=found.answer_fields,
                           unreadable=found.unreadable, numeric=found.numeric, model=spec.model_id,
                           tokens=tokens, latency_ms=latency)
