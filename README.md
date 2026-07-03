# AI-Powered Transaction Processing Pipeline

A backend API that ingests a CSV of raw, dirty financial transactions, processes it
**asynchronously** through a job queue, uses an **LLM** to classify uncategorised rows
and write a narrative summary, flags anomalies, and exposes the structured report via a
**polling API**.

The entire system — API, worker, Redis, PostgreSQL — starts with a single
`docker compose up`. No manual setup steps.

---

## Architecture

```
                       ┌──────────────────────────────────────────────┐
                       │                  Docker Compose               │
                       │                                               │
  ┌────────┐  POST     │   ┌──────────────┐        ┌───────────────┐   │
  │ Client │──upload──▶│   │  FastAPI API │──enqueue│     Redis     │   │
  │ (curl) │◀──job_id──│   │  (port 8000) │────────▶│   (broker)    │   │
  └────────┘           │   └──────┬───────┘        └───────┬───────┘   │
       │               │          │ write Job              │ deliver   │
       │  GET status/  │          ▼                        ▼           │
       │  results      │   ┌──────────────┐        ┌───────────────┐   │
       └──poll────────▶│   │  PostgreSQL  │◀───────│ Celery Worker │   │
                       │   │  (jobs,      │  persist│  (prefork,    │   │
                       │   │  txns,       │  results│  N processes) │   │
                       │   │  summaries)  │        └───────┬───────┘   │
                       │   └──────────────┘                │ HTTPS     │
                       └───────────────────────────────────┼───────────┘
                                                            ▼
                                                    ┌───────────────┐
                                                    │   Groq LLM    │
                                                    │ (Llama 3.3 70B)│
                                                    └───────────────┘
```

The **API** and **worker** are deliberately decoupled: the API stays fast and never
blocks on the LLM, while the worker does the slow, retry-prone pipeline work. Redis is
the hand-off; PostgreSQL is the single source of truth that both read and write.

### Request lifecycle (single upload, end to end)

1. **`POST /jobs/upload`** — the API validates the filename, size and CSV header, writes
   the raw file to a shared volume, inserts a `Job` row with `status=pending`, enqueues
   `process_job(job_id, file_path)` on Redis, and **immediately** returns the `job_id`.
   The client never waits for processing.
2. **Worker picks up the task** and flips the job to `processing`, then runs the pipeline
   (parse → clean → anomaly → LLM classify → LLM summary).
3. **Worker persists** all cleaned `Transaction` rows (bulk insert) and the `JobSummary`
   in one transaction, then sets the job to `completed` with a `completed_at` timestamp.
   If anything unrecoverable throws, the job is marked `failed` with the error message —
   LLM failures alone never fail the job.
4. **`GET /jobs/{id}/status`** — the client polls until `completed`; the response then
   carries brief summary stats.
5. **`GET /jobs/{id}/results`** — returns the full payload: cleaned transactions, flagged
   anomalies, per-category spend breakdown, and the LLM narrative summary.

---

## Tech stack & the "why"

| Component | Choice | Why |
|-----------|--------|-----|
| API | **FastAPI** (async) | Non-blocking I/O for an upload + polling workload; free OpenAPI/Swagger docs. |
| DB | **PostgreSQL 16** | Relational integrity for Job→Transaction→Summary, plus a `JSON` column for `top_merchants`. |
| Queue | **Celery + Redis** | Mature retry/ack semantics; prefork pool gives real process-level job concurrency. |
| LLM | **Groq (Llama 3.3 70B)** | Free tier, very fast inference, OpenAI-compatible API. Swappable via `GROQ_MODEL`. |
| ORM / migrations | **SQLAlchemy 2.0 + Alembic** | Async engine for the API, sync engine for the worker; versioned schema. |
| Containers | **Docker Compose** | One command brings up all four services with health-gated startup ordering. |

### Folder structure

