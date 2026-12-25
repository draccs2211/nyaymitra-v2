# NyayMitra 2.0

Multi-agent AI legal research assistant for Indian law firms. Lawyers ask in English,
Hindi or Hinglish; NyayMitra researches the law, gives a structured analysis
(missing facts, uncertainties, questions for the lawyer — never "strong/weak case"
verdicts), drafts documents, and routes anything risky to a senior for approval.

> Status: pilot-ready for 1–5 firms (API + React frontend, Docker deployment with HTTPS and
> encrypted backups). Legal content still needs lawyer review (see **Known limitations**).

## Table of Contents

- [About the Project]
- [Key Features]
- [How It Works]
- [Technology Stack]
- [Quick Start (Local Development)]
- [Run with Docker (Pilot Deployment)]
- [Configuration]
- [Operations]
- [System Architecture]
- [Project Flowchart]
- [API Overview]
- [Testing]
- [Known Limitations]

## How it works

```text
            ┌─ guardian ──────┐   urgency screening (LLM), never blocks
request ──► │                 ├─► dispatch ─► research ─► analysis ─► drafting? ─► referral? ─► verification ─► human approval?
            └─ orchestrator ──┘   domain, requested actions, English search query
```

- **Research**: hybrid retrieval (ChromaDB dense + BM25, RRF fusion, Cohere rerank) over a
  curated corpus, plus MCP tools for case-law discovery (Indian Kanoon) and IPC→BNS lookups.
- **Analysis / drafting**: gpt-4o-mini with structured (Pydantic-validated) output. A citation
  guard flags any provision not present in the retrieved sources.
- **Verification**: confidence, citation checks, disclaimers. Low confidence, unverified
  citations or any drafted document pause the run for **human approval** (LangGraph interrupt).

## Technology used->
Category	            Technologies
Backend	              Python, FastAPI
Frontend	            React
AI orchestration	    LangGraph
LLM	                  GPT-4o-mini
Vector database	      ChromaDB
Retrieval	            BM25, RRF
Reranking	            Cohere
Deployment	          Docker, Caddy
Database	            PostgreSQL
Cache	                Redis

## Quick start (local development)

Requirements: Python 3.10, optionally Docker.

```powershell
python -m venv .nyaymitra
.\.nyaymitra\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env          # then fill in SECRET_KEY, OPENAI_API_KEY; set APP_ENV=development
python -m backend.data_loader   # load the legal corpus (idempotent)
uvicorn backend.main:app --reload --port 8000
```

Open <http://localhost:8000/docs>. In development, open signup is enabled
(`POST /api/auth/register`).

> Tip (Windows): keep the virtualenv **outside OneDrive** — importing torch from a synced
> folder can take minutes.

## Run with Docker (pilot deployment)

Full runbook (server, domain, secrets, backups and restore, updates, monitoring, incidents):
[`docs/DEPLOY.md`](docs/DEPLOY.md).

```bash
cp .env.example .env            # APP_ENV=production, SITE_ADDRESS, SECRET_KEY, OPENAI_API_KEY,
                                # POSTGRES_PASSWORD, FILE_ENCRYPTION_KEY, BACKUP_PASSPHRASE
docker compose up -d --build    # web (Caddy, HTTPS) + api + postgres + redis + scheduler + backup
docker compose exec api python -m backend.data_loader
docker compose restart api       # reload the keyword index
docker compose exec api python -m backend.maintenance preflight
docker compose exec api python -m backend.maintenance create-firm --name "Firm Name" --admin-email admin@firm.in
python -m scripts.smoke_check https://app.example.in      # from your own computer
```

Caddy serves the frontend and `/api` on one HTTPS origin (Let's Encrypt certificate for
`SITE_ADDRESS`); only ports 80/443 are public. `create-firm` prints a one-time invite code; the
admin registers with it at `/invite` and invites colleagues from the Firm page. Production
registration is invite-only.

## Configuration

All settings are environment variables; `.env.example` documents each one. The important ones:

| Variable | Purpose |
|---|---|
| `SECRET_KEY` | JWT signing key, ≥ 32 random chars — the API refuses to start without it |
| `OPENAI_API_KEY` | LLM calls (required) |
| `APP_ENV` | `production` (default: JSON logs, hidden traces, invite-only, migrations required) / `development` / `test` |
| `DATABASE_URL`, `REDIS_URL` | PostgreSQL (required), Redis (optional cache and shared rate limits; the API degrades gracefully) |
| `RATE_LIMIT_BACKEND` | `redis` (default: limits shared by all workers, per-process fallback) or `memory` |
| `CHECKPOINTER` | `postgres` (production default: drafts awaiting review survive restarts; tables created at API start) or `memory` |
| `COHERE_API_KEY`, `INDIAN_KANOON_API_KEY` | Optional rerank and case-law discovery |
| `DAILY_TOKEN_BUDGET` | LLM tokens per firm per day (0 = unlimited) |
| `STORE_QUERY_TEXT`, `RETENTION_*` | Data minimisation and retention (case files: 90 days after the case is closed) |
| `FILE_ENCRYPTION_KEY` | Encrypts uploaded case files — required in production; back it up (lost key = unreadable files). Generate: `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"` |
| `UPLOAD_DIR`, `MAX_UPLOAD_MB`, `MAX_UPLOAD_PAGES`, `OCR_LANGS`, `POPPLER_BIN`, `TESSERACT_CMD`, `TESSDATA_DIR` | Case-file storage and OCR (poppler + Tesseract eng/hin; the Docker image includes them) |

