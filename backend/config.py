from dotenv import load_dotenv
import os

load_dotenv()

# LLM
SARVAM_API_KEY = os.getenv("SARVAM_API_KEY", "")
GROQ_API_KEY = os.getenv("GROQ_API_KEY", "")
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "")
COHERE_API_KEY = os.getenv("COHERE_API_KEY", "")

# LLM call limits
LLM_MODEL = "gpt-4o-mini"
LLM_TIMEOUT_SECONDS = float(os.getenv("LLM_TIMEOUT_SECONDS", "30"))
LLM_MAX_RETRIES = int(os.getenv("LLM_MAX_RETRIES", "2"))
# Daily token budget per firm (per user if no firm); 0 = unlimited
DAILY_TOKEN_BUDGET = int(os.getenv("DAILY_TOKEN_BUDGET", "2000000"))

# External APIs
INDIAN_KANOON_API_KEY = os.getenv("INDIAN_KANOON_API_KEY", "")
INDIAN_KANOON_BASE_URL = "https://api.indiankanoon.org"

# Environment: "production" (default, strictest), "development" or "test".
APP_ENV = os.getenv("APP_ENV", "production").strip().lower()
IS_PRODUCTION = APP_ENV == "production"


def _truthy(value) -> bool:
    return str(value or "").strip().lower() in ("1", "true", "yes", "on")


def configure_tracing(env=os.environ) -> dict:
    """
    LangSmith reads its settings from the environment. Tracing is only on if
    LANGSMITH_TRACING / LANGCHAIN_TRACING_V2 is explicitly true. In production,
    trace inputs/outputs (client facts, drafts) are hidden unless
    LANGSMITH_ALLOW_RAW_TRACES=true; timings, errors and run structure remain.
    """
    enabled = _truthy(env.get("LANGSMITH_TRACING")) or _truthy(env.get("LANGCHAIN_TRACING_V2"))
    production = env.get("APP_ENV", "production").strip().lower() == "production"
    hide = enabled and production and not _truthy(env.get("LANGSMITH_ALLOW_RAW_TRACES"))
    if hide:
        env["LANGSMITH_HIDE_INPUTS"] = "true"
        env["LANGSMITH_HIDE_OUTPUTS"] = "true"
    return {"enabled": enabled, "hide_payloads": hide}


TRACING = configure_tracing()

# Data retention / minimisation (DPDP Act 2023)
STORE_QUERY_TEXT = _truthy(os.getenv("STORE_QUERY_TEXT", "false"))   # raw client text in query_logs
RETENTION_QUERY_LOG_DAYS = int(os.getenv("RETENTION_QUERY_LOG_DAYS", "90"))
RETENTION_AUDIT_DAYS = int(os.getenv("RETENTION_AUDIT_DAYS", "365"))
# Case files (uploaded documents/photos) are deleted this many days after their case is closed
RETENTION_CASE_FILES_DAYS = int(os.getenv("RETENTION_CASE_FILES_DAYS", "90"))

# Case files uploaded by lawyers: encrypted at rest on the server's disk.
# FILE_ENCRYPTION_KEY = Fernet key(s), comma-separated, newest first (older keys still decrypt).
# Required in production; development derives a fixed key from SECRET_KEY.
UPLOAD_DIR = os.getenv("UPLOAD_DIR", "data/uploads")
FILE_ENCRYPTION_KEY = os.getenv("FILE_ENCRYPTION_KEY", "")
MAX_UPLOAD_MB = int(os.getenv("MAX_UPLOAD_MB", "20"))
MAX_UPLOAD_PAGES = int(os.getenv("MAX_UPLOAD_PAGES", "50"))
MAX_FILES_PER_CASE = int(os.getenv("MAX_FILES_PER_CASE", "100"))
RATE_LIMIT_UPLOAD_PER_MIN = int(os.getenv("RATE_LIMIT_UPLOAD_PER_MIN", "20"))
OCR_WORKERS = int(os.getenv("OCR_WORKERS", "2"))          # files processed at the same time

# Speak instead of typing (/api/transcribe): OpenAI's transcription model; a recording is ~0.25 MB a minute (webm/opus)
TRANSCRIBE_MODEL = os.getenv("TRANSCRIBE_MODEL", "gpt-4o-mini-transcribe")
MAX_AUDIO_MB = int(os.getenv("MAX_AUDIO_MB", "5"))
# Text extraction runs on the server only (poppler + Tesseract command-line tools).
# POPPLER_BIN: folder with pdfinfo/pdftotext/pdftoppm (empty = the folder of pdftoppm on PATH).
# TESSDATA_DIR: Tesseract language models (empty = data/tessdata if present, else Tesseract's own).
POPPLER_BIN = os.getenv("POPPLER_BIN", "")
TESSERACT_CMD = os.getenv("TESSERACT_CMD", "tesseract")
TESSDATA_DIR = os.getenv("TESSDATA_DIR", "")
OCR_LANGS = os.getenv("OCR_LANGS", "eng+hin")

