"""Recover answers that Groq rejected only because of a duplicated "value" key.

On some questions gpt-oss-20b writes the key twice, a number and then the same
number as a string: ..."value":0.64815,"value":"0.64815"... Groq's strict
schema check rejects that, but the answer itself is fine. We read the text Groq
returns as `failed_generation`, keep the first occurrence of a repeated key,
and accept the result only if the repeats agree and the whole solution then
validates. Anything else stays rejected.
"""
import json
import math

from pydantic import ValidationError

from ..schemas import ModelSolution


class _Conflict(Exception):
    pass


def _same(a, b) -> bool:
    if a == b:
        return True
    try:
        return math.isclose(float(a), float(b), rel_tol=1e-9)
    except (TypeError, ValueError):
        return False


def _first_wins(pairs):
    out = {}
    for key, value in pairs:
        if key in out:
            if not _same(out[key], value):
                raise _Conflict(key)
            continue
        out[key] = value
    return out


def salvage(raw: str) -> ModelSolution | None:
    """`raw` is the body of Groq's 400 response (the cache keeps its first 2000 chars)."""
    try:
        generated = (json.loads(raw).get("error") or {}).get("failed_generation")
        if not isinstance(generated, str):
            return None
        return ModelSolution.model_validate(
            json.loads(generated, object_pairs_hook=_first_wins))
    except (ValueError, AttributeError, _Conflict, ValidationError):
        return None
