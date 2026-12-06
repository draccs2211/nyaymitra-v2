"""
Pre-launch check of a server's configuration, run where the API runs:

    python -m backend.maintenance preflight          (docker compose exec api ...)

Each check is "error" (do not go live), "warn" (works, but look at it) or "ok". Exit code 1 if any
error. Reads settings from backend.config at call time; never prints secret values.
"""
import os
import tempfile
from typing import Callable, Dict, List, Optional

from sqlalchemy import text

from backend import config

Check = Dict[str, str]          # {"name", "level": ok|warn|error, "detail"}


def _check(name: str, level: str, detail: str = "") -> Check:
    return {"name": name, "level": level, "detail": detail}


def settings_checks() -> List[Check]:
    """Settings only (no network)."""
    out = []
    prod = config.IS_PRODUCTION
    out.append(_check("APP_ENV", "ok" if prod else "warn",
                      config.APP_ENV + ("" if prod else ": production settings are not in force")))
    out.append(_check("OPENAI_API_KEY", "ok" if config.OPENAI_API_KEY else "error",
                      "" if config.OPENAI_API_KEY else "missing: no answers without it"))
    from backend.utils import file_store
    try:
        file_store.require_key()
        keys = [k for k in (config.FILE_ENCRYPTION_KEY or "").split(",") if k.strip()]
        out.append(_check("FILE_ENCRYPTION_KEY", "ok" if keys else "warn",
                          f"{len(keys)} key(s); keep a copy off the server" if keys
                          else "not set: derived from SECRET_KEY (development only)"))
    except Exception as e:
        out.append(_check("FILE_ENCRYPTION_KEY", "error", str(e)))
    out.append(_check("ALLOW_OPEN_SIGNUP", "error" if prod and config.ALLOW_OPEN_SIGNUP else "ok",
                      "open signup in production: anyone can create a firm" if prod and config.ALLOW_OPEN_SIGNUP
                      else ("invite-only" if not config.ALLOW_OPEN_SIGNUP else "open (not production)")))
    out.append(_check("STORE_QUERY_TEXT", "warn" if config.STORE_QUERY_TEXT else "ok",
                      "client question text is stored in query_logs" if config.STORE_QUERY_TEXT
                      else "question text not stored"))
    tracing = config.TRACING
    raw_traces = tracing.get("enabled") and not tracing.get("hide_payloads")
    out.append(_check("LangSmith tracing", "warn" if raw_traces else "ok",
                      "client text is sent to LangSmith" if raw_traces
                      else ("on, inputs/outputs hidden" if tracing.get("enabled") else "off")))
    insecure = [o for o in config.CORS_ORIGINS if not o.startswith("https://")]
    out.append(_check("CORS_ORIGINS", "warn" if prod and insecure else "ok",
                      ("not https: " + ", ".join(insecure)) if prod and insecure else ", ".join(config.CORS_ORIGINS)))
    out.append(_check("DAILY_TOKEN_BUDGET", "warn" if config.DAILY_TOKEN_BUDGET <= 0 else "ok",
                      "unlimited LLM spend per firm" if config.DAILY_TOKEN_BUDGET <= 0
                      else f"{config.DAILY_TOKEN_BUDGET} tokens per firm per day"))
    out.append(_check("CHECKPOINTER", "warn" if prod and config.CHECKPOINTER != "postgres" else "ok",
                      config.CHECKPOINTER + (": drafts awaiting review are lost on restart"
                                             if config.CHECKPOINTER != "postgres" else "")))
    for name, value, why in (("COHERE_API_KEY", config.COHERE_API_KEY, "results use RRF order (no rerank)"),
                             ("INDIAN_KANOON_API_KEY", config.INDIAN_KANOON_API_KEY, "no case-law discovery")):
        out.append(_check(name, "ok" if value else "warn", "" if value else f"not set: {why}"))
    return out


def database_checks(db_factory: Callable) -> List[Check]:
    db = db_factory()
    try:
        db.execute(text("SELECT 1"))
    except Exception as e:
        db.close()
        return [_check("database", "error", f"cannot connect ({type(e).__name__})")]
    out = [_check("database", "ok")]
    try:
        from backend.database.schema import schema_status
        s = schema_status(db.connection())
        behind = "error" if config.IS_PRODUCTION else "warn"     # dev/test tables come from create_all
        out.append(_check("migrations", "ok" if s["ok"] else behind,
                          f"at {s['current']}" if s["ok"] else f"database at {s['current']}, code at {s['head']}: "
                                                               "run alembic upgrade head"))
    except Exception as e:
        out.append(_check("migrations", "error", type(e).__name__))
    finally:
        db.close()
    return out


def service_checks() -> List[Check]:
    """Corpus, run-state store, Redis, OCR tools, upload folder."""
    out = []
    try:
        from backend.rag.hybrid_search import hybrid_rag
        n = hybrid_rag.collection.count()
        out.append(_check("legal corpus", "ok" if n else "error",
                          f"{n} chunks" if n else "empty: run python -m backend.data_loader"))
    except Exception as e:
        out.append(_check("legal corpus", "error", type(e).__name__))
    if config.CHECKPOINTER == "postgres":
        try:
            from backend.pipeline import get_checkpointer
            saver = get_checkpointer("postgres")
            saver.setup()                       # idempotent; the API does the same at start
            out.append(_check("run-state store", "ok", "postgres"))
        except Exception as e:
            out.append(_check("run-state store", "error", f"postgres: {type(e).__name__}"))
    try:
        from backend.utils.cache import redis_client
        redis_client.ping()
        out.append(_check("redis", "ok"))
    except Exception as e:
        out.append(_check("redis", "warn", f"unreachable ({type(e).__name__}): cache off, per-process rate limits"))
    from backend.case_files.extract import tools_status
    tools = tools_status()
    missing = [n for n in ("pdfinfo", "pdftotext", "pdftoppm") if not tools.get(n)]
    out.append(_check("poppler", "error" if missing else "ok",
                      ("missing: " + ", ".join(missing)) if missing else "pdfinfo, pdftotext, pdftoppm"))
    langs = tools.get("ocr_langs", "")
    want = config.OCR_LANGS
    out.append(_check("tesseract", "ok" if langs == want else ("warn" if langs else "error"),
                      f"languages {langs or 'none'} (wanted {want})"))
    out.append(_upload_dir_check(config.UPLOAD_DIR))
    return out


def _upload_dir_check(path: str) -> Check:
    try:
        os.makedirs(path, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=path):
            pass
        return _check("upload folder", "ok", path)
    except Exception as e:
        return _check("upload folder", "error", f"{path} not writable ({type(e).__name__})")


def run(db_factory: Optional[Callable] = None) -> List[Check]:
    checks = settings_checks()
    if db_factory is not None:
        checks += database_checks(db_factory)
    return checks + service_checks()


def report(checks: List[Check]) -> int:
    """Print the checks; return the exit code (1 if any error)."""
    marks = {"ok": "OK   ", "warn": "WARN ", "error": "ERROR"}
    for c in checks:
        print(f"{marks[c['level']]} {c['name']}" + (f": {c['detail']}" if c["detail"] else ""))
    errors = sum(c["level"] == "error" for c in checks)
    warns = sum(c["level"] == "warn" for c in checks)
    verdict = "fix the errors before going live" if errors else "no blockers"
    print(f"\n{errors} error(s), {warns} warning(s): {verdict}")
    return 1 if errors else 0
