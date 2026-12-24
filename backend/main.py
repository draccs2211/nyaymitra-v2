from fastapi import FastAPI, Depends, HTTPException, Query, status, BackgroundTasks, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.security import OAuth2PasswordRequestForm
from fastapi.responses import JSONResponse, Response
from sqlalchemy import func, text
from sqlalchemy.orm import Session
from pydantic import BaseModel, Field, field_validator
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from typing import Dict, Literal, Optional, List
from datetime import datetime
import asyncio
import logging
import os
import re
import uuid
import time

from backend.config import (
    ALLOW_OPEN_SIGNUP, API_THREADS, CORS_ORIGINS, DAILY_TOKEN_BUDGET, IS_PRODUCTION, STORE_QUERY_TEXT,
    RATE_LIMIT_APPROVAL_PER_MIN, RATE_LIMIT_AUTH_PER_MIN, RATE_LIMIT_QUERY_PER_MIN,
)
from backend.database.connection import get_db, get_db_factory, init_db
from backend.utils.audit import audit, client_ip
from backend.utils.rate_limit import limit_by_ip, limit_by_user
from backend.utils.redact import keyed_hash
from backend.logging_config import request_id_var, setup_logging
from backend.versioning import cache_version
from backend.database.models import Approval, User, Firm, Case, CaseFile, Document, QueryLog, RevokedToken
from backend.api.firms import router as firms_router
from backend.api.case_files import router as case_files_router
from backend.api.transcribe import router as transcribe_router
from backend.api.timeline import router as timeline_router
from backend.api.contradictions import router as contradictions_router
from backend.api.limitation import articles_router as limitation_articles_router, next_deadline, router as limitation_router
from backend.utils.cases import get_owned_case
from backend.utils.usage import IS_QUESTION, tokens_used_today
from backend.utils.invites import InviteError, find_usable_invite
from backend.utils.auth import (
    SECRET_KEY, verify_password, get_password_hash,
    get_current_user, get_token_claims, issue_token
)
from backend.utils.cache import (
    get_cached_query, set_cached_query,
    store_session, get_session, clear_session
)
from backend.agents.schemas import CaseFacts
from backend.agents.verification import case_law_links
from backend.utils.language_detector import detect_language
from backend.pipeline import (checkpointer_status, get_run, resume_pipeline, run_pipeline, run_progress,
                              setup_checkpointer)
from pydantic import ValidationError
from dotenv import load_dotenv

load_dotenv()

setup_logging()          # JSON in production, request IDs, PII redaction on every line
logger = logging.getLogger("nyaymitra.api")
access_logger = logging.getLogger("nyaymitra.access")

@asynccontextmanager
async def lifespan(app: FastAPI):
    """
    Production: schema is managed only by Alembic (`alembic upgrade head`);
    /ready reports 503 until the database is at the migration head.
    Development/test: create missing tables for convenience.
    Production refuses to start without FILE_ENCRYPTION_KEY (case files are encrypted with it).
    """
    if IS_PRODUCTION:
        from backend.utils.file_store import require_key
        require_key()
    # Pipeline runs, progress polls and other blocking calls all go through asyncio.to_thread. The default
    # pool has min(32, cores + 4) threads (6-8 on a small server), so a few running questions could hold every
    # thread and progress polls queued behind them.
    executor = ThreadPoolExecutor(max_workers=API_THREADS, thread_name_prefix="nyaymitra")
    asyncio.get_running_loop().set_default_executor(executor)
    if not IS_PRODUCTION:
        try:
            init_db()
            logger.info("Database tables ensured (non-production create_all)")
        except Exception as e:
            logger.warning("Database init skipped: %s", e)
    try:
        await asyncio.to_thread(setup_checkpointer)      # Postgres checkpoint tables (idempotent)
    except Exception as e:
        logger.error("Checkpointer setup failed (%s): queries will fail until the database is reachable",
                     type(e).__name__)
    try:
        db = get_db_factory()()
        try:
            expired = await expire_orphaned_approvals(db)
            if expired:
                logger.warning("Marked %d pending approvals expired (run state lost on restart)", expired)
            from backend.case_files.service import mark_interrupted
            interrupted = mark_interrupted(db)
            if interrupted:
                logger.warning("Marked %d case files interrupted (processing stopped by restart)", interrupted)
        finally:
            db.close()
    except Exception as e:
        logger.warning("Approval expiry sweep skipped: %s", e)
    # Load the embedding model before taking traffic (first query would otherwise wait for it)
    if os.getenv("WARM_UP_MODELS", "true").lower() == "true":
        try:
            from backend.rag.hybrid_search import hybrid_rag
            await asyncio.to_thread(hybrid_rag.warm_up)
            logger.info("Embedding model warmed up")
        except Exception as e:
            logger.warning("Model warm-up failed: %s", e)
        try:
            await asyncio.to_thread(warm_up_lookups)
            logger.info("Corpus lookups and fingerprints built")
        except Exception as e:
            logger.warning("Lookup warm-up failed: %s", type(e).__name__)
    try:
        yield
    finally:
        executor.shutdown(wait=False)


def warm_up_lookups() -> None:
    """What the first question would otherwise build: corpus list and section index, section order, cache
    fingerprints (source of the answer modules, corpus IDs), the Limitation Act's Articles."""
    from backend import limitation, versioning
    from backend.rag.hybrid_search import hybrid_rag
    hybrid_rag.warm_corpus()
    versioning.cache_version()
    limitation.articles()


def api_docs_urls(is_production: bool) -> dict:
    """Interactive API docs and the OpenAPI schema only outside production (no public API map)."""
    if is_production:
        return {"docs_url": None, "redoc_url": None, "openapi_url": None}
    return {"docs_url": "/docs", "redoc_url": "/redoc", "openapi_url": "/openapi.json"}


app = FastAPI(
    lifespan=lifespan,
    title="NyayMitra 2.0 API",
    description="AI-powered legal intelligence platform for Indian lawyers",
    version="2.0.0",
    **api_docs_urls(IS_PRODUCTION),
)

app.include_router(firms_router)
app.include_router(case_files_router)
app.include_router(transcribe_router)
app.include_router(timeline_router)
app.include_router(contradictions_router)
app.include_router(limitation_articles_router)
app.include_router(limitation_router)

