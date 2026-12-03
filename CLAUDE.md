# NyayMitra 2.0

Multi-agent AI legal research assistant for Indian law firms (B2B "Mode 2" first, citizen "Mode 1" later). Hindi / English / Hinglish.

## Environment
- Windows 11, PowerShell, Python 3.10, venv `.nyaymitra` (activate: `.\.nyaymitra\Scripts\Activate.ps1`)
- Always run from repo root with `python -m ...` (never `python backend/x.py`)
- Secrets only in `.env`. NEVER read, print, or commit `.env`.
- `.env` must contain `SECRET_KEY` (>= 32 random chars) or the API refuses to start.
- `APP_ENV` defaults to `production` (traces hide client text, strictest settings); set `APP_ENV=development` locally.
- Data minimisation: `STORE_QUERY_TEXT` (default false), `RETENTION_QUERY_LOG_DAYS` (90), `RETENTION_AUDIT_DAYS` (365).
- Auth: production is invite-only (`ALLOW_OPEN_SIGNUP` default false in prod, true in dev); tokens last 8 h (`ACCESS_TOKEN_EXPIRE_MINUTES`).

## Commands
- Install: `pip install -r requirements.txt` (unpinned versions on purpose)
- Load legal data: `python -m backend.data_loader [--dry-run]` — corpus files in `data/legal_corpus/` (format: its README.md); idempotent, prunes docs no longer in the files
- Run API: `uvicorn backend.main:app --reload --port 8000`
- Frontend (React/Vite/TS, `frontend/`): `cd frontend; npm install; npm run dev` (http://localhost:5173, proxies `/api` to :8000); tests `npm test`; checks `npm run typecheck`, `npm run build`
- Test one agent: `python -m backend.agents.<name>`
- Free tests: `$env:HF_HUB_OFFLINE='1'; pytest -m "not paid"` (OpenAI/Cohere/Kanoon blocked by tests/conftest.py)
- Paid tests (real OpenAI, ask first): `pytest -m paid`
- Retrieval eval (local, free): `python -m backend.evaluation.retrieval_eval`
- Retention purge (run daily): `python -m backend.maintenance purge [--dry-run]`
- Onboard a firm (prod): `python -m backend.maintenance create-firm --name "..." --admin-email ...` (prints one-time admin invite)
- DB migrations: `alembic upgrade head` (required in production; `/ready` is 503 until applied). After changing `backend/database/models.py`: `alembic revision --autogenerate -m "..."` (tests fail if models and migrations differ)

## Stack
FastAPI, LangGraph (interrupt + checkpointer), OpenAI gpt-4o-mini (NOT Groq), Pydantic, FastMCP (in-process client), ChromaDB + BM25 + RRF + Cohere rerank, sentence-transformers multilingual MiniLM, Redis (optional cache, circuit breaker), PostgreSQL/SQLAlchemy, JWT + bcrypt, LangSmith `@traceable`.

## Pipeline
guardian (urgency, never stops) ‖ orchestrator (`requested_actions`, `search_query_en`, `search_terms_en`) ‖ facts (`case_facts` sheet) run in parallel -> dispatch -> research | referral-only -> analysis -> drafting? -> referral? -> verification -> human_approval (interrupt when pending) -> END

## Key modules
- `backend/state.py` — `NyayMitraState` + `initial_state()` (single source of state keys)
- `backend/agents/schemas.py` — Pydantic output per agent; agents return `to_state(model)`
- `backend/agents/facts.py` — case facts memory: LLM merges each message into `CaseFacts` (corrections replace, lawyer-entered items kept, never invents; keeps old sheet on failure). Orchestrator gets the sheet before the message, analysis/drafting the updated one. Stored in the session (1 h; in-process fallback when Redis is down) and on `Case.facts` when a case is attached; editable via `PUT /api/cases/{id}/facts` / `PUT /api/sessions/{id}/facts`, `DELETE /api/sessions/{id}` = new matter. Real-LLM check 2026-11-29: 5/5 multi-turn cases (correction, addition, Hindi follow-up, no-facts question, nothing invented) in `tests/test_facts_live.py` (paid)
- `backend/mcp_client.py` — MCP `call_tool` with timeout/retry, `MCPCallError` for fallback
- `backend/utils/citations.py` — citation guard: provision numbers and Act names (English titles by year + words/initials, Hindi names by year only) not in the research context, plus durations ("15 days", "3-6 months", "30 दिनों") not in the sources, question or facts sheet (no guessed time limits); flagged in `*_unverified_citations`. Sources list (`verification.build_sources_list`) names the documents the analysis prompt was given (`analysis.context_documents`)
- `backend/rag/provisions.py` — exact lookup of user-cited provisions
- `backend/templates.py` — loads `data/templates/document_templates.json` (edit templates there only)
- `backend/rag/metadata.py` — corpus metadata schema; `backend/versioning.py` — cache fingerprints

## Rules
- No keyword/hardcoded classification; use LLM or model-based methods.
- Never invent citations. Indian Kanoon = discovery source only.
- No "strong/weak" case verdicts; use missing facts, uncertainties, questions for lawyer.
- Work on ONE agent/issue at a time; run its test after each change; small commits.
- Ask before adding dependencies, running paid-API loops, or touching `.env`.
- New tests must not call paid APIs unless marked `@pytest.mark.paid`.

## Known issues (priority order)
1. Legal content needs lawyer review: 19 Act files in `data/legal_corpus/` (added 2026-12-02 from owner-supplied PDFs: BSA 2023 = Gazette text via `gazette_to_md.py`; Legal Services Authorities 1987, Hindu Minority and Guardianship 1956, Dowry Prohibition 1961 and Limitation 1963 = India Code-format text from government sites via `pdf_to_md.py` (source_name says which; the Dowry and Limitation prints still show the J&K exception, so check later amendments); the Limitation Schedule's 137 Articles via `scripts/schedule_articles_to_md.py` as `## Article N` (section "Article N"). UP Regulation of Urban Premises Tenancy Act 2021 (added 2026-12-03, jurisdiction IN-UP) = English translation from the UP Gazette of 24 Aug 2021, scanned: Tesseract OCR checked by hand against the page images, so proof-read it against the PDF; its Second Schedule (repair duties) is stored as `## Second Schedule` (section "Second Schedule"); it repealed the UP Urban Buildings Act 1972 from 2021-01-11 (pending 1972-Act cases continue under it, s.46(2)), so the three 1972 summaries carry `repealed_from`/`repealed_by`. Still missing: Guardians and Wards Act 1890 (the supplied copy misdefines "guardian"; needs India Code text). Industrial Relations Code, Code on Social Security and OSH Code are the 2020 Gazette text as enacted, converted with `scripts/gazette_to_md.py`. Per owner: all four Labour Codes in force from 21 Nov 2025; IRC s.104(1)/(1A) as amended by the IRC (Amendment) Act, 2026 (Act 1 of 2026, from the Gazette); OSH Code 2020 is the Gazette text as enacted. Curated summaries on Payment of Wages Act / Industrial Disputes Act carry a repeal note and `repealed_from`/`repealed_by` metadata (2025-11-21); the 5 IPC summaries are marked repealed by BNS from 2024-07-01. POSH Act 2013 is India Code text as on 1 Aug 2026) (BNS 2023 is the Gazette text as enacted, CG-DL-E-25122023-250883, converted 2026-12-02 with `scripts/gazette_to_md.py`; it replaced a reference compilation and corrected it in a few places: s.268 had s.269's title in its text, s.348 "dye" -> "die", words dropped in ss.129/208/227/229); IPC->BNS mapping `data/reference/ipc_bns_mapping.json`; UP Rent Act 1972 "30-day deposit return" claim in `curated_summaries.jsonl` (unverified; the 2021 Act s.11(2) says refund on the date vacant possession is taken over)
2. Approval checkpointer is in-memory (`get_checkpointer()` in `pipeline.py`): pending reviews are marked `expired` (410) after a restart. Local Postgres `DATABASE_URL` doesn't connect; fix it, then use a Postgres saver (needs `langgraph-checkpoint-postgres`)
3. DLSA referral covers UP only (`data/referral/up_dlsa_directory.json`, 74 of 75 districts — Amethi missing, 16 without phone). Document templates: single source `data/templates/document_templates.json` (served by the templates MCP server, drafting falls back to the file); wording needs lawyer review (the old MCP copy had drifted, the drafting agent's wording was kept)
4. Rate limits are shared through Redis (`RATE_LIMIT_BACKEND=redis`, Lua sliding window in `backend/utils/rate_limit.py`; per-process fallback while Redis is down; tests force `memory`); the Lua script is untested on a real server (Redis not running locally: `tests/test_rate_limit.py` skips that test). Checkpointer and run progress are still per-process
5. Cases are visible only to their creator, not firm colleagues (product decision)
6. Cited provisions ("BNS 318"): orchestrator extracts `cited_provisions`; research fetches the exact corpus text (`backend/rag/provisions.py`, Act name resolved with matching year) or lists it in `unresolved_provisions`. LLM extraction verified 2026-11-28: 15/15 real gpt-4o-mini cases (en/hi/hinglish, none invented) in `tests/test_orchestrator_live.py` (paid). The old keyword-routed MCP tools (`get_legal_provision`, `search_up_laws`) were removed 2026-12-03; `legal_reference` keeps only the exact `get_ipc_section`
7. Indian Kanoon API key not purchased (research reports `not_configured`). Kanoon is queried with `search_terms_en` (fallback `search_query_en`), never the user's own text (`research.case_law_query`)
8. Informal wording ("fired without notice") vs statute terms: mitigated. Orchestrator emits `search_terms_en` (statutory vocabulary; phrases with numbers dropped) as a third retrieval query. Verified 2026-11-28 with real gpt-4o-mini terms (54 calls): hit@5 1.0 in en/hi/hinglish, MRR@10 en 0.963 / hi 0.931 / hinglish 0.880. Re-check after prompt changes: `python -m backend.evaluation.generate_rewrites --out r.json` (paid) then `retrieval_eval --llm-rewrites r.json`

## Frontend
Screens: home page for signed-out visitors at `/` (`src/pages/Landing.tsx` + `landing.css`, copy EN/HI in `src/lib/landing.ts`: hero = 3D law constellation (`src/components/Constellation.tsx`, three.js, lazy-loaded; one point per real section from `public/data/constellation.json`, rebuilt by `python -m scripts.build_constellation` after corpus changes, a test checks it) driven by a scripted research demo, Acts legend, product screenshot with markers, statement band, steps, safeguards, roles, FAQ; display type Tiro Devanagari Hindi; images in `public/images/landing/` (README; missing files hide their slot); claims must stay true to the product, no invented customers/stats/contacts, counts come from the data, quotes exact from the corpus), sign-in and invite (split page: product panel + form), research workspace (composer with state/case pills and Ctrl+Enter, start panel with example questions — keep them to topics the corpus covers — and recent cases; answer first, facts/sources/draft in the side column; progress polling via client `run_id`, editable "Facts so far" panel, New matter, `?case=` preselects a case), cases list (`/cases`: search, status filter, counts) and case page (`/cases/:id`: title/notes/status via `PATCH /api/cases/{id}`, facts, documents, history of questions + reviews; question text only if `STORE_QUERY_TEXT`; documents download as Word via `GET /api/documents/{id}/download?lang=` (stdlib writer `backend/utils/docx.py`, no dependency) or PDF via the browser print dialog (`src/lib/print.ts`; browsers shape Devanagari correctly); non-final documents carry a DRAFT banner), Privacy Policy and Terms at `/privacy`, `/terms` (public; text in `src/lib/legal.ts`, DRAFTS for lawyer review with [placeholders] and reviewer notes; must describe the product truthfully — update them when data handling, providers or retention change; `legal.test.tsx` checks retention/token/session numbers against backend defaults), review queue (formatted answer, "Edit answer" for the text; read-only facts), firm admin (`/firm`, admins only: invite with one-time code/link, cancel or replace open invites, change roles, deactivate with confirm, today's tokens vs `DAILY_TOKEN_BUDGET`, per-member last activity). Look ("law library", since 2026-11-29; navy was dropped as too generic): bottle green `--brand` #1F3D30 / brass `--gold` #A9844A / ivory #F5F3EE, deepest green #10201A for dark bands; Source Serif 4 + Inter + Noto Sans/Serif Devanagari; UI labels EN/HI in `src/lib/i18n.tsx`. No UI kit or CSS framework (ask before adding npm deps; `three` approved 2026-12 for the home page only). Answer text is parsed from `analysis.render` output (`src/lib/answer.ts`; keep `CARD_HEADINGS` in sync with `HEADINGS`). Draft blanks: the requester fills them and saves (`PUT /api/approvals/{run_id}/draft` -> `Document` status `draft`, survives expiry); the reviewer sees the saved draft, can fill the rest, and approving stores the final text (reviewer edit > saved draft > generated; `edited_document_*` in the decision).

## Later
Sarvam voice, RAGAS + larger legal eval sets, deployment.
