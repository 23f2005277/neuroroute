"""NeuroRoute API. Run from the backend folder: uvicorn app.main:app --reload"""
import os
from functools import lru_cache

from fastapi import Depends, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware

from . import router
from .config import ROOT
from .llm import GroqClient, NotConfigured
from .router.gate import Calibration
from .schemas import SolveRequest, SolveResponse

app = FastAPI(title="NeuroRoute")
# Allowed browser origins. Deployed: set CORS_ORIGINS to the frontend URL (comma-separated).
# CORS_ORIGIN_REGEX is optional, e.g. for Vercel preview URLs.
_origins = [o.strip().rstrip("/") for o in
            os.getenv("CORS_ORIGINS", "http://localhost:5173").split(",") if o.strip()]
app.add_middleware(CORSMiddleware, allow_origins=_origins,
                   allow_origin_regex=os.getenv("CORS_ORIGIN_REGEX") or None,
                   allow_methods=["GET", "POST"], allow_headers=["Content-Type"])


# Load the calibration table if one has been built. Missing file is fine:
# the router then falls back to the hard-coded thresholds.
_calibration_path = ROOT / "data" / "calibration.json"
if _calibration_path.exists():
    router.graph.CALIBRATION = Calibration.from_json(_calibration_path)


@lru_cache
def get_client() -> GroqClient:
    return GroqClient()


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/solve", response_model=SolveResponse)
async def solve(request: SolveRequest, client: GroqClient = Depends(get_client)):
    try:
        return await router.solve(request, client)
    except NotConfigured as exc:
        raise HTTPException(503, str(exc))
    except router.NoModelAvailable as exc:
        raise HTTPException(503, {"message": str(exc),
                                  "route": [s.model_dump() for s in exc.route]})
