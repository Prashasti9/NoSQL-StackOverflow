"""Natural-language query engine.

question ──► router (LLM intent classification) ──► MongoDB or Neo4j
         ──► LLM query generation (schema-grounded) ──► guarded execution
         ──► LLM insight ──► answer, cached in Redis

All external services are injected, so the engine can be tested with fakes.
"""

from __future__ import annotations

import ast
import hashlib
import json
import re
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

MODEL = "llama-3.3-70b-versatile"
CACHE_PREFIX = "nlq:v1:"
DEFAULT_TTL = 3600  # seconds

# ── Prompts (schema-grounded) ────────────────────────────────────────────────

GRAPH_SCHEMA = """Nodes        : User {id}
             | Question {id, title, score, creation_date, is_closed}
             | Answer   {id, score, creation_date}
             | Tag      {name}
Relationships: (User)-[:ASKED]->(Question)
               (User)-[:ANSWERED]->(Question)
               (User)-[:PROVIDED]->(Answer)
               (Answer)-[:ANSWERS]->(Question)
               (Question)-[:TAGGED]->(Tag)
               (Tag)-[:CO_OCCURS_WITH {weight}]-(Tag)"""

DOC_SCHEMA = """Collection: stackoverflow.questions
{
  _id, title, body, score, creation_date, closed_date, is_closed,
  owner_user_id, tags: [str], answer_count, top_answer_score,
  answers: [{ answer_id, owner_user_id, score, creation_date }]
}"""

ROUTER_SYSTEM = f"""You route questions about a Stack Overflow dataset (2008-2016)
to the database best suited to answer them.

"neo4j"   - graph database. Best for relationships and connections: which tags
            appear together, who answers whose questions, experts linked to
            tags, paths between users, communities, neighbourhoods.
            Schema:
{GRAPH_SCHEMA}

"mongodb" - document database. Best for counts, totals, averages, rankings,
            trends over time, distributions and rates over questions.
            Schema:
{DOC_SCHEMA}

Return ONLY JSON: {{"database": "neo4j" | "mongodb", "reason": "<one short sentence>"}}"""

CYPHER_SYSTEM = f"""You are a Neo4j Cypher expert.

Graph schema:
{GRAPH_SCHEMA}

Rules:
- Return ONLY the Cypher query, no explanation, no markdown fences.
- Read-only: never use CREATE, MERGE, DELETE, SET, REMOVE, DROP or LOAD CSV.
- Always end with LIMIT 10 unless the question specifies otherwise.
- Use elementId() instead of id() for node comparison."""

MONGO_SYSTEM = f"""You are a MongoDB aggregation expert.

{DOC_SCHEMA}

Rules:
- Return ONLY a JSON array that is a valid aggregation pipeline.
- No explanation, no markdown fences, no variable assignment.
- Never use $out or $merge.
- Always include a $limit of 10 at the end."""

INSIGHT_SYSTEM = """You are a data analyst summarising query results
from a Stack Overflow dataset (2008-2016).
Given a question and its results, write 2-3 sentences of plain-English insight.
Be specific: mention actual values from the results. If the results are empty
or contain an error, say so plainly instead of guessing.
No bullet points, no headers, just concise prose."""

# ── Guards ───────────────────────────────────────────────────────────────────

_CYPHER_WRITE = re.compile(
    r"\b(CREATE|MERGE|DELETE|DETACH|SET|REMOVE|DROP|LOAD\s+CSV|FOREACH)\b"
    r"|\bCALL\s+(dbms|db\.create|apoc\.(create|merge|refactor|periodic))",
    re.IGNORECASE,
)
_MONGO_WRITE_STAGES = {"$out", "$merge"}

# Cheap keyword fallback, used only if the LLM router returns something unusable.
_GRAPH_HINTS = re.compile(
    r"\b(co-?occur\w*|together|alongside|connect\w*|path|hops?|relationship\w*|"
    r"network|neighbou?rhood|communit\w+|cluster\w*|bridge|linked|both)\b",
    re.IGNORECASE,
)


class UnsafeQueryError(ValueError):
    """Raised when generated query would write to a database."""


def strip_fences(text: str) -> str:
    text = text.strip()
    m = re.match(r"^```[a-zA-Z]*\s*\n?(.*?)\n?```$", text, re.DOTALL)
    return m.group(1).strip() if m else text


def check_cypher(cypher: str) -> str:
    cypher = strip_fences(cypher)
    if _CYPHER_WRITE.search(cypher):
        raise UnsafeQueryError("Generated Cypher contains a write clause; refused.")
    return cypher