# Database
REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379")
# Rate limits: "redis" = shared by all workers (falls back to per-process memory while
# Redis is down); "memory" = per-process only
RATE_LIMIT_BACKEND = os.getenv("RATE_LIMIT_BACKEND", "redis").strip().lower()
# Paused runs awaiting review: "postgres" = durable (survive restarts, shared by workers;
# tables created at startup), "memory" = lost on restart. Postgres by default in production.
CHECKPOINTER = os.getenv("CHECKPOINTER", "postgres" if IS_PRODUCTION else "memory").strip().lower()
DATABASE_URL = os.getenv("DATABASE_URL", "postgresql://postgres:password@localhost/nyaymitra")
# Threads for blocking work (pipeline runs, progress polls, file and database calls via asyncio.to_thread)
API_THREADS = int(os.getenv("API_THREADS", "32"))
# Database connections (Postgres only): kept open + extra under load; checked before use (pre-ping)
DB_POOL_SIZE = int(os.getenv("DB_POOL_SIZE", "10"))
DB_MAX_OVERFLOW = int(os.getenv("DB_MAX_OVERFLOW", "20"))

# Auth
# No fallback: a missing/weak key must stop the app (see require_secret_key()).
SECRET_KEY = os.getenv("SECRET_KEY", "")
_PLACEHOLDER_SECRETS = {"your-secret-key-change-in-production", "changeme", "secret"}
MIN_SECRET_KEY_LENGTH = 32


def require_secret_key(key: str = None) -> str:
    """Return the JWT signing key or raise if it is missing, short or a placeholder."""
    key = SECRET_KEY if key is None else key
    if not key or key in _PLACEHOLDER_SECRETS or len(key) < MIN_SECRET_KEY_LENGTH:
        raise RuntimeError(
            "SECRET_KEY must be set in .env to a random value of at least "
            f"{MIN_SECRET_KEY_LENGTH} characters. Generate one with: "
            'python -c "import secrets; print(secrets.token_urlsafe(48))"'
        )
    return key


# CORS: comma-separated allowed origins (no wildcard)
CORS_ORIGINS = [
    o.strip() for o in os.getenv(
        "CORS_ORIGINS", "http://localhost:5173,http://localhost:3000"
    ).split(",") if o.strip()
]

# Rate limits (requests per minute)
RATE_LIMIT_AUTH_PER_MIN = int(os.getenv("RATE_LIMIT_AUTH_PER_MIN", "10"))
RATE_LIMIT_QUERY_PER_MIN = int(os.getenv("RATE_LIMIT_QUERY_PER_MIN", "20"))
RATE_LIMIT_APPROVAL_PER_MIN = int(os.getenv("RATE_LIMIT_APPROVAL_PER_MIN", "60"))
RATE_LIMIT_TRANSCRIBE_PER_MIN = int(os.getenv("RATE_LIMIT_TRANSCRIBE_PER_MIN", "20"))
ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = int(os.getenv("ACCESS_TOKEN_EXPIRE_MINUTES", str(8 * 60)))   # 8 h
INVITE_TTL_DAYS = int(os.getenv("INVITE_TTL_DAYS", "7"))
# B2B: production registration is invite-only unless explicitly opened
ALLOW_OPEN_SIGNUP = _truthy(os.getenv("ALLOW_OPEN_SIGNUP", "false" if IS_PRODUCTION else "true"))

# RAG
EMBEDDING_MODEL = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
CHROMA_PERSIST_DIR = "./data/chroma_db"
TOP_K_RESULTS = 10
RERANK_TOP_K = 5
# Sections on each side of every retrieved statute section added to the rerank pool (0 = off):
# an Act keeps related provisions together, so the governing section is often next to a hit
NEIGHBOUR_SECTIONS = int(os.getenv("NEIGHBOUR_SECTIONS", "1"))
# ... and every section between two of the first NEIGHBOUR_SPAN_TOP hits of one Act that are at
# most NEIGHBOUR_SPAN sections apart (likely one chapter); 0 = off
NEIGHBOUR_SPAN = int(os.getenv("NEIGHBOUR_SPAN", "8"))
NEIGHBOUR_SPAN_TOP = int(os.getenv("NEIGHBOUR_SPAN_TOP", "10"))
# rerank-multilingual-v2.0 was sunset by Cohere (Dec 2025). Rerank 5 is current; "fast" tier
# for per-query latency/cost. Override if needed: rerank-v5.0-pro, rerank-v4.0-fast, rerank-v3.5.
# Pro since 2026-12-07 (owner's choice; costlier tier, same ~1 s latency on a 140-doc pool): golden set
# top 3 for 24/25 items vs 23/25 with fast (pro ranks IRC s.70 and BNS s.318 first; fast did not).
COHERE_RERANK_MODEL = os.getenv("COHERE_RERANK_MODEL", "rerank-v5.0-pro")
RERANK_DISABLE_SECONDS = float(os.getenv("RERANK_DISABLE_SECONDS", "600"))

# Confidence
CONFIDENCE_THRESHOLD = 0.70

# Cache TTL (seconds)
QUERY_CACHE_TTL = 86400       # 24 hours
EMBEDDING_CACHE_TTL = 604800  # 7 days
LLM_CACHE_TTL = 43200         # 12 hours
KANOON_CACHE_TTL = 86400      # 24 hours

# Legal domains
LEGAL_DOMAINS = [
    "criminal", "civil", "family", "property",
    "consumer", "rti", "labor", "constitutional", "general"
]

# MCP clients (timeout per attempt, retries after the first attempt)
MCP_TIMEOUT_SECONDS = float(os.getenv("MCP_TIMEOUT_SECONDS", "8"))
MCP_RETRIES = int(os.getenv("MCP_RETRIES", "1"))