```
app/
  main.py                 # FastAPI app: serves dashboard + health probe
  static/index.html       # self-contained web dashboard (no build step)
  config.py               # Pydantic settings (env-driven)
  database.py             # async engine + session (API side)
  models.py               # SQLAlchemy ORM: Job, Transaction, JobSummary
  schemas.py              # Pydantic request/response models
  routers/jobs.py         # the 4 endpoints
  services/
    csv_parser.py         # read + header-validate CSV
    data_cleaner.py       # dates→ISO, strip $, uppercase, fill category, dedup
    anomaly_detector.py   # 3x per-(account,currency) median + USD-on-domestic
    llm_service.py        # batched Groq calls, retry/backoff, JSON extraction
  worker/
    celery_app.py         # Celery config
    tasks.py              # the process_job pipeline + fork-safe sync engine
alembic/                  # schema migration (runs automatically on API startup)
tests/                    # pytest unit tests (no DB/network needed)
```

---

## Setup & run

### Prerequisites
- Docker Desktop running
- A free Groq API key from [console.groq.com](https://console.groq.com)

### 1. Configure environment
```bash
cp .env.example .env
# edit .env and set GROQ_API_KEY
```

### 2. Start everything
```bash
docker compose up --build
```
This starts PostgreSQL, Redis, the FastAPI API (port 8000), and the Celery worker.
Alembic migrations run automatically before the API serves traffic.

### 3. Open the app
- **Dashboard (recommended):** [http://localhost:8000](http://localhost:8000) — a friendly web UI: drag-drop a CSV, watch the pipeline run, and explore the results (summary cards, anomalies, category breakdown, AI narrative, searchable transaction table). Has a one-click "Try the sample dataset" button.
- **Interactive API docs:** [http://localhost:8000/docs](http://localhost:8000/docs) — Swagger UI for hitting the raw endpoints.
- **Health probe:** [http://localhost:8000/health](http://localhost:8000/health)

---

## API endpoints & example requests

### `POST /jobs/upload`
```bash
curl -X POST -F "file=@transactions.csv" http://localhost:8000/jobs/upload
```
```json
{
  "job_id": "a1b2c3d4-...",
  "filename": "transactions.csv",
  "status": "pending",
  "message": "File uploaded successfully. Processing has been queued."
}
```

### `GET /jobs/{job_id}/status`
```bash
curl http://localhost:8000/jobs/a1b2c3d4-.../status
```
```json
{
  "job_id": "a1b2c3d4-...",
  "status": "completed",
  "row_count_raw": 95,
  "row_count_clean": 82,
  "created_at": "2026-06-20T10:00:00Z",
  "completed_at": "2026-06-20T10:00:08Z",
  "summary": { "total_spend_inr": 750000.0, "total_spend_usd": 4200.0,
               "anomaly_count": 12, "risk_level": "high" }
}
```

### `GET /jobs/{job_id}/results`
```bash
curl http://localhost:8000/jobs/a1b2c3d4-.../results
```
Returns `transactions`, `anomalies`, `category_breakdown`, and the LLM `summary`.

### `GET /jobs` (with optional filter)
```bash
curl http://localhost:8000/jobs
curl "http://localhost:8000/jobs?status=completed"
```

---

## The processing pipeline

| Step | What happens |
|------|--------------|
| **Clean** | Dates → ISO 8601 (`DD-MM-YYYY`, `YYYY/MM/DD`, `YYYY-MM-DD`); strip `$`/`,` from amounts; uppercase `status` & `currency`; blank category → `Uncategorised`; drop exact duplicate rows. |
| **Anomaly** | Flag amount > **3× the account's median within the same currency** (see note); flag **USD on a domestic-only merchant** (Swiggy, Ola, IRCTC, …). |
| **LLM classify** | Only `Uncategorised` rows, **batched** (20/call, never one call per row) into the 8 allowed categories. |
| **LLM summary** | One call → `narrative` + `risk_level`; spend totals, top-3 merchants and anomaly count are computed deterministically in Python. |
| **Retry** | Each LLM call retries up to 3× with exponential backoff (1s/2s/4s). On exhaustion the batch is marked `llm_failed` and the job continues. |

> **Design note — per-currency median.** The brief says "3× the account's median". The raw
> data mixes INR and USD on the same account, and a `$200` row vs a `₹20,000` row are not
> comparable, so a naive single median is meaningless. The median is therefore scoped per
> `(account_id, currency)`, and only computed when there are ≥3 samples (with fewer, a value
> is its own median and no outlier can exist).

---

## Data model

- **Job** — `id, filename, status, row_count_raw, row_count_clean, created_at, completed_at, error_message`
- **Transaction** — `id, job_id(FK), txn_id, date, merchant, amount, currency, status, category, account_id, is_anomaly, anomaly_reason, llm_category, llm_raw_response, llm_failed`
- **JobSummary** — `id, job_id(FK), total_spend_inr, total_spend_usd, top_merchants(JSON), anomaly_count, narrative, risk_level`

Indexes on `jobs.status`, `transactions.job_id`, `transactions.account_id`,
`transactions.is_anomaly` keep the list/filter/results queries fast.

---

## Tests

Pure-logic unit tests (no DB or network — the LLM client is mocked):
```bash
pip install -r requirements-dev.txt
pytest
```
Covers date/amount normalization, deduplication, the per-currency outlier and
USD-on-domestic anomaly rules, LLM JSON extraction, and graceful LLM-failure handling.


---

## Bottlenecks & scaling to 100×

**Where this breaks first under 100× traffic:**

1. **The whole CSV is held in memory.** `parse → clean → detect → classify` all operate on
   one in-memory list. A 100× larger file (or many concurrent large jobs) pressures worker
   RAM. → *Stream/chunk the parse and process in windowed batches; offload the file to object
   storage (S3) instead of a shared local volume.*
2. **Shared local `uploads` volume.** It couples the API and worker to one host. The moment
   workers run on separate machines, the path handed to `process_job` no longer resolves. →
   *Replace with S3/MinIO + a key, or push small CSVs through the DB/broker.*
3. **LLM throughput & rate limits.** Batches run sequentially inside a job, and Groq's free
   tier rate-limits. At 100× this dominates latency. → *Parallelize batches with a bounded
   pool; add a token-bucket limiter and a dead-letter queue for `llm_failed` batches; cache
   merchant→category mappings (most merchants repeat, so most rows need no LLM call at all).*
4. **DB connection pool.** Each API replica and worker child holds pooled connections;
   multiplying replicas can exhaust Postgres's `max_connections`. → *Put **PgBouncer** in
   front in transaction-pooling mode.*
5. **Single Postgres / single Redis.** Both are single points of contention. → *Read
   replicas + partition `transactions` by `job_id`; Redis in HA/cluster mode.*
6. **Per-job results recomputed on read.** `category_breakdown` is computed on each
   `/results` call. Cheap now, wasteful at scale. → *Materialize it into `JobSummary` at
   write time.*


**The next iteration (enterprise production):**
- Object storage for uploads; presigned URLs so clients upload directly.
- Horizontally scaled, stateless API replicas behind a load balancer; autoscaled worker
  fleet keyed off Redis queue depth.
- PgBouncer + read replicas + table partitioning; or a columnar store (ClickHouse/BigQuery)
  for analytical `category_breakdown`/spend queries.
- Idempotency keys on upload + a content hash to dedupe re-uploaded files.
- Observability: structured JSON logs, Prometheus metrics, OpenTelemetry traces spanning
  API → broker → worker → LLM.

**Already built in for safety at scale:**
- **Bulk insert** of transactions instead of row-by-row `add()`.
- **Idempotent writes** — a redelivered task (Celery `acks_late`) deletes prior rows for the
  job before re-inserting, so retries never duplicate data.
- **Fork-safe DB engine** — the worker disposes its inherited connection pool on
  `worker_process_init`, making `--concurrency > 1` (prefork) safe.
- **Graceful LLM degradation** — retries with backoff, then `llm_failed` + deterministic
  fallback narrative; the job still completes.
- **Connection-pool tuning** + `pool_pre_ping` on both engines.


---

## License
MIT
