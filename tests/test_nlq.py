"""Tests for the NL query engine and API, using fakes (no credentials needed)."""

import json

import pytest
from fastapi.testclient import TestClient

from nlq.api import create_app
from nlq.engine import (CYPHER_SYSTEM, INSIGHT_SYSTEM, MONGO_SYSTEM, ROUTER_SYSTEM,
                        QueryEngine, UnsafeQueryError, cache_key, check_cypher,
                        parse_pipeline)


# ── fakes ────────────────────────────────────────────────────────────────────

class FakeLLM:
    def __init__(self, route="mongodb", cypher="MATCH (t:Tag) RETURN t.name AS tag LIMIT 10",
                 pipeline='[{"$unwind": "$tags"}, {"$limit": 10}]'):
        self.route, self.cypher, self.pipeline = route, cypher, pipeline
        self.calls = []

    def __call__(self, system, user):
        self.calls.append(system)
        if system == ROUTER_SYSTEM:
            return self.route if self.route.startswith("{") or self.route == "garbage" \
                else json.dumps({"database": self.route, "reason": "test"})
        if system == CYPHER_SYSTEM:
            return self.cypher
        if system == MONGO_SYSTEM:
            return self.pipeline
        if system == INSIGHT_SYSTEM:
            return "insight text"
        raise AssertionError("unexpected prompt")


class FakeCollection:
    def __init__(self):
        self.pipelines = []

    def aggregate(self, pipeline, allowDiskUse=False):
        self.pipelines.append(pipeline)
        return iter([{"_id": "c#", "count": 6370}])


class FakeSession:
    def __init__(self, driver):
        self.driver = driver

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def run(self, cypher):
        self.driver.queries.append(cypher)
        return [{"tag": ".net", "weight": 740}]


class FakeDriver:
    def __init__(self):
        self.queries, self.modes = [], []

    def session(self, default_access_mode=None):
        self.modes.append(default_access_mode)
        return FakeSession(self)


class FakeRedis:
    def __init__(self):
        self.store = {}

    def get(self, k):
        return self.store.get(k)

    def setex(self, k, ttl, v):
        self.store[k] = v


def make(llm=None, cache=True):
    return QueryEngine(llm=llm or FakeLLM(), mongo_collection=FakeCollection(),
                       neo4j_driver=FakeDriver(), cache=FakeRedis() if cache else None)


# ── routing ──────────────────────────────────────────────────────────────────

def test_routes_to_neo4j_and_runs_read_only_cypher():
    e = make(FakeLLM(route="neo4j"))
    a = e.ask("Which tags co-occur with python?")
    assert a["database"] == "neo4j"
    assert a["rows"] == [{"tag": ".net", "weight": 740}]
    assert e.neo4j_driver.modes == ["READ"]
    assert a["insight"] == "insight text" and a["error"] is None


def test_routes_to_mongodb_and_runs_pipeline():
    e = make(FakeLLM(route="mongodb"))
    a = e.ask("How many questions per year?")
    assert a["database"] == "mongodb"
    assert e.mongo_collection.pipelines == [[{"$unwind": "$tags"}, {"$limit": 10}]]


@pytest.mark.parametrize("q,expected", [
    ("Which tags appear together with java?", "neo4j"),
    ("Average score per tag", "mongodb"),
])
def test_keyword_fallback_when_router_output_is_unusable(q, expected):
    a = make(FakeLLM(route="garbage")).ask(q)
    assert a["database"] == expected
    assert "fallback" in a["route_reason"]


def test_caller_can_force_database():
    e = make(FakeLLM(route="mongodb"))
    a = e.ask("anything", database="neo4j")
    assert a["database"] == "neo4j"
    assert ROUTER_SYSTEM not in e.llm.calls


# ── caching ──────────────────────────────────────────────────────────────────

def test_second_identical_question_is_served_from_cache():
    e = make()
    first = e.ask("Top tags by count?")
    calls_after_first = len(e.llm.calls)
    second = e.ask("  top TAGS by count ")
    assert first["cached"] is False and second["cached"] is True
    assert len(e.llm.calls) == calls_after_first          # no new LLM calls
    assert len(e.mongo_collection.pipelines) == 1          # no new DB query
    assert e.stats == {"cache_hits": 1, "cache_misses": 1}


def test_failed_answers_are_not_cached():
    e = make(FakeLLM(pipeline="not a pipeline"))
    a = e.ask("Top tags?")
    assert a["error"] and a["cached"] is False
    assert e.cache.store == {}


def test_cache_key_normalises_case_space_and_punctuation():
    assert cache_key("Top tags?") == cache_key("  top   TAGS ")


# ── safety guards ────────────────────────────────────────────────────────────

@pytest.mark.parametrize("q", [
    "MATCH (n) DETACH DELETE n",
    "CREATE (u:User {id: 1})",
    "MATCH (t:Tag) SET t.name = 'x'",
    "CALL dbms.security.listUsers()",
])
def test_write_cypher_is_refused(q):
    with pytest.raises(UnsafeQueryError):
        check_cypher(q)


def test_write_pipeline_is_refused_and_reported_not_run():
    e = make(FakeLLM(pipeline='[{"$match": {}}, {"$out": "hacked"}]'))
    a = e.ask("Top tags?")
    assert "UnsafeQueryError" in a["error"]
    assert e.mongo_collection.pipelines == []


def test_pipeline_parsing_never_executes_code():
    with pytest.raises((ValueError, SyntaxError)):
        parse_pipeline("__import__('os').system('echo pwned')")


def test_pipeline_accepts_fenced_json_and_python_literals():
    assert parse_pipeline('```json\n[{"$limit": 10}]\n```') == [{"$limit": 10}]
    assert parse_pipeline("[{'$match': {'is_closed': True}}]") == [{"$match": {"is_closed": True}}]


# ── REST API ─────────────────────────────────────────────────────────────────

def test_api_ask_and_health():
    client = TestClient(create_app(make(FakeLLM(route="neo4j"))))
    r = client.post("/ask", json={"question": "Which tags co-occur with c#?"})
    assert r.status_code == 200
    body = r.json()
    assert body["database"] == "neo4j" and body["insight"] == "insight text"

    h = client.get("/health").json()
    assert h["mongodb"] and h["neo4j"] and h["redis_cache"]
    assert h["cache_misses"] == 1


def test_api_rejects_bad_input():
    client = TestClient(create_app(make()))
    assert client.post("/ask", json={"question": ""}).status_code == 422
    assert client.post("/ask", json={"question": "hello", "database": "mysql"}).status_code == 422
