"""Shared data formats for the router, the model client and the API."""
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class Strict(BaseModel):
    # extra="forbid" becomes additionalProperties: false, required by strict mode.
    model_config = ConfigDict(extra="forbid")


# ---- What a solver model must return (every field is required) ----
class Variable(Strict):
    name: str
    value: float
    unit: str


class ModelAnswer(Strict):
    name: str
    expression: str
    variables: list[Variable]
    value: float
    unit: str


class ModelSolution(Strict):
    answers: list[ModelAnswer]


# ---- API request and response ----
class AnswerField(Strict):
    name: str
    unit: str


class SolveRequest(Strict):
    question: str = Field(min_length=1, max_length=4000)
    domain: Literal["physics", "math"] | None = None
    answer_fields: list[AnswerField] = Field(default_factory=list)
    reliability_target: float = Field(default=0.9, ge=0.5, le=0.99)


class RouteStep(Strict):
    node: str
    result: Literal["ok", "pass", "fail", "not_applicable", "error"]
    tokens: int = 0
    latency_ms: int = 0
    cached: bool = False
    detail: str = ""
    est_cost_usd: float = 0.0


class Totals(Strict):
    tokens: int = 0
    latency_ms: int = 0
    est_cost_usd: float = 0.0


class SolveResponse(Strict):
    run_id: str
    answers: list[ModelAnswer]
    status: Literal["checked", "likely", "unverified"]
    route: list[RouteStep]
    totals: Totals


# ---- Result of one model call ----
class LLMResult(Strict):
    model: str
    solution: ModelSolution | None = None
    error: str | None = None
    raw: str = ""
    prompt_tokens: int = 0
    completion_tokens: int = 0
    latency_ms: int = 0  # latency of the original API request, kept on cache hits
    cached: bool = False
    # True when the answer was recovered from a rejected reply (see llm/salvage.py).
    salvaged: bool = False
    # True when a reply cut off at the normal cap was re-run with a larger cap.
    retried: bool = False

    @property
    def total_tokens(self) -> int:
        return self.prompt_tokens + self.completion_tokens