app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS,          # explicit allow-list, never "*"
    allow_credentials=False,             # bearer tokens in headers, no cookies
    allow_methods=["GET", "POST"],
    allow_headers=["Authorization", "Content-Type"],
)


_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")


@app.middleware("http")
async def request_context(request: Request, call_next):
    """Request ID (accepts a sane X-Request-ID, else generates one) + access log."""
    incoming = request.headers.get("x-request-id", "")
    rid = incoming if _REQUEST_ID_RE.match(incoming) else uuid.uuid4().hex
    token = request_id_var.set(rid)
    start = time.perf_counter()
    status_code = 500
    try:
        response = await call_next(request)
        status_code = response.status_code
        response.headers["X-Request-ID"] = rid
        return response
    finally:
        access_logger.info(
            "%s %s -> %s", request.method, request.url.path, status_code,
            extra={"method": request.method, "path": request.url.path, "status": status_code,
                   "duration_ms": round((time.perf_counter() - start) * 1000, 1)},
        )
        request_id_var.reset(token)


# ─── Pydantic Models ────────────────────────────────────────────────────────

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class RegisterRequest(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    email: str = Field(max_length=254)
    password: str
    firm_name: Optional[str] = Field(default=None, max_length=200)
    invite_token: Optional[str] = Field(default=None, max_length=200)

    @field_validator("email")
    @classmethod
    def _email(cls, v: str) -> str:
        v = v.strip().lower()
        if not _EMAIL_RE.match(v):
            raise ValueError("invalid email address")
        return v

    @field_validator("password")
    @classmethod
    def _password(cls, v: str) -> str:
        # bcrypt only uses the first 72 bytes and errors beyond that
        if len(v) < 8 or len(v.encode("utf-8")) > 72:
            raise ValueError("password must be 8-72 bytes long")
        return v


class QueryRequest(BaseModel):
    query: str = Field(min_length=1, max_length=4000)
    # ISO 3166 code: IN (central) or IN-<state>, e.g. IN-UP. Part of the cache key;
    # retrieval does not filter by it yet.
    jurisdiction: str = Field(default="IN", pattern=r"^IN(-[A-Z]{2})?$")
    session_id: Optional[str] = Field(default=None, max_length=100)
    # Optional client-chosen run id (UUID) so a UI can poll GET /api/runs/{run_id} meanwhile
    run_id: Optional[str] = Field(
        default=None, pattern=r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")
    case_id: Optional[str] = Field(default=None, max_length=100)

class QueryResponse(BaseModel):
    session_id: str
    response: str
    confidence_score: float
    legal_domain: str
    missing_facts: List[str] = []           # facts that would change the analysis
    uncertainties: List[str] = []
    questions_for_lawyer: List[str] = []
    sources: List[str]
    source_details: List[dict] = []         # citation cards, one per entry of `sources` that is a corpus document
    next_steps: List[str]
    has_document: bool
    document_hindi: Optional[str] = None
    document_english: Optional[str] = None
    is_emergency: bool
    urgency_level: str = ""                 # CRITICAL / HIGH / MEDIUM when is_emergency
    support_reply: bool = False             # the writer may harm themselves: the reply is the support text only
    human_approval_needed: bool
    source_status: dict = {}                # per external source: ok / not_configured / unavailable / error
    missing_fields: List[str] = []          # facts the lawyer must fill into the draft
    unverified_citations: List[str] = []    # provisions in draft not found in research
    tokens_used: int = 0
    run_id: Optional[str] = None
    approval_status: str = "not_required"   # not_required / pending / approved / rejected
    case_facts: dict = {}                    # facts sheet of the matter after this message
    facts_changes: List[str] = []            # what this message added or corrected
    facts_status: str = ""                   # updated / unchanged / unavailable
    case_documents: List[str] = []           # passages of the case's files the answer was given ("FIR.pdf, p.2")
    # Indian Kanoon judgments (discovery only): {title, court, date, url}; the UI shows them under
    # the "powered by IKanoon" logo, as Indian Kanoon's API terms require
    case_law: List[Dict[str, str]] = []
    response_time_ms: int

MAX_DOCUMENT_CHARS = 50_000


class ApprovalRequest(BaseModel):
    decision: str                       # approved / rejected
    notes: str = ""
    edited_response: Optional[str] = None
    # approved only: the draft with its blanks filled; omitted = the saved/generated draft
    edited_document_english: Optional[str] = Field(default=None, max_length=MAX_DOCUMENT_CHARS)
    edited_document_hindi: Optional[str] = Field(default=None, max_length=MAX_DOCUMENT_CHARS)


class DraftSaveRequest(BaseModel):
    """The draft with blanks filled in, saved while the run awaits review."""
    document_english: Optional[str] = Field(default=None, max_length=MAX_DOCUMENT_CHARS)
    document_hindi: Optional[str] = Field(default=None, max_length=MAX_DOCUMENT_CHARS)


class CreateCaseRequest(BaseModel):
    title: str = Field(min_length=1, max_length=300)
    legal_domain: Optional[str] = "general"
    notes: Optional[str] = ""


class UpdateCaseRequest(BaseModel):
    """Fields left out stay as they are."""
    title: Optional[str] = Field(default=None, min_length=1, max_length=300)
    notes: Optional[str] = Field(default=None, max_length=10_000)
    status: Optional[Literal["active", "closed", "archived"]] = None

class TokenResponse(BaseModel):
    access_token: str
    token_type: str
    user_name: str
    user_role: str


def _to_response(result: dict, session_id: str, response_time_ms: int) -> QueryResponse:
    return QueryResponse(
        session_id=session_id,
        response=result.get("final_response", "No response generated"),
        confidence_score=result.get("confidence_score", 0.5),
        legal_domain=result.get("legal_domain", "general"),
        missing_facts=(result.get("case_analysis") or {}).get("missing_facts", []),
        uncertainties=(result.get("case_analysis") or {}).get("uncertainties", []),
        questions_for_lawyer=(result.get("case_analysis") or {}).get("questions_for_lawyer", []),
        sources=result.get("verified_sources", []),
        source_details=result.get("source_details", []),
        next_steps=result.get("next_steps", []),
        has_document=bool(result.get("draft_document")),
        document_hindi=result.get("document_hindi"),
        document_english=result.get("document_english"),
        is_emergency=result.get("is_emergency", False),
        urgency_level=result.get("urgency_level", ""),
        support_reply=result.get("emergency_type") == "self_harm" and bool(result.get("writer_at_risk")),
        human_approval_needed=result.get("human_approval_needed", False),
        source_status=result.get("source_status", {}),
        missing_fields=result.get("draft_missing_fields", []),
        unverified_citations=sorted(set(result.get("draft_unverified_citations", []))
                                    | set(result.get("analysis_unverified_citations", []))),
        tokens_used=int(result.get("tokens_used") or 0),
        run_id=result.get("run_id"),
        approval_status=result.get("approval_status", "not_required"),
        case_facts=result.get("case_facts") or {},
        facts_changes=result.get("facts_changes", []),
        facts_status=result.get("facts_status", ""),
        case_documents=list(dict.fromkeys(d.get("ref", "") for d in result.get("case_documents") or []
                                          if d.get("ref"))),
        case_law=case_law_links(result.get("kanoon_cases") or []),
        response_time_ms=response_time_ms,
    )


def can_review(reviewer: User, requester: User) -> bool:
    """
    Who may approve/reject a run:
    - solo user (no firm): only themselves
    - firm member's run: an admin or senior of the SAME firm (associates can't
      approve their own output)
    """
    if requester.firm_id is None:
        return reviewer.id == requester.id
    return reviewer.firm_id == requester.firm_id and reviewer.role in ("admin", "senior")


# ─── Startup ─────────────────────────────────────────────────────────────────

# ─── Health ───────────────────────────────────────────────────────────────────

@app.get("/")
async def root():
    return {
        "message": "NyayMitra 2.0 API",
        "status": "running",
        "version": "2.0.0",
        "docs": "/docs"
    }


@app.get("/health")
async def health():
    """Liveness: the process is up. No dependency checks (cheap, for restarts)."""
    return {"status": "ok", "version": "2.0.0"}


def _check_database(db: Session) -> dict:
    try:
        db.execute(text("SELECT 1"))
        return {"ok": True}
    except Exception as e:
        return {"ok": False, "error": type(e).__name__}


def _check_schema(db: Session) -> dict:
    try:
        from backend.database.schema import schema_status
        return schema_status(db.connection())
    except Exception as e:
        return {"ok": False, "error": type(e).__name__}


def _check_corpus() -> dict:
    try:
        from backend.rag.hybrid_search import hybrid_rag
        count = hybrid_rag.collection.count()
        return {"ok": count > 0, "documents": count}
    except Exception as e:
        return {"ok": False, "error": type(e).__name__}


def _rerank_check() -> dict:
    """Cohere rerank: configured and not paused after a failed call (429 = trial key limit used up)."""
    try:
        from backend.rag.hybrid_search import hybrid_rag
        status = hybrid_rag.rerank_status()
    except Exception as e:
        return {"ok": False, "error": type(e).__name__}
    return {"ok": status["state"] == "ok", **status}


def _case_law_check() -> dict:
    """Indian Kanoon: key set and the last search not refused/failed (403 = token or prepaid balance)."""
    try:
        from backend.agents.research import case_law_status
        status = case_law_status()
    except Exception as e:
        return {"ok": False, "error": type(e).__name__}
    return {"ok": status["state"] == "ok", **status}


@app.get("/ready")
async def ready(db: Session = Depends(get_db)):
    """
    Readiness: can this instance serve queries? 503 if a required dependency
    (database, loaded corpus, OpenAI key) is missing. Optional ones (Redis,
    Cohere, Indian Kanoon) only mark the response "degraded".
    """
    from backend.config import OPENAI_API_KEY
    from backend.utils.cache import redis_available
    db_check = _check_database(db)
    schema = _check_schema(db) if db_check["ok"] else {"ok": False, "error": "database unavailable"}
    required = {
        "database": db_check,
        "corpus": _check_corpus(),
        "openai_key": {"ok": bool(OPENAI_API_KEY)},
        "checkpointer": await asyncio.to_thread(checkpointer_status),
    }
    optional = {
        "redis": {"ok": redis_available()},
        "cohere_rerank": _rerank_check(),
        "indian_kanoon": _case_law_check(),
    }
    # Schema drift blocks traffic in production. In dev/test tables come from
    # create_all (no Alembic revision), so it's only informational there.
    if IS_PRODUCTION:
        required["schema"] = schema
    else:
        optional["schema"] = schema
    is_ready = all(c["ok"] for c in required.values())
    status_text = "ready" if is_ready and all(c["ok"] for c in optional.values()) else (
        "degraded" if is_ready else "not_ready")
    body = {"status": status_text, "checks": {**required, **optional}}
    return JSONResponse(status_code=200 if is_ready else 503, content=body)


# ─── Auth Routes ──────────────────────────────────────────────────────────────

@app.post("/api/auth/register", response_model=TokenResponse,
          dependencies=[Depends(limit_by_ip("register", RATE_LIMIT_AUTH_PER_MIN))])
async def register(request: RegisterRequest, http: Request,
                   db: Session = Depends(get_db), db_factory=Depends(get_db_factory)):
    existing = db.query(User).filter(User.email == request.email).first()
    if existing:
        raise HTTPException(status_code=400, detail="Email already registered")

    invite = None
    firm = None
    if request.invite_token:
        try:
            invite = find_usable_invite(db, request.invite_token, request.email)
        except InviteError:
            raise HTTPException(status_code=400, detail="Invalid or expired invite")
        firm_id, role = invite.firm_id, invite.role
    elif ALLOW_OPEN_SIGNUP:
        if request.firm_name:
            firm = Firm(name=request.firm_name, email=request.email)
            db.add(firm)
            db.flush()
        firm_id, role = (firm.id if firm else None), ("admin" if firm else "associate")
    else:
        raise HTTPException(status_code=403, detail="Registration is by invitation only")

    user = User(
        name=request.name,
        email=request.email,
        hashed_password=get_password_hash(request.password),
        firm_id=firm_id,
        role=role,
    )
    db.add(user)
    db.flush()
    if invite is not None:
        invite.used_at, invite.used_by = datetime.utcnow(), user.id
    db.commit()
    db.refresh(user)
    audit(db_factory, "auth.register", user_id=user.id, ip=client_ip(http),
          details={"role": user.role, "created_firm": firm is not None, "via_invite": invite is not None})

    token = issue_token(user)

    return TokenResponse(
        access_token=token,
        token_type="bearer",
        user_name=user.name,
        user_role=user.role
    )


@app.post("/api/auth/login", response_model=TokenResponse,
          dependencies=[Depends(limit_by_ip("login", RATE_LIMIT_AUTH_PER_MIN))])
async def login(
    http: Request,
    form_data: OAuth2PasswordRequestForm = Depends(),
    db: Session = Depends(get_db),
    db_factory=Depends(get_db_factory),
):
    email = form_data.username.strip().lower()
    user = db.query(User).filter(User.email == email).first()
    if not user or not user.is_active or not verify_password(form_data.password, user.hashed_password):
        audit(db_factory, "auth.login_failed", user_id=user.id if user else None, ip=client_ip(http),
              details={"email_hmac": keyed_hash(email, SECRET_KEY)})
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect email or password"
        )
    audit(db_factory, "auth.login", user_id=user.id, ip=client_ip(http))

    token = issue_token(user)

    return TokenResponse(
        access_token=token,
        token_type="bearer",
        user_name=user.name,
        user_role=user.role
    )


@app.get("/api/auth/me")
async def get_me(current_user: User = Depends(get_current_user)):
    return {
        "id": current_user.id,
        "name": current_user.name,
        "email": current_user.email,
        "role": current_user.role,
        "firm_id": current_user.firm_id
    }


@app.post("/api/auth/logout")
async def logout(
    http: Request,
    claims: dict = Depends(get_token_claims),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    db_factory=Depends(get_db_factory),
):
    """Revoke the token used for this request."""
    jti = claims.get("jti")
    if jti and db.get(RevokedToken, jti) is None:
        db.add(RevokedToken(jti=jti, expires_at=datetime.utcfromtimestamp(int(claims["exp"]))))
        db.commit()
    audit(db_factory, "auth.logout", user_id=current_user.id, ip=client_ip(http))
    return {"status": "logged_out"}


@app.post("/api/auth/logout-all")
async def logout_all(
    http: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    db_factory=Depends(get_db_factory),
):
    """Revoke every token of the current user (e.g. lost device)."""
    current_user.token_version = (current_user.token_version or 0) + 1
    db.commit()
    audit(db_factory, "auth.logout_all", user_id=current_user.id, ip=client_ip(http))
    return {"status": "logged_out_everywhere"}


# ─── Query Routes ─────────────────────────────────────────────────────────────

@app.post("/api/query", response_model=QueryResponse)
async def process_query(
    request: QueryRequest,
    http: Request,
    background_tasks: BackgroundTasks,
    current_user: User = Depends(limit_by_user("query", RATE_LIMIT_QUERY_PER_MIN)),
    db: Session = Depends(get_db),
    db_factory=Depends(get_db_factory),
):
    start_time = time.time()
    case = get_owned_case(db, request.case_id, current_user) if request.case_id else None  # 404 if not theirs
    session_id = request.session_id or str(uuid.uuid4())

    # Conversation history and the facts sheet so far. A case's saved sheet wins;
    # otherwise the session's (e.g. a chat started before a case was attached).
    session_data = get_session(session_id, user_id=current_user.id) or {}
    conversation_history = session_data.get("history", [])
    previous_facts = (case.facts if case is not None and case.facts else None) or session_data.get("facts") or {}

    drafts = await _known_drafts(db, case, current_user, session_data.get("drafts"))

    # Detect language
    language = detect_language(request.query)

    # Check query cache. Not for a case with files: the answer depends on its documents
    # (and must not be stored outside the case).
    has_files = case is not None and db.query(CaseFile.id).filter(
        CaseFile.case_id == case.id, CaseFile.status == "ready").first() is not None
    cacheable = not request.session_id and not previous_facts and not has_files and not drafts
    version = cache_version()
    cached = get_cached_query(request.query, scope=current_user.id, language=language,
                              jurisdiction=request.jurisdiction, version=version) if cacheable else None
    if cached:
        _save_session(db, case, session_id, current_user.id, session_data, request.query, cached, drafts)
        return _to_response(cached, session_id, int((time.time() - start_time) * 1000))

    # Daily LLM budget per firm (or per user without a firm)
    if DAILY_TOKEN_BUDGET and tokens_used_today(db, current_user) >= DAILY_TOKEN_BUDGET:
        raise HTTPException(
            status_code=429,
            detail="Daily AI usage limit reached for your firm. It resets at 00:00 UTC.",
        )

    # finished runs without review are deleted, so the Approval row also counts as "used"
    if request.run_id and (db.get(Approval, request.run_id) is not None
                           or await get_run(request.run_id) is not None):
        raise HTTPException(status_code=409, detail="run_id already used")

    # Run pipeline
    try:
        result = await run_pipeline(
            run_id=request.run_id,
            query=request.query,
            session_id=session_id,
            user_id=current_user.id,
            conversation_history=conversation_history,
            jurisdiction=request.jurisdiction,
            case_facts=previous_facts,
            case_id=case.id if case is not None else None,
            drafts=drafts,
            earlier_questions=session_data.get("questions") or [],
        )
    except Exception:
        logger.exception("Pipeline failed (user=%s session=%s)", current_user.id, session_id)
        raise HTTPException(status_code=500, detail="Internal error while processing the query")

    # The writer spoke of ending their own life (support reply, K5): what the message says about them is not a
    # fact of the matter, so the sheet stays as it was (it is saved on the case and read by every later step)
    if result.get("emergency_type") == "self_harm" and result.get("writer_at_risk"):
        result["case_facts"], result["facts_changes"] = previous_facts, []

    response_time = int((time.time() - start_time) * 1000)
    logger.info("Query completed", extra={
        "run_id": result.get("run_id"), "user_id": current_user.id, "latency_ms": response_time,
        "tokens_used": int(result.get("tokens_used") or 0), "approval_status": result.get("approval_status"),
        "legal_domain": result.get("legal_domain"), "is_emergency": bool(result.get("is_emergency")),
    })

    _save_session(db, case, session_id, current_user.id, session_data, request.query, result, drafts)

    if result.get("approval_status") == "pending" and result.get("run_id"):
        db.add(Approval(
            run_id=result["run_id"], requester_id=current_user.id, firm_id=current_user.firm_id,
            case_id=request.case_id, document_type=result.get("document_type") or None,
        ))
        db.commit()

    # Cache only final, non-emergency responses — never ones awaiting review
    if (cacheable and not result.get("is_emergency")
            and result.get("approval_status") == "not_required"
            # a recap is of this moment, small talk and chat questions are about this chat
            and result.get("requested_actions") not in (["case_summary"], ["conversation"])):
        set_cached_query(request.query, result, scope=current_user.id, language=language,
                         jurisdiction=request.jurisdiction, version=version)

    # Log query + audit in background (own sessions; no client text in the audit)
    background_tasks.add_task(
        log_query, db_factory, current_user.id, request.case_id,
        request.query, language, result, response_time
    )
    background_tasks.add_task(
        audit, db_factory, "query.run", user_id=current_user.id,
        resource=f"run:{result.get('run_id', '')}", ip=client_ip(http),
        details={"case_id": request.case_id, "approval_status": result.get("approval_status"),
                 "is_emergency": bool(result.get("is_emergency"))},
    )

    return _to_response(result, session_id, response_time)


@app.get("/api/runs/{run_id}")
async def get_run_progress(
    run_id: str,
    current_user: User = Depends(get_current_user),
):
    """Progress of the caller's own run (poll while POST /api/query is in flight)."""
    progress = await run_progress(run_id)
    if progress is None or progress.pop("user_id", None) != current_user.id:
        raise HTTPException(status_code=404, detail="Run not found")
    return progress


# ─── Approval Routes ──────────────────────────────────────────────────────────

_EXPIRED_DETAIL = ("This review has expired: its run state was removed (retention period) "
                   "or lost (server restart with the in-memory checkpointer). Please run the query again.")


def _approval_visible_to(user: User, row: Approval, requester: User, *, review: bool) -> bool:
    if can_review(user, requester):
        return True
    return not review and user.id == row.requester_id


def _load_approval(run_id: str, current_user: User, db: Session, *, review: bool) -> Approval:
    row = db.get(Approval, run_id)
    requester = db.get(User, row.requester_id) if row else None
    if row is None or requester is None or not _approval_visible_to(current_user, row, requester, review=review):
        # 404, not 403: don't reveal that the run exists
        raise HTTPException(status_code=404, detail="Run not found")
    return row


def _expire(db: Session, row: Approval) -> None:
    row.status = "expired"
    row.decided_at = datetime.utcnow()
    db.commit()


async def expire_orphaned_approvals(db: Session) -> int:
    """Mark pending approvals whose run state no longer exists as expired."""
    count = 0
    for row in db.query(Approval).filter(Approval.status == "pending").all():
        if await get_run(row.run_id) is None:
            row.status, row.decided_at = "expired", datetime.utcnow()
            count += 1
    if count:
        db.commit()
    return count


@app.get("/api/approvals")
async def list_approvals(
    status_filter: Literal["pending", "approved", "rejected", "expired", "all"] = Query("pending", alias="status"),
    current_user: User = Depends(limit_by_user("approval", RATE_LIMIT_APPROVAL_PER_MIN)),
    db: Session = Depends(get_db),
):
    """
    Review queue. Admins/seniors see their firm's requests; everyone sees their own.
    Metadata only — open a run with GET /api/approvals/{run_id}.
    """
    visible = Approval.requester_id == current_user.id
    if current_user.firm_id and current_user.role in ("admin", "senior"):
        visible = visible | (Approval.firm_id == current_user.firm_id)
    q = db.query(Approval).filter(visible)
    if status_filter != "all":
        q = q.filter(Approval.status == status_filter)
    rows = q.order_by(Approval.created_at.desc()).limit(100).all()
    return [
        {
            "run_id": r.run_id, "status": r.status, "requester_id": r.requester_id,
            "case_id": r.case_id, "document_type": r.document_type,
            "created_at": r.created_at.isoformat() if r.created_at else None,
            "decided_at": r.decided_at.isoformat() if r.decided_at else None,
            "reviewer_id": r.reviewer_id,
        }
        for r in rows
    ]


@app.get("/api/approvals/{run_id}", response_model=QueryResponse)
async def get_approval(
    run_id: str,
    http: Request,
    db_factory=Depends(get_db_factory),
    current_user: User = Depends(limit_by_user("approval", RATE_LIMIT_APPROVAL_PER_MIN)),
    db: Session = Depends(get_db)
):
    """View a run's response and approval status (requester or eligible reviewer)."""
    row = _load_approval(run_id, current_user, db, review=False)
    run = await get_run(run_id)
    if run is None:
        if row.status == "pending":
            _expire(db, row)
        raise HTTPException(status_code=410, detail=_EXPIRED_DETAIL)
    audit(db_factory, "approval.view", user_id=current_user.id, resource=f"run:{run_id}", ip=client_ip(http))
    return _to_response(_with_saved_draft(run, _run_document(db, run_id)), run.get("session_id", ""), 0)


def _run_document(db: Session, run_id: str) -> Optional[Document]:
    return db.query(Document).filter(Document.run_id == run_id).order_by(Document.created_at.desc()).first()


def _with_saved_draft(run: dict, doc: Optional[Document]) -> dict:
    """Run state with the requester's saved (blank-filled) draft in place of the generated one."""
    if doc is None or doc.status != "draft":
        return run
    out = dict(run)
    if doc.content_english is not None:
        out["document_english"] = doc.content_english
    if doc.content_hindi is not None:
        out["document_hindi"] = doc.content_hindi
    return out


@app.put("/api/approvals/{run_id}/draft")
async def save_draft(
    run_id: str,
    request: DraftSaveRequest,
    http: Request,
    db_factory=Depends(get_db_factory),
    current_user: User = Depends(limit_by_user("approval", RATE_LIMIT_APPROVAL_PER_MIN)),
    db: Session = Depends(get_db),
):
    """
    Save the draft with its blanks filled while it awaits review (requester or
    eligible reviewer). Stored as a Document with status 'draft', so the work
    survives even if the pending run expires; approval turns it 'final'.
    """
    row = _load_approval(run_id, current_user, db, review=False)
    if row.status != "pending":
        raise HTTPException(status_code=409, detail=f"Run is {row.status}, not pending")
    doc = _run_document(db, run_id)
    if doc is None:
        run = await get_run(run_id)
        if run is None or not run.get("draft_document"):
            raise HTTPException(status_code=409, detail="This run has no draft to save")
        doc = Document(case_id=row.case_id, user_id=row.requester_id, run_id=run_id,
                       doc_type=run.get("document_type"), content_english=run.get("document_english"),
                       content_hindi=run.get("document_hindi"), status="draft")
        db.add(doc)
    if request.document_english is not None:
        doc.content_english = request.document_english
    if request.document_hindi is not None:
        doc.content_hindi = request.document_hindi
    db.commit()
    audit(db_factory, "approval.draft_save", user_id=current_user.id, resource=f"run:{run_id}", ip=client_ip(http))
    return {"run_id": run_id, "document_id": doc.id, "status": "draft"}


@app.post("/api/approvals/{run_id}", response_model=QueryResponse)
async def decide_approval(
    run_id: str,
    request: ApprovalRequest,
    http: Request,
    db_factory=Depends(get_db_factory),
    current_user: User = Depends(limit_by_user("approval", RATE_LIMIT_APPROVAL_PER_MIN)),
    db: Session = Depends(get_db)
):
    """Approve or reject a pending run (eligible reviewer only). Saves the draft as a Document."""
    row = _load_approval(run_id, current_user, db, review=True)
    if row.status == "expired":
        raise HTTPException(status_code=410, detail=_EXPIRED_DETAIL)
    if row.status != "pending":
        raise HTTPException(status_code=409, detail=f"Run is {row.status}, not pending")
    if await get_run(run_id) is None:
        _expire(db, row)
        raise HTTPException(status_code=410, detail=_EXPIRED_DETAIL)
    saved = _run_document(db, run_id)
    saved = saved if saved is not None and saved.status == "draft" else None
    approving = request.decision == "approved"
    doc_en = request.edited_document_english
    doc_hi = request.edited_document_hindi
    if approving and saved is not None:
        doc_en = saved.content_english if doc_en is None else doc_en
        doc_hi = saved.content_hindi if doc_hi is None else doc_hi
    try:
        result = await resume_pipeline(run_id, {
            "decision": request.decision,
            "reviewer_id": current_user.id,      # from token, never from body
            "notes": request.notes,
            "edited_response": request.edited_response,
            "edited_document_english": doc_en if approving else request.edited_document_english,
            "edited_document_hindi": doc_hi if approving else request.edited_document_hindi,
        })
    except ValidationError as e:
        raise HTTPException(status_code=422, detail=e.errors(include_url=False, include_context=False))
    except ValueError as e:
        raise HTTPException(status_code=409, detail=str(e))

    row.status = result.get("approval_status", request.decision)
    row.reviewer_id = current_user.id
    row.decided_at = datetime.utcnow()
    if result.get("draft_document"):
        # Approved: the final text (filled blanks included). Rejected: keep what was saved/generated.
        doc = saved or Document(case_id=row.case_id, user_id=row.requester_id, run_id=run_id,
                                doc_type=result.get("document_type"))
        if saved is None:
            db.add(doc)
        if row.status == "approved" or saved is None:
            doc.content_english = result.get("document_english")
            doc.content_hindi = result.get("document_hindi")
        doc.status = "final" if row.status == "approved" else "rejected"
    db.commit()

    audit(db_factory, "approval.decide", user_id=current_user.id, resource=f"run:{run_id}",
          ip=client_ip(http), details={"decision": request.decision,
                                       "edited": request.edited_response is not None,
                                       "edited_document": bool((result.get("approval") or {}).get("edited_document")),
                                       "requester_id": row.requester_id})
    return _to_response(result, result.get("session_id", ""), 0)


def log_query(db_factory, user_id, case_id, query, language, result, response_time):
    """Background task: opens its own session (the request's is closed by now)."""
    db = db_factory()
    try:
        log = QueryLog(
            user_id=user_id,
            case_id=case_id,
            query=query if STORE_QUERY_TEXT else None,
            query_hmac=keyed_hash(query, SECRET_KEY),
            query_chars=len(query),
            language=language,
            legal_domain=result.get("legal_domain", "general"),
            confidence_score=result.get("confidence_score", 0.5),
            response_time_ms=response_time,
            is_emergency=result.get("is_emergency", False),
            tokens_used=int(result.get("tokens_used") or 0),
        )
        db.add(log)
        db.commit()
    except Exception:
        db.rollback()
        logger.exception("Failed to write query log (user=%s)", user_id)
    finally:
        db.close()


SESSION_TTL_SECONDS = 3600


MAX_SESSION_QUESTIONS = 60          # "what was my first question?": kept longer than the full messages
MAX_SESSION_QUESTION_CHARS = 300
MAX_SESSION_DRAFTS = 3              # a notice, then the plaint, then "make that notice firmer"


def _draft_of(run: dict, case_id: Optional[str]) -> dict:
    return {"english": run.get("document_english") or "", "hindi": run.get("document_hindi") or "",
            "document_type": run.get("document_type") or "other",
            "missing_fields": run.get("draft_missing_fields") or [],
            "unverified": run.get("draft_unverified_citations") or [],
            "run_id": run.get("run_id") or "", "case_id": case_id or ""}


def _with_saved_text(db: Session, user: User, draft: dict) -> dict:
    """Text the lawyer saved or the reviewer approved wins over the generated text."""
    doc = _run_document(db, draft["run_id"]) if draft.get("run_id") else None
    if doc is None or doc.user_id != user.id:
        return draft
    return {**draft, "english": doc.content_english or draft.get("english") or "",
            "hindi": doc.content_hindi or draft.get("hindi") or ""}


async def _known_drafts(db: Session, case: Optional[Case], user: User, kept: Optional[list]) -> list:
    """The drafts "make it firmer" can refer to, newest first: those of the chat, else the case's latest one
    whose run or saved document still exists."""
    # never carry a draft into another matter
    drafts = [d for d in kept or [] if case is None or d.get("case_id") in ("", None, case.id)]
    if not drafts and case is not None:
        row = db.query(Approval).filter(
            Approval.case_id == case.id, Approval.requester_id == user.id, Approval.document_type.isnot(None),
        ).order_by(Approval.created_at.desc()).first()
        if row is not None:
            run = await get_run(row.run_id) or {}
            drafts = [_draft_of({**run, "run_id": row.run_id, "document_type": row.document_type}, case.id)]
    drafts = [_with_saved_text(db, user, d) for d in drafts]
    return [d for d in drafts if d.get("english") or d.get("hindi")]


def _save_session(db: Session, case: Optional[Case], session_id: str, user_id: str,
                  session: dict, query: str, result: dict, drafts: list) -> None:
    """Store messages, questions, facts sheet and latest drafts in the session (1 h); the sheet also on
    the case if one is attached."""
    facts = result.get("case_facts") or {}
    history = session.get("history", []) + [{"role": "user", "content": query},
                                            {"role": "assistant", "content": result.get("final_response", "")}]
    questions = (session.get("questions") or []) + [
        query if len(query) <= MAX_SESSION_QUESTION_CHARS else query[:MAX_SESSION_QUESTION_CHARS] + "…"]
    if len(questions) > MAX_SESSION_QUESTIONS:         # the first one stays
        questions = questions[:1] + questions[-(MAX_SESSION_QUESTIONS - 1):]
    if result.get("draft_document"):
        # a changed draft takes the place of the version it was made from
        replaced = ((result.get("previous_draft") or {}).get("run_id")
                    if "revise_draft" in (result.get("requested_actions") or []) else None)
        drafts = [_draft_of(result, case.id if case is not None else None)] \
            + [d for d in drafts if not replaced or d.get("run_id") != replaced]
    store_session(session_id, {"history": history[-20:], "questions": questions, "facts": facts,
                               "drafts": drafts[:MAX_SESSION_DRAFTS]},
                  user_id=user_id, ttl=SESSION_TTL_SECONDS)
    if case is not None and facts and facts != (case.facts or {}):
        case.facts = facts
        db.commit()


# ─── Case Routes ──────────────────────────────────────────────────────────────

@app.post("/api/cases")
async def create_case(
    request: CreateCaseRequest,
    http: Request,
    db_factory=Depends(get_db_factory),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    case = Case(
        user_id=current_user.id,
        firm_id=current_user.firm_id,
        title=request.title,
        legal_domain=request.legal_domain,
        notes=request.notes
    )
    db.add(case)
    db.commit()
    db.refresh(case)
    audit(db_factory, "case.create", user_id=current_user.id, resource=f"case:{case.id}", ip=client_ip(http))
    return {"id": case.id, "title": case.title, "status": "created"}


def _iso(dt) -> Optional[str]:
    return dt.isoformat() if dt else None


@app.get("/api/cases")
async def get_cases(
    status_filter: Literal["active", "closed", "archived", "all"] = Query("all", alias="status"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """The user's cases with activity counts (no client text beyond the title)."""
    q = db.query(Case).filter(Case.user_id == current_user.id)
    if status_filter != "all":
        q = q.filter(Case.status == status_filter)
    cases = q.order_by(Case.updated_at.desc(), Case.created_at.desc()).limit(200).all()
    ids = [c.id for c in cases]
    def counts(model, col):
        if not ids:
            return {}
        rows = db.query(col, func.count(), func.max(model.created_at)).filter(col.in_(ids)).group_by(col).all()
        return {cid: (n, last) for cid, n, last in rows}
    queries = counts(QueryLog, QueryLog.case_id)
    docs = counts(Document, Document.case_id)

    def last_activity(c):
        times = [t for t in (c.updated_at, c.created_at, queries.get(c.id, (0, None))[1],
                             docs.get(c.id, (0, None))[1]) if t]
        return _iso(max(times)) if times else None

    return [
        {
            "id": c.id,
            "title": c.title,
            "legal_domain": c.legal_domain,
            "status": c.status,
            "created_at": _iso(c.created_at),
            "last_activity": last_activity(c),
            "query_count": queries.get(c.id, (0, None))[0],
            "document_count": docs.get(c.id, (0, None))[0],
            "fact_count": len((c.facts or {}).get("items") or []),
            "next_deadline": next_deadline(c),
        }
        for c in cases
    ]


@app.get("/api/cases/{case_id}")
async def get_case(
    case_id: str,
    http: Request,
    db_factory=Depends(get_db_factory),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """Everything about one case: details, facts sheet, documents, reviews and question history."""
    case = get_owned_case(db, case_id, current_user)
    audit(db_factory, "case.view", user_id=current_user.id, resource=f"case:{case_id}", ip=client_ip(http))
    docs = db.query(Document).filter(Document.case_id == case_id, Document.user_id == current_user.id)         .order_by(Document.created_at.desc()).all()
    reviews = db.query(Approval).filter(Approval.case_id == case_id, Approval.requester_id == current_user.id)         .order_by(Approval.created_at.desc()).limit(100).all()
    questions = db.query(QueryLog).filter(QueryLog.case_id == case_id, QueryLog.user_id == current_user.id)         .order_by(QueryLog.created_at.desc()).limit(100).all()
    return {
        "id": case.id,
        "title": case.title,
        "legal_domain": case.legal_domain,
        "status": case.status,
        "notes": case.notes,
        "created_at": _iso(case.created_at),
        "updated_at": _iso(case.updated_at),
        "closed_at": _iso(case.closed_at),
        "facts": _facts_payload(case.facts),
        "documents": [
            {"id": d.id, "run_id": d.run_id, "doc_type": d.doc_type, "status": d.status,
             "content_english": d.content_english, "content_hindi": d.content_hindi,
             "created_at": _iso(d.created_at)}
            for d in docs
        ],
        "reviews": [
            {"run_id": r.run_id, "status": r.status, "document_type": r.document_type,
             "created_at": _iso(r.created_at), "decided_at": _iso(r.decided_at)}
            for r in reviews
        ],
        # Question text only when STORE_QUERY_TEXT is on (data minimisation: off by default)
        "questions": [
            {"created_at": _iso(q.created_at), "language": q.language, "legal_domain": q.legal_domain,
             "is_emergency": bool(q.is_emergency), "query": q.query}
            for q in questions
        ],
        "query_text_stored": bool(STORE_QUERY_TEXT),
    }


@app.patch("/api/cases/{case_id}")
async def update_case(
    case_id: str,
    request: UpdateCaseRequest,
    http: Request,
    db_factory=Depends(get_db_factory),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    case = get_owned_case(db, case_id, current_user)
    changes = request.model_dump(exclude_none=True)
    if "title" in changes:
        changes["title"] = changes["title"].strip()
        if not changes["title"]:
            raise HTTPException(status_code=422, detail="title must not be empty")
    if "status" in changes and changes["status"] != case.status:
        # case files are deleted RETENTION_CASE_FILES_DAYS after closing; reopening (or
        # archiving instead) stops that clock
        case.closed_at = datetime.utcnow() if changes["status"] == "closed" else None
    for field, value in changes.items():
        setattr(case, field, value)
    db.commit()
    audit(db_factory, "case.update", user_id=current_user.id, resource=f"case:{case_id}", ip=client_ip(http),
          details={"fields": sorted(changes)})
    return {"id": case.id, "title": case.title, "status": case.status, "notes": case.notes,
            "updated_at": _iso(case.updated_at), "closed_at": _iso(case.closed_at)}


class FactsRequest(BaseModel):
    """The lawyer's edited facts sheet (replaces the stored one). Items they typed carry source='lawyer'."""
    summary: str = Field(default="", max_length=2000)
    items: List[dict] = Field(default_factory=list, max_length=200)


def _facts_payload(facts: dict) -> dict:
    return CaseFacts.model_validate(facts or {}).model_dump()


@app.get("/api/cases/{case_id}/facts")
async def get_case_facts(
    case_id: str,
    http: Request,
    db_factory=Depends(get_db_factory),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    case = get_owned_case(db, case_id, current_user)
    audit(db_factory, "case.facts_view", user_id=current_user.id, resource=f"case:{case_id}", ip=client_ip(http))
    return _facts_payload(case.facts)


@app.put("/api/cases/{case_id}/facts")
async def put_case_facts(
    case_id: str,
    request: FactsRequest,
    http: Request,
    db_factory=Depends(get_db_factory),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    case = get_owned_case(db, case_id, current_user)
    case.facts = _facts_payload(request.model_dump())
    db.commit()
    audit(db_factory, "case.facts_edit", user_id=current_user.id, resource=f"case:{case_id}", ip=client_ip(http),
          details={"items": len(case.facts["items"])})
    return case.facts


@app.put("/api/sessions/{session_id}/facts")
async def put_session_facts(
    session_id: str,
    request: FactsRequest,
    current_user: User = Depends(get_current_user),
):
    """Edit the facts sheet of a chat without a case (kept 1 h, like the conversation)."""
    data = get_session(session_id, user_id=current_user.id)
    if data is None:
        raise HTTPException(status_code=404, detail="Session not found or expired")
    data["facts"] = _facts_payload(request.model_dump())
    store_session(session_id, data, user_id=current_user.id, ttl=SESSION_TTL_SECONDS)
    return data["facts"]


@app.delete("/api/sessions/{session_id}", status_code=204)
async def delete_session(session_id: str, current_user: User = Depends(get_current_user)):
    """Start a new matter: forget this chat's history and facts. Facts saved on a case stay."""
    clear_session(session_id, user_id=current_user.id)


# ─── Document Routes ───────────────────────────────────────────────────────────

@app.get("/api/documents")
async def list_my_documents(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    docs = db.query(Document).filter(Document.user_id == current_user.id) \
        .order_by(Document.created_at.desc()).limit(100).all()
    return [
        {"id": d.id, "case_id": d.case_id, "run_id": d.run_id, "doc_type": d.doc_type,
         "status": d.status, "created_at": d.created_at.isoformat() if d.created_at else None}
        for d in docs
    ]


DOCX_MEDIA_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
DRAFT_BANNER = {"en": "DRAFT — NOT APPROVED. Do not send.", "hi": "मसौदा — स्वीकृत नहीं। न भेजें।"}


def _download_name(doc: Document, case: Optional[Case], lang: str) -> str:
    """ASCII file name, e.g. legal_notice_Ramesh_v_ABC_2026-11-29_en.docx (Hindi titles drop out)."""
    parts = [doc.doc_type or "document"]
    if case is not None:
        parts.append(case.title)
    parts += [(doc.created_at or datetime.utcnow()).strftime("%Y-%m-%d"), lang]
    name = "_".join(re.sub(r"[^A-Za-z0-9]+", "_", p).strip("_") for p in parts)
    return re.sub(r"_+", "_", name).strip("_")[:120] + ".docx"


@app.get("/api/documents/{doc_id}/download")
async def download_document(
    doc_id: str,
    http: Request,
    lang: Literal["en", "hi"] = "en",
    db_factory=Depends(get_db_factory),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """The document as Word (.docx). Anything not approved carries a DRAFT banner."""
    from backend.utils.docx import build_docx
    doc = db.query(Document).filter(Document.id == doc_id, Document.user_id == current_user.id).first()
    if doc is None:
        raise HTTPException(status_code=404, detail="Document not found")
    text = doc.content_hindi if lang == "hi" else doc.content_english
    if not text:
        raise HTTPException(status_code=404, detail="No text in this language")
    case = db.get(Case, doc.case_id) if doc.case_id else None
    name = _download_name(doc, case, lang)
    data = build_docx(text, title=(doc.doc_type or "document").replace("_", " ").title(), lang=lang,
                      banner="" if doc.status == "final" else DRAFT_BANNER[lang])
    audit(db_factory, "document.download", user_id=current_user.id, resource=f"document:{doc_id}",
          ip=client_ip(http), details={"lang": lang, "status": doc.status})
    return Response(content=data, media_type=DOCX_MEDIA_TYPE,
                    headers={"Content-Disposition": f'attachment; filename="{name}"',
                             "Cache-Control": "no-store"})


@app.get("/api/documents/{case_id}")
async def get_documents(
    case_id: str,
    http: Request,
    db_factory=Depends(get_db_factory),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    get_owned_case(db, case_id, current_user)
    audit(db_factory, "documents.list", user_id=current_user.id, resource=f"case:{case_id}", ip=client_ip(http))
    docs = db.query(Document).filter(
        Document.case_id == case_id,
        Document.user_id == current_user.id
    ).all()

    return [
        {
            "id": d.id,
            "doc_type": d.doc_type,
            "status": d.status,
            "created_at": d.created_at.isoformat()
        }
        for d in docs
    ]


# ─── Analytics Routes ─────────────────────────────────────────────────────────

@app.get("/api/analytics/summary")
async def get_analytics(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    total_queries = db.query(QueryLog).filter(
        QueryLog.user_id == current_user.id,
        IS_QUESTION,
    ).count()

    total_cases = db.query(Case).filter(
        Case.user_id == current_user.id
    ).count()

    return {
        "total_queries": total_queries,
        "total_cases": total_cases,
        "user_name": current_user.name,
        "user_role": current_user.role
    }