def parse_pipeline(text: str) -> list:
    """Parse an LLM-written pipeline without eval(): JSON first, then Python literal."""
    text = strip_fences(text)
    try:
        pipeline = json.loads(text)
    except json.JSONDecodeError:
        pipeline = ast.literal_eval(text)  # literals only, no code execution
    if not isinstance(pipeline, list) or not all(isinstance(s, dict) for s in pipeline):
        raise ValueError("Pipeline must be a list of stage objects.")
    for stage in pipeline:
        bad = _MONGO_WRITE_STAGES.intersection(stage)
        if bad:
            raise UnsafeQueryError(f"Pipeline uses write stage {sorted(bad)}; refused.")
    return pipeline


def cache_key(question: str) -> str:
    normalised = " ".join(question.lower().split()).rstrip("?.! ")
    return CACHE_PREFIX + hashlib.sha256(normalised.encode()).hexdigest()[:32]


def _jsonable(value: Any) -> Any:
    return json.loads(json.dumps(value, default=str))


# ── Engine ───────────────────────────────────────────────────────────────────

LLM = Callable[[str, str], str]  # (system_prompt, user_prompt) -> text


@dataclass
class QueryEngine:
    llm: LLM
    mongo_collection: Any = None
    neo4j_driver: Any = None
    cache: Any = None            # redis.Redis-compatible: get / setex
    cache_ttl: int = DEFAULT_TTL
    max_rows: int = 10
    stats: dict = field(default_factory=lambda: {"cache_hits": 0, "cache_misses": 0})

    # step 1 — route
    def route(self, question: str) -> tuple[str, str]:
        raw = self.llm(ROUTER_SYSTEM, question)
        try:
            data = json.loads(strip_fences(raw))
            db = str(data.get("database", "")).lower()
            if db in ("neo4j", "mongodb"):
                return db, str(data.get("reason", ""))
        except (json.JSONDecodeError, AttributeError):
            pass
        db = "neo4j" if _GRAPH_HINTS.search(question) else "mongodb"
        return db, "LLM router output unusable; keyword fallback used."

    # step 2 — generate + execute
    def run_neo4j(self, question: str) -> tuple[str, list]:
        cypher = check_cypher(self.llm(CYPHER_SYSTEM, question))
        if self.neo4j_driver is None:
            raise RuntimeError("Neo4j is not configured.")
        with self.neo4j_driver.session(default_access_mode="READ") as s:
            rows = [dict(r) for r in s.run(cypher)]
        return cypher, rows[: self.max_rows]

    def run_mongo(self, question: str) -> tuple[str, list]:
        text = self.llm(MONGO_SYSTEM, question)
        pipeline = parse_pipeline(text)
        if self.mongo_collection is None:
            raise RuntimeError("MongoDB is not configured.")
        rows = list(self.mongo_collection.aggregate(pipeline, allowDiskUse=True))
        return json.dumps(pipeline), rows[: self.max_rows]

    # step 3 — insight
    def summarise(self, question: str, rows: list, error: Optional[str]) -> str:
        if error:
            body = f"Query failed: {error}"
        elif not rows:
            body = "No results returned."
        else:
            body = "\n".join(str(r) for r in rows[:5])
        return self.llm(INSIGHT_SYSTEM, f"Question: {question}\n\nQuery results:\n{body}")

    # full pipeline, with cache
    def ask(self, question: str, use_cache: bool = True, database: Optional[str] = None) -> dict:
        question = question.strip()
        if not question:
            raise ValueError("Question is empty.")

        key = cache_key(question + (f"|{database}" if database else ""))
        if use_cache and self.cache is not None:
            hit = self.cache.get(key)
            if hit:
                self.stats["cache_hits"] += 1
                answer = json.loads(hit)
                answer["cached"] = True
                return answer
            self.stats["cache_misses"] += 1

        if database in ("neo4j", "mongodb"):
            db, reason = database, "Database chosen by caller."
        else:
            db, reason = self.route(question)

        query, rows, error = None, [], None
        try:
            query, rows = (self.run_neo4j if db == "neo4j" else self.run_mongo)(question)
        except Exception as e:  # report failures to the user instead of crashing
            error = f"{type(e).__name__}: {e}"

        answer = {
            "question": question,
            "database": db,
            "route_reason": reason,
            "query": query,
            "rows": _jsonable(rows),
            "insight": self.summarise(question, rows, error),
            "error": error,
            "cached": False,
        }
        # cache only successful answers, so a transient failure is not replayed
        if use_cache and self.cache is not None and error is None:
            self.cache.setex(key, self.cache_ttl, json.dumps(answer))
        return answer
