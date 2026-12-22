"""
Contradictions between a case's sources (creator only, like the case).

    GET  /api/cases/{case_id}/contradictions         points the lawyer kept
    PUT  /api/cases/{case_id}/contradictions         save (kept proposals, status, notes, deletions)
    POST /api/cases/{case_id}/contradictions/check   proposals from the facts sheet + case files (LLM)

Checking saves nothing: it returns new points (both quotes verified in their sources) and the
lawyer saves the ones they keep with PUT. Tokens count against the firm's daily budget.
"""
import logging
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from backend import config
from backend.agents.schemas import MAX_CONTRADICTIONS, CaseContradictions, Contradiction
from backend.case_files import service
from backend.database.connection import get_db, get_db_factory
from backend.database.models import User
from backend.utils.audit import audit, client_ip
from backend.utils.auth import get_current_user
from backend.utils.cases import get_owned_case
from backend.utils.rate_limit import limit_by_user
from backend.utils.usage import CASE_CONTRADICTIONS, record_tokens, tokens_used_today

logger = logging.getLogger("nyaymitra.api.contradictions")

router = APIRouter(prefix="/api/cases/{case_id}/contradictions", tags=["case contradictions"])


class SaveRequest(BaseModel):
    items: List[dict] = Field(default_factory=list, max_length=200)


class CheckRequest(BaseModel):
    file_ids: Optional[List[str]] = Field(default=None, max_length=200)    # None = every ready file


def _payload(data: dict) -> dict:
    return CaseContradictions.model_validate(data or {}).model_dump()


@router.get("")
def get_contradictions(case_id: str, http: Request, current_user: User = Depends(get_current_user),
                       db: Session = Depends(get_db), db_factory=Depends(get_db_factory)):
    case = get_owned_case(db, case_id, current_user)
    audit(db_factory, "case.contradictions_view", user_id=current_user.id, resource=f"case:{case_id}",
          ip=client_ip(http))
    return _payload(case.contradictions)


@router.put("")
def put_contradictions(case_id: str, body: SaveRequest, http: Request,
                       current_user: User = Depends(get_current_user),
                       db: Session = Depends(get_db), db_factory=Depends(get_db_factory)):
    case = get_owned_case(db, case_id, current_user)
    if len(body.items) > MAX_CONTRADICTIONS:
        raise HTTPException(status_code=409, detail=f"At most {MAX_CONTRADICTIONS} points per case")
    for raw in body.items:                    # reject, don't silently drop, a bad item
        try:
            Contradiction.model_validate(raw)
        except Exception:
            raise HTTPException(status_code=422, detail="Every point needs a description and two quotes")
    saved = CaseContradictions.model_validate({"items": body.items})
    case.contradictions = saved.model_dump()
    db.commit()
    audit(db_factory, "case.contradictions_edit", user_id=current_user.id, resource=f"case:{case_id}",
          ip=client_ip(http), details={"items": len(saved.items)})
    return case.contradictions


@router.post("/check")
def check(case_id: str, body: CheckRequest, http: Request,
          current_user: User = Depends(limit_by_user("query", config.RATE_LIMIT_QUERY_PER_MIN)),
          db: Session = Depends(get_db), db_factory=Depends(get_db_factory)):
    from backend.agents.contradictions import MAX_CONTRADICTION_CHARS, check_contradictions
    case = get_owned_case(db, case_id, current_user)
    pages, used, skipped, chars = service.case_pages(db, case.id, current_user.id, body.file_ids,
                                                     MAX_CONTRADICTION_CHARS)
    if len(pages) + len((case.facts or {}).get("items") or []) < 2:
        raise HTTPException(status_code=422, detail="Nothing to compare: add facts or case files first")
    if config.DAILY_TOKEN_BUDGET and tokens_used_today(db, current_user) >= config.DAILY_TOKEN_BUDGET:
        raise HTTPException(status_code=429, detail="Daily AI usage limit reached for your firm. "
                                                    "It resets at 00:00 UTC.")
    from backend.agents import doc_guard
    try:
        # sentences addressed to an AI are taken out first (K2, lawyer test 2026-12-15); quotes and dates
        # are then checked against the cleaned pages, so nothing can come from such a sentence
        pages, warnings, guard_usage = doc_guard.screen_pages(pages) if pages else (pages, [], None)
        proposals, dropped, usage = check_contradictions(case.contradictions, case.facts, pages)
        if guard_usage is not None:
            usage = usage + guard_usage
    except Exception as e:
        logger.warning("Contradiction check for case %s unavailable: %s", case_id, type(e).__name__)
        raise HTTPException(status_code=502, detail="The check could not be run. Try again.")
    record_tokens(db, current_user, CASE_CONTRADICTIONS, usage.total, chars)
    audit(db_factory, "case.contradictions_check", user_id=current_user.id, resource=f"case:{case_id}",
          ip=client_ip(http), details={"files": len(used), "skipped": len(skipped), "found": len(proposals),
                                       "dropped": dropped, "tokens": usage.total, "ai_text_removed": len(warnings)})
    return {"proposals": proposals, "dropped": dropped, "files_used": used, "files_skipped": skipped,
            "tokens_used": usage.total, "warnings": warnings}
