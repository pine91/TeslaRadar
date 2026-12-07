"""TeslaRadar FastAPI dashboard and research API."""

import argparse
import hashlib
import json
import logging
import os
import secrets
from contextlib import asynccontextmanager
from pathlib import Path
from threading import Lock
from time import monotonic, perf_counter
from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import Depends, FastAPI, HTTPException, Response, Security
from fastapi.responses import FileResponse, JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, StringConstraints

import store
from agent import analyze
from research import answer

STATIC = Path(__file__).resolve().parent / "static"
LIVE_CACHE_SECONDS = 180
live_lock = Lock()
live_cache = {}
LOGGER = logging.getLogger(__name__)
bearer = HTTPBearer(auto_error=False)


@asynccontextmanager
async def lifespan(application):
    if os.getenv("DATABASE_URL"):
        store.initialize()
    yield


app = FastAPI(title="TeslaRadar", version="2.0.0", lifespan=lifespan)


@app.middleware("http")
async def response_metadata(request, call_next):
    started = perf_counter()
    response = await call_next(request)
    duration = (perf_counter() - started) * 1000
    response.headers["Server-Timing"] = f"app;dur={duration:.1f}"
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    if request.url.path not in {"/docs", "/redoc"}:
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'"
        )
    LOGGER.info("%s %s %d %.1fms", request.method, request.scope["route"].path
                if "route" in request.scope else "unmatched", response.status_code, duration)
    return response


def snapshot(mode, synthesize=True):
    if mode == "demo":
        return analyze(mode), False
    with live_lock:
        expires, result = live_cache.get(synthesize, (0, None))
        if result is not None and monotonic() < expires:
            return result, True
        result = analyze(mode, synthesize=synthesize)
        ttl = LIVE_CACHE_SECONDS if result["status"] != "unavailable" else 30
        live_cache[synthesize] = (monotonic() + ttl, result)
        return result, False


def principal(credential: Annotated[HTTPAuthorizationCredentials | None, Security(bearer)]):
    if credential:
        token = hashlib.sha256(credential.credentials.encode()).hexdigest()
        for owner, digest in json.loads(os.getenv("RADAR_TOKEN_HASHES") or "{}").items():
            if owner and owner != "public" and secrets.compare_digest(digest, token):
                return owner
    raise HTTPException(401, "Valid bearer token required", headers={"WWW-Authenticate": "Bearer"})


def database_required():
    if not os.getenv("DATABASE_URL"):
        raise HTTPException(503, "DATABASE_URL is required for research and history")


class ResearchQuestion(BaseModel):
    question: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=500)]
    include_live: bool = False


@app.get("/", include_in_schema=False)
def home():
    return FileResponse(STATIC / "index.html")


@app.get("/app.js", include_in_schema=False)
def javascript():
    return FileResponse(STATIC / "app.js", media_type="text/javascript")


@app.get("/style.css", include_in_schema=False)
def stylesheet():
    return FileResponse(STATIC / "style.css", media_type="text/css")


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/api/v1/analysis")
def analysis(response: Response, mode: Literal["demo", "live"] = "demo"):
    result, cached = snapshot(mode)
    headers = {"X-Radar-Cache": "hit" if cached else "miss"}
    if result["status"] == "unavailable":
        return JSONResponse(result, status_code=503, headers=headers)
    response.headers.update(headers)
    return result


@app.post("/api/v1/research", status_code=201)
def research(data: ResearchQuestion, owner: Annotated[str, Depends(principal)],
             _: Annotated[None, Depends(database_required)]):
    started = perf_counter()
    live, cached = snapshot("live", synthesize=False) if data.include_live else (None, False)
    result = answer(owner, data.question, live)
    result["telemetry"].update({"elapsed_ms": round((perf_counter() - started) * 1000, 1),
                                "live_cache_hit": cached})
    run_id = uuid4()
    result["id"] = str(run_id)
    store.save_run(owner, run_id, result)
    return result


@app.get("/api/v1/runs")
def runs(owner: Annotated[str, Depends(principal)], _: Annotated[None, Depends(database_required)]):
    return store.list_runs(owner)


@app.get("/api/v1/runs/{run_id}")
def run(run_id: UUID, owner: Annotated[str, Depends(principal)],
        _: Annotated[None, Depends(database_required)]):
    row = store.get_run(owner, run_id)
    if row is None:
        raise HTTPException(404, "Run not found")
    return row["payload"]


if __name__ == "__main__":
    import uvicorn

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=3000)
    args = parser.parse_args()
    uvicorn.run(app, host=args.host, port=args.port, access_log=False)
