# Stack Overflow, Two Ways: Documents vs. Graphs

**What can a document store tell you about a developer community, and what can only a graph tell you?**

This project loads 50,000 Stack Overflow questions into **MongoDB** and **Neo4j** and asks both the same kinds of questions. It adds **Redis** as a cache, and a **Groq-hosted LLM** turns plain-English questions into database queries, runs them, and summarizes what comes back.

![Python](https://img.shields.io/badge/Python_3.11-3776AB?style=flat-square&logo=python&logoColor=white)
![MongoDB](https://img.shields.io/badge/MongoDB_Atlas-47A248?style=flat-square&logo=mongodb&logoColor=white)
![Neo4j](https://img.shields.io/badge/Neo4j_Aura-4581C3?style=flat-square&logo=neo4j&logoColor=white)
![Redis](https://img.shields.io/badge/Redis-DC382D?style=flat-square&logo=redis&logoColor=white)
![Groq](https://img.shields.io/badge/Groq_·_Llama_3.3_70B-F55036?style=flat-square)
![Docker](https://img.shields.io/badge/Docker_Compose-2496ED?style=flat-square&logo=docker&logoColor=white)

---

## At a glance

| | |
|---|---|
| **Data** | [StackSample](https://www.kaggle.com/datasets/stackoverflow/stacksample) (Kaggle): questions, answers and tags, 2008–2016 |
| **MongoDB** | 50,000 question documents, answers embedded · 8 aggregation pipelines |
| **Neo4j** | 20,000 questions → 143,072 nodes, 319,102 relationships · 4 Cypher analyses + 1 bonus |
| **Redis** | Caches hot aggregation results as strings, hashes and sorted sets |
| **LLM** | English → Cypher / MongoDB pipeline → run → plain-English insight (16 API calls in the recorded run) |
| **Packaging** | One Docker image, 7 single-purpose Compose services |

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
        LLM["LLM query generator<br/>English → query → insight"]
    end

    subgraph S4["④ Serve"]
        direction LR
        CACHE["Redis cache"]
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
    LLM --> OUT
```

### The LLM loop

```mermaid
sequenceDiagram
    participant U as English question
    participant G as Groq (Llama 3.3 70B)
    participant DB as Neo4j / MongoDB
    participant R as llm_evidence.json

    U->>G: "Which tags co-occur most with python?"
    G-->>DB: generated Cypher or aggregation pipeline
    DB-->>G: result rows
    G-->>R: plain-English insight + prompt, query, rows, token counts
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
```

`python orchestrate.py` starts Redis (Docker first, Homebrew as a fallback) and then runs the cache demo and the LLM pipeline. Add `--skip-llm` to skip the LLM step or `--no-cleanup` to leave Redis running.

---

## Repository map

```
etl/          load_mongodb.py · load_neo4j.py · verify.py
analytics/    mongo_queries.py (8 pipelines) · neo4j_queries.py · cypher_queries.cypher (Browser-ready, incl. GDS degree centrality)
bonus/        redis_cache.py · llm_query_gen.py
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
