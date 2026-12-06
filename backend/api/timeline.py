"""
Case timeline API (creator only, like the case).

    GET  /api/cases/{case_id}/timeline         saved timeline
    PUT  /api/cases/{case_id}/timeline         save (lawyer edits or an accepted proposal)
    POST /api/cases/{case_id}/timeline/build   proposal from the facts sheet + case files (LLM)

Building saves nothing: it returns the saved events unchanged plus new ones, and the lawyer
saves what they accept with PUT. Tokens count against the firm's daily budget.
"""
import logging
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from backend import config
from backend.agents.schemas import CaseTimeline, TimelineEvent
from backend.case_files import service
from backend.case_files.search import page_ref
from backend.database.connection import get_db, get_db_factory
from backend.database.models import CaseFile, User
from backend.utils import file_store
from backend.utils.audit import audit, client_ip
from backend.utils.auth import get_current_user
from backend.utils.cases import get_owned_case
from backend.utils.rate_limit import limit_by_user
from backend.utils.usage import CASE_TIMELINE, record_tokens, tokens_used_today

logger = logging.getLogger("nyaymitra.api.timeline")

router = APIRouter(prefix="/api/cases/{case_id}/timeline", tags=["case timeline"])


class TimelineRequest(BaseModel):
    events: List[dict] = Field(default_factory=list, max_length=200)


class BuildRequest(BaseModel):
    file_ids: Optional[List[str]] = Field(default=None, max_length=200)    # None = every ready file


def _payload(timeline: dict) -> dict:
    return CaseTimeline.model_validate(timeline or {}).model_dump()


@router.get("")
def get_timeline(case_id: str, http: Request, current_user: User = Depends(get_current_user),
                 db: Session = Depends(get_db), db_factory=Depends(get_db_factory)):
    case = get_owned_case(db, case_id, current_user)
    audit(db_factory, "case.timeline_view", user_id=current_user.id, resource=f"case:{case_id}", ip=client_ip(http))
    return _payload(case.timeline)


@router.put("")
def put_timeline(case_id: str, body: TimelineRequest, http: Request,
                 current_user: User = Depends(get_current_user),
                 db: Session = Depends(get_db), db_factory=Depends(get_db_factory)):
    case = get_owned_case(db, case_id, current_user)
    for raw in body.events:                   # reject, don't silently drop, a bad event the lawyer typed
        try:
            TimelineEvent.model_validate(raw)
        except Exception:
            raise HTTPException(status_code=422, detail="Every event needs a valid date and a description")
    saved = CaseTimeline.model_validate({"events": body.events})
    case.timeline = saved.model_dump()
    db.commit()
    audit(db_factory, "case.timeline_edit", user_id=current_user.id, resource=f"case:{case_id}",
          ip=client_ip(http), details={"events": len(saved.events)})
    return case.timeline


@router.post("/build")
def build(case_id: str, body: BuildRequest, http: Request,
          current_user: User = Depends(limit_by_user("query", config.RATE_LIMIT_QUERY_PER_MIN)),
          db: Session = Depends(get_db), db_factory=Depends(get_db_factory)):
    from backend.agents.timeline import MAX_TIMELINE_CHARS, build_timeline
    case = get_owned_case(db, case_id, current_user)
    q = db.query(CaseFile).filter(CaseFile.case_id == case.id, CaseFile.user_id == current_user.id,
                                  CaseFile.status == "ready")
    if body.file_ids is not None:
        q = q.filter(CaseFile.id.in_(body.file_ids))
    pages, used, skipped, chars = [], [], [], 0
    for f in q.order_by(CaseFile.created_at).all():
        name = service.file_name(f)
        texts = [(page_ref(name, f.media_type, p.page_no), file_store.decrypt_text(p.text_enc)) for p in f.pages]
        texts = [(m, t) for m, t in texts if t.strip()]
        size = sum(len(m) + len(t) + 4 for m, t in texts)
        if not texts:
            continue
        if chars + size > MAX_TIMELINE_CHARS:
            skipped.append(f.id)               # whole files only: a file is read completely or not at all
            continue
        pages += texts
        used.append(f.id)
        chars += size
    if not pages and not (case.facts or {}).get("items"):
        raise HTTPException(status_code=422, detail="Nothing to build a timeline from: add facts or case files first")
    if config.DAILY_TOKEN_BUDGET and tokens_used_today(db, current_user) >= config.DAILY_TOKEN_BUDGET:
        raise HTTPException(status_code=429, detail="Daily AI usage limit reached for your firm. "
                                                    "It resets at 00:00 UTC.")
    try:
        timeline, added, dropped, usage = build_timeline(case.timeline, case.facts, pages)
    except Exception as e:
        logger.warning("Timeline for case %s unavailable: %s", case_id, type(e).__name__)
        raise HTTPException(status_code=502, detail="The timeline could not be built. Try again.")
    record_tokens(db, current_user, CASE_TIMELINE, usage.total, chars)
    audit(db_factory, "case.timeline_build", user_id=current_user.id, resource=f"case:{case_id}",
          ip=client_ip(http), details={"files": len(used), "skipped": len(skipped), "added": added,
                                       "dropped": dropped, "tokens": usage.total})
    return {"timeline": timeline, "added": added, "dropped": dropped, "files_used": used,
            "files_skipped": skipped, "tokens_used": usage.total}
