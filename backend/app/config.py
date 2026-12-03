"""Settings and model definitions."""
import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]
load_dotenv(ROOT / ".env")


@dataclass(frozen=True)
class ModelSpec:
    model_id: str
    params: dict = field(default_factory=dict)
    # List price in USD per million tokens, used only to *estimate* cost.
    # Source: console.groq.com/docs/models, checked 1 Dec 2026.
    input_price: float = 0.0
    output_price: float = 0.0

    def estimated_cost(self, prompt_tokens: int, completion_tokens: int) -> float:
        return (prompt_tokens * self.input_price
                + completion_tokens * self.output_price) / 1_000_000


MODELS = {
    "small": ModelSpec("openai/gpt-oss-20b",
                       {"reasoning_effort": "low", "include_reasoning": False},
                       0.075, 0.30),
    "large": ModelSpec("openai/gpt-oss-120b",
                       {"reasoning_effort": "medium", "include_reasoning": False},
                       0.15, 0.60),
    "second": ModelSpec("qwen/qwen3.8-27b",
                        {"reasoning_effort": "none", "reasoning_format": "hidden"},
                        0.80, 4.00),
}


@dataclass(frozen=True)
class Settings:
    api_key: str = field(default_factory=lambda: os.getenv("GROQ_API_KEY", ""))
    base_url: str = "https://api.groq.com/openai/v1"
    db_path: Path = ROOT / "data" / "neuroroute.db"
    max_completion_tokens: int = 2048
    # A reply cut off at the cap is retried once with this larger cap. The cache
    # key still uses the normal cap, so the other cached answers stay valid.
    retry_max_completion_tokens: int = 4096
    timeout_s: float = 60.0
    max_attempts: int = 4
    max_wait_s: float = 65.0  # longer rate-limit waits are reported, not slept through
