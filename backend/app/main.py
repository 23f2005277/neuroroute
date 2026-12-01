"""NeuroRoute API. Run from the backend folder: uvicorn app.main:app --reload"""
from functools import lru_cache

from fastapi import Depends, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware

from . import router
from .llm import GroqClient, NotConfigured
from .schemas import SolveRequest, SolveResponse

app = FastAPI(title="NeuroRoute")
app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:5173"],
                   allow_methods=["GET", "POST"], allow_headers=["Content-Type"])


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
