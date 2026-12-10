# Developer Knowledge Intelligence Platform
### AI-Powered Natural Language Query System for Stack Overflow

*Stack Overflow, Two Ways: Documents vs. Graphs*

**Team:** Prashasti Srivastava, Pragnaya, and Rutuja
**What can a document store tell you about a developer community, and what can only a graph tell you?**

This project loads 50,000 Stack Overflow questions into **MongoDB** and **Neo4j** and asks both the same kinds of questions. On top sits a **natural-language query service**: ask a question in English, through a shell or a **REST API**, and a **Groq-hosted LLM** decides which database fits, writes the query, runs it under read-only guards, and summarizes the answer. **Redis** caches the answers.

![Python](https://img.shields.io/badge/Python_3.11-3776AB?style=flat-square&logo=python&logoColor=white)
![MongoDB](https://img.shields.io/badge/MongoDB_Atlas-47A248?style=flat-square&logo=mongodb&logoColor=white)
![Neo4j](https://img.shields.io/badge/Neo4j_Aura-4581C3?style=flat-square&logo=neo4j&logoColor=white)
![Redis](https://img.shields.io/badge/Redis-DC382D?style=flat-square&logo=redis&logoColor=white)
![Groq](https://img.shields.io/badge/Groq_·_Llama_3.3_70B-F55036?style=flat-square)
![FastAPI](https://img.shields.io/badge/FastAPI-009688?style=flat-square&logo=fastapi&logoColor=white)
![Docker](https://img.shields.io/badge/Docker_Compose-2496ED?style=flat-square&logo=docker&logoColor=white)

---

## At a glance

| | |
|---|---|
| **Data** | [StackSample](https://www.kaggle.com/datasets/stackoverflow/stacksample) (Kaggle): questions, answers and tags, 2008–2016 |
| **MongoDB** | 50,000 question documents, answers embedded · 8 aggregation pipelines |
| **Neo4j** | 20,000 questions → 143,072 nodes, 319,102 relationships · 4 Cypher analyses + 1 bonus |
| **Redis** | Caches hot aggregation results as strings, hashes and sorted sets |
| **NL query service** | English → intent routing → schema-grounded Cypher or MongoDB pipeline → read-only run → insight · interactive shell + REST API |
| **Caching** | Answers cached in Redis by normalized question (repeat questions skip the LLM and the database) |
| **Packaging** | One Docker image, 8 single-purpose Compose services |
| **Tests** | 17 pytest tests for routing, caching, safety guards and the API (fakes, no credentials needed) |

---

## How it fits together

```mermaid
flowchart TB
    subgraph S1["① Ingest"]
        CSV["Questions.csv · Answers.csv · Tags.csv"]
    end

    subgraph S2["② Model the same data twice"]
        direction LR
        DOC["MongoDB<br/><i>one document per question</i><br/>answers + tags embedded"]
        GRAPH["Neo4j<br/><i>users, questions, answers, tags as nodes</i><br/>6 relationship types"]
    end

    subgraph S3["③ Ask questions"]
        direction LR
        AGG["Aggregation pipelines<br/><b>what</b> is popular"]
        CY["Cypher traversals<br/><b>how</b> things connect"]
        LLM["NL query service<br/>route → query → insight"]
    end

    subgraph S4["④ Serve"]
        direction LR
        CACHE["Redis cache"]
        API["REST API · shell"]
        OUT["JSON results"]
    end

    CSV -- "etl/load_mongodb.py" --> DOC
    CSV -- "etl/load_neo4j.py" --> GRAPH
    DOC --> AGG
    GRAPH --> CY
    DOC --> LLM
    GRAPH --> LLM
    AGG --> CACHE
    AGG --> OUT
    CY --> OUT
    LLM <--> CACHE
    LLM --> API
    LLM --> OUT
```

### The natural-language query loop

```mermaid
sequenceDiagram
    participant U as User (API or shell)
    participant C as Redis
    participant L as Groq (Llama 3.3 70B)
    participant DB as Neo4j or MongoDB

    U->>C: "Which tags appear most with python?"
    alt cached
        C-->>U: stored answer
    else not cached
        U->>L: route: relationships → Neo4j, counts/trends → MongoDB
        L-->>U: {"database": "neo4j", "reason": ...}
        U->>L: write query (prompt includes the real schema)
        L-->>U: Cypher / aggregation pipeline
        U->>DB: run in a read-only session (write clauses refused)
        DB-->>U: rows
        U->>L: summarize rows
        L-->>U: plain-English insight
        U->>C: cache answer (TTL 1 h)
    end
```

---

## The two data models

**MongoDB: read-optimised documents.** Each question carries what a dashboard needs, so most analytics never need a `$lookup`.

```json
{
  "_id": 80,
  "title": "How do I sort a list in Python?",
  "score": 42,
  "creation_date": "2008-09-16T00:00:00",
  "is_closed": false,
  "owner_user_id": 26,
  "tags": ["python", "list", "sorting"],
  "answer_count": 3,
  "top_answer_score": 38,
  "answers": [{ "answer_id": 123, "owner_user_id": 456, "score": 38 }]
}
```
Indexes: `tags`, `creation_date`, `owner_user_id`, `score`, `is_closed`.

**Neo4j: relationship-first graph.**

```mermaid
graph LR
    U((User)) -- ASKED --> Q((Question))
    U -- ANSWERED --> Q
    U -- PROVIDED --> A((Answer))
    A -- ANSWERS --> Q
    Q -- TAGGED --> T((Tag))
    T -- "CO_OCCURS_WITH {weight}" --- T2((Tag))
```

The graph holds 20,000 questions instead of 50,000. Aura Free caps a database at 400,000 relationships, and the loader estimates the count before it writes anything.

---

## What each database found

| Question | Engine | Result |
|---|---|---|
| Most-used tags | MongoDB P1 | `c#` leads with 6,370 questions |
| Volume over time | MongoDB P3 | Peaked in 2009 |
| Score spread | MongoDB P6 (`$bucket`) | ~80% of questions score 0–5 |
| Who asks vs. who answers | MongoDB P4 / P8 | Almost no overlap; contributors specialise |
| Which technologies travel together | Neo4j Q2 | `c#` ↔ `.net` share 740 questions |
| Who the experts are per tag | Neo4j Q3 | One user holds 3,825 answer points in `c#` |
| How close any two users are | Neo4j Q4 | Within 6 hops |

**Takeaway:** MongoDB answers *what* is popular. Neo4j shows *why*: `c#` sits at the centre of a Microsoft cluster, with `.net`, `asp.net`, `linq`, `winforms` and `vb.net` around it, and a document model can't show that structure.

### Documents vs. graphs, side by side

| | MongoDB | Neo4j |
|---|---|---|
| Free-tier ceiling | 50k docs in ~165 MB, comfortable | 400k-relationship cap reached at ~25k questions |
| Counting and grouping | Sub-second on 50k docs | Slower |
| Multi-hop relationships | `$lookup` chains, verbose | Two lines of Cypher |
| Query language | JSON pipelines: powerful but noisy | Declarative pattern matching |

---

## Ask in plain English

```bash
python -m nlq.cli                                   # interactive shell
python -m nlq.cli "Which tags co-occur most with python?"
uvicorn nlq.api:app --reload                        # REST API on :8000, docs at /docs
```

```bash
curl -X POST localhost:8000/ask -H 'Content-Type: application/json' \
     -d '{"question": "Which year had the highest share of closed questions?"}'
```

```json
{
  "question": "Which year had the highest share of closed questions?",
  "database": "mongodb",
  "route_reason": "Rate over time across questions is an aggregation.",
  "query": "[{\"$group\": ...}, {\"$limit\": 10}]",
  "rows": [...],
  "insight": "...",
  "error": null,
  "cached": false
}
```

How it works (`nlq/engine.py`):

- **Intent routing.** The LLM classifies each question: relationships and connections go to Neo4j, and counts, rankings and trends go to MongoDB. If the router's output is unusable, a keyword fallback decides. You can also force a database with `"database": "neo4j"`.
- **Schema grounding.** The routing and query-writing prompts include the real graph and document schemas.
- **Read-only guards.** Cypher runs in a `READ` session, and `CREATE`, `MERGE`, `DELETE`, `SET`, `DROP` and similar clauses are refused before execution. Pipelines are parsed as data (JSON or literal), never with `eval()`, and `$out` and `$merge` stages are refused.
- **Caching.** Answers are stored in Redis under a hash of the normalized question, with a 1-hour TTL by default (`NLQ_CACHE_TTL`). A repeated question returns without calling the LLM or the database. Failed answers aren't cached.
- **Failure handling.** Query errors come back in the `error` field with an honest summary. The service doesn't crash.

`GET /health` reports which backends are connected, plus cache hits and misses.

```bash
pytest -q                        # 17 tests, no credentials needed
```

---

## Run it

**You need:** Python 3.10+, Docker, a MongoDB Atlas M0 cluster, a Neo4j Aura Free instance and a Groq API key (all free tiers). You also need the [StackSample CSVs](https://www.kaggle.com/datasets/stackoverflow/stacksample) in `data/stacksample/`.

```bash
python3 -m venv venv && source venv/bin/activate
pip install -r requirements.txt
cp .env.template .env            # fill in Mongo, Neo4j, Groq credentials

docker compose up -d redis       # cache

python etl/load_mongodb.py       # ~5 min
python etl/load_neo4j.py         # ~4 min
python etl/verify.py             # sanity-check counts

python analytics/mongo_queries.py    # → mongo_results.json
python analytics/neo4j_queries.py    # → neo4j_results.json

python bonus/redis_cache.py          # cache demo
python bonus/llm_query_gen.py        # → llm_evidence.json

docker compose down
```

Or run each stage as its own container:

```bash
docker compose run --rm mongo-loader
docker compose run --rm neo4j-loader
docker compose up mongo-analytics neo4j-analytics redis-cache llm-pipeline
docker compose up -d api          # NL query API on localhost:8000
```

`python orchestrate.py` starts Redis (Docker first, Homebrew as a fallback) and then runs the cache demo and the LLM pipeline. Add `--skip-llm` to skip the LLM step or `--no-cleanup` to leave Redis running.

---

## Repository map

```
etl/          load_mongodb.py · load_neo4j.py · verify.py
analytics/    mongo_queries.py (8 pipelines) · neo4j_queries.py · cypher_queries.cypher (Browser-ready, incl. GDS degree centrality)
nlq/          engine.py (routing, generation, guards, cache) · api.py (FastAPI) · cli.py · clients.py
tests/        test_nlq.py
bonus/        redis_cache.py · llm_query_gen.py (batch run that produced llm_evidence.json)
orchestrate.py · Dockerfile · docker-compose.yml · requirements.txt · .env.template
*_results.json · llm_evidence.json   ← outputs from a recorded run
```

---

## Problems hit along the way

| Problem | Fix |
|---|---|
| Aura drops sessions idle for more than 60 s | A fresh session per batch in `run_batched()` |
| Aura's 400k relationship cap | Pre-flight estimate; graph trimmed to 20k questions |
| `groq` vs. `httpx` version clash in Docker | Pinned `httpx==0.27.2` |
| zsh expanding `pymongo[srv]` | Quote it: `pip install "pymongo[srv]"` |

---

*Dataset: Stack Overflow StackSample (Kaggle), CC BY-SA.*
