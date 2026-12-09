"""REST API for natural-language queries.

    uvicorn nlq.api:app --reload
    curl -X POST localhost:8000/ask -H 'Content-Type: application/json' \
         -d '{"question": "Which tags appear most often with python?"}'
"""

from __future__ import annotations

from typing import Literal, Optional

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from .engine import QueryEngine


class AskRequest(BaseModel):
    question: str = Field(..., min_length=3, max_length=500)
    database: Optional[Literal["mongodb", "neo4j"]] = Field(
        None, description="Skip the router and force a database.")
    use_cache: bool = True


class AskResponse(BaseModel):
    question: str
    database: str
    route_reason: str
    query: Optional[str]
    rows: list
    insight: str
    error: Optional[str]
    cached: bool


def create_app(engine: Optional[QueryEngine] = None) -> FastAPI:
    app = FastAPI(
        title="Stack Overflow NL Query API",
        description="Ask questions in English; they are routed to MongoDB or Neo4j, "
                    "run, summarised, and cached in Redis.",
        version="1.0",
    )
    state = {"engine": engine}

    def get_engine() -> QueryEngine:
        if state["engine"] is None:
            from .clients import build_engine
            state["engine"] = build_engine()
        return state["engine"]

    @app.get("/health")
    def health():
        e = get_engine()
        return {
            "mongodb": e.mongo_collection is not None,
            "neo4j": e.neo4j_driver is not None,
            "redis_cache": e.cache is not None,
            **e.stats,
        }

    @app.post("/ask", response_model=AskResponse)
    def ask(req: AskRequest):
        try:
            return get_engine().ask(req.question, use_cache=req.use_cache,
                                    database=req.database)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))

    return app


app = create_app()
