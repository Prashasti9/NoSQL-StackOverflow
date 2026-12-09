"""Build a QueryEngine wired to the real services from .env settings."""

from __future__ import annotations

import os

from dotenv import load_dotenv

from .engine import MODEL, QueryEngine


def groq_llm(model: str = MODEL):
    from groq import Groq

    client = Groq(api_key=os.getenv("GROQ_API_KEY"))

    def call(system: str, user: str) -> str:
        resp = client.chat.completions.create(
            model=model,
            messages=[{"role": "system", "content": system},
                      {"role": "user", "content": user}],
            temperature=0.1,
            max_tokens=512,
        )
        return resp.choices[0].message.content.strip()

    return call


def build_engine() -> QueryEngine:
    load_dotenv()

    mongo_col = neo4j_driver = cache = None

    if os.getenv("MONGO_URI"):
        from pymongo import MongoClient
        mongo_col = MongoClient(os.getenv("MONGO_URI"))[
            os.getenv("MONGO_DB", "stackoverflow")]["questions"]

    if os.getenv("NEO4J_URI"):
        from neo4j import GraphDatabase
        neo4j_driver = GraphDatabase.driver(
            os.getenv("NEO4J_URI"),
            auth=(os.getenv("NEO4J_USER", "neo4j"), os.getenv("NEO4J_PASSWORD")),
        )

    try:
        import redis
        r = redis.Redis(host=os.getenv("REDIS_HOST", "localhost"),
                        port=int(os.getenv("REDIS_PORT", 6379)),
                        socket_connect_timeout=2)
        r.ping()
        cache = r
    except Exception:
        cache = None  # engine still works without a cache, just slower

    return QueryEngine(
        llm=groq_llm(),
        mongo_collection=mongo_col,
        neo4j_driver=neo4j_driver,
        cache=cache,
        cache_ttl=int(os.getenv("NLQ_CACHE_TTL", 3600)),
    )