## Operations

| Task | Command |
|---|---|
| Apply DB migrations | `alembic upgrade head` (the container does this on start) |
| New migration after model changes | `alembic revision --autogenerate -m "..."` |
| Retention purge (daily; the `scheduler` container runs it) | `python -m backend.maintenance purge [--dry-run]` |
| Configuration check before going live | `python -m backend.maintenance preflight` |
| Check a deployed site from outside | `python -m scripts.smoke_check https://app.example.in` |
| Backup now / restore | `docker compose exec backup backup.sh` / `docker compose run --rm backup restore.sh latest` (see `docs/DEPLOY.md`) |
| Onboard a firm | `python -m backend.maintenance create-firm --name ... --admin-email ...` |
| Liveness / readiness | `GET /health`, `GET /ready` (503 until DB, corpus, OpenAI key and schema are ready) |

Logs are JSON in production, carry an `X-Request-ID`, and mask emails, phone, Aadhaar and PAN
numbers. Client text is never written to logs, the audit trail or (in production) LangSmith traces.

## System Architecture

![NyayMitra System Architecture](docs/images/architecture.jpg)

System Architecture->
The system architecture illustrates NyayMitra's overall technical structure, highlighting the interaction between its core components, backend services, frontend interface, and supporting technologies. It provides a high-level overview of how the different modules integrate to deliver a cohesive and scalable platform.

## Project Flowchart

![NyayMitra Project Flowchart](docs/images/flowchart.png)

Project Flowchart->
The project flowchart presents the end-to-end operational workflow of NyayMitra, outlining the sequence of processes, decision points, and interactions involved in the system. It offers a clear understanding of how user requests are processed and translated into meaningful outcomes.

## API overview

| Endpoint | Description |
|---|---|
| `POST /api/auth/register`, `/login`, `/logout`, `/logout-all` | Auth (JWT, 8 h, revocable) |
| `POST /api/query` | Ask a question; returns analysis, draft, sources, `approval_status`, `run_id` |
| `GET /api/runs/{run_id}` | Progress while a query runs (stage: researching, drafting, ...) |
| `GET /api/approvals?status=pending` | Review queue (firm admins/seniors) |
| `GET/POST /api/approvals/{run_id}` | View / approve or reject (approved drafts are saved as documents) |
| `/api/cases`, `/api/documents` | Cases and saved documents |
| `/api/firms/invites`, `/api/firms/users` | Firm admin: invites, roles, deactivation |

## Testing

```powershell
$env:HF_HUB_OFFLINE='1'; pytest -m "not paid"     # no paid APIs (blocked by tests/conftest.py)
pytest -m paid                                    # real OpenAI calls — costs money, run deliberately
python -m backend.evaluation.retrieval_eval       # retrieval quality per language (local, free)
python -m backend.evaluation.answer_eval          # whole answers on 26 golden questions (PAID, ~cents)
```

CI (GitHub Actions) runs the free tests and builds the Docker image on every push.

## Known limitations

- **Legal content needs a lawyer's review** before real use: 24 Acts (Gazette / India Code text incl. the CPC 1908 with its Orders and Rules,
  one OCR'd UP Gazette; some from reprints, each named in its `source_name`), curated summaries and an IPC→BNS table (see `CLAUDE.md`).
- Pending approvals: with `CHECKPOINTER=postgres` (production default) they survive restarts;
  with `memory` (development) a restart marks them `expired`. The Postgres tests in
  `tests/test_checkpointer.py` (and the real-Redis tests in `tests/test_rate_limit.py`) skip
  without a server; to run them, start one, e.g.
  `docker run -d -p 5433:5432 -e POSTGRES_USER=nm -e POSTGRES_PASSWORD=nmtest -e POSTGRES_DB=nm postgres:16`
  and set `DATABASE_URL=postgresql://nm:nmtest@localhost:5433/nm` for the test run.
- Run progress (polling) is per process with `CHECKPOINTER=memory`; with `postgres` it is shared. Rate limits are shared through Redis (`RATE_LIMIT_BACKEND`), per process while Redis is down.
- Indian Kanoon case-law search needs an API key (reported as `not_configured` until then).

Developer guide, rules and the current issue list: [`CLAUDE.md`](CLAUDE.md).
