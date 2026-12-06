"""
Limitation deadlines (creator only, like the case).

    GET    /api/limitation/articles                         the Schedule's Articles + sections to check
    GET    /api/cases/{case_id}/limitation                  saved deadlines
    POST   /api/cases/{case_id}/limitation/suggest          AI: up to 3 Articles that may govern a proceeding
    POST   /api/cases/{case_id}/limitation/deadlines        add: Article + period + start date -> last date
    DELETE /api/cases/{case_id}/limitation/deadlines/{id}

The lawyer chooses the Article and confirms the start date; the server only counts (backend/limitation.py,
start day excluded per s.12(1)). Sections 4-24 are listed for checking, never applied.
"""
import logging
import uuid
from datetime import date, datetime

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from backend import config, limitation
from backend.agents.schemas import MAX_DEADLINES, CaseLimitation
from backend.database.connection import get_db, get_db_factory
from backend.database.models import User
from backend.utils.audit import audit, client_ip
from backend.utils.auth import get_current_user
from backend.utils.cases import get_owned_case
from backend.utils.rate_limit import limit_by_user
from backend.utils.usage import LIMITATION_SUGGEST, record_tokens, tokens_used_today

logger = logging.getLogger("nyaymitra.api.limitation")

articles_router = APIRouter(prefix="/api/limitation", tags=["limitation"])
router = APIRouter(prefix="/api/cases/{case_id}/limitation", tags=["limitation"])


class SuggestRequest(BaseModel):
    proceeding: str = Field(min_length=1, max_length=300)


class DeadlineRequest(BaseModel):
    proceeding: str = Field(min_length=1, max_length=300)
    article: str = Field(min_length=1, max_length=10)
    period_index: int = Field(default=0, ge=0, le=10)
    start_date: date
    start_note: str = Field(default="", max_length=300)


def payload(case) -> dict:
    return CaseLimitation.model_validate(case.limitation or {}).model_dump()


@articles_router.get("/articles")
def get_articles(current_user: User = Depends(get_current_user)):
    """Public law text (no client data): every Article of the Schedule, as in the corpus."""
    return {
        "articles": [limitation.article_payload(a) for a in limitation.articles().values()],
        "check_sections": limitation.check_sections(),
        "s12_title": limitation.section_title("12"),
        "s29_title": limitation.section_title("29"),
    }


@router.get("")
def get_deadlines(case_id: str, http: Request, current_user: User = Depends(get_current_user),
                  db: Session = Depends(get_db), db_factory=Depends(get_db_factory)):
    case = get_owned_case(db, case_id, current_user)
    audit(db_factory, "case.limitation_view", user_id=current_user.id, resource=f"case:{case_id}",
          ip=client_ip(http))
    return payload(case)


@router.post("/suggest")
def suggest(case_id: str, body: SuggestRequest, http: Request,
            current_user: User = Depends(limit_by_user("query", config.RATE_LIMIT_QUERY_PER_MIN)),
            db: Session = Depends(get_db), db_factory=Depends(get_db_factory)):
    """Articles that may govern the proceeding (the facts sheet and timeline go to the LLM). Not saved."""
    from backend.agents.limitation import suggest_articles
    case = get_owned_case(db, case_id, current_user)
    if config.DAILY_TOKEN_BUDGET and tokens_used_today(db, current_user) >= config.DAILY_TOKEN_BUDGET:
        raise HTTPException(status_code=429, detail="Daily AI usage limit reached for your firm. "
                                                    "It resets at 00:00 UTC.")
    try:
        suggestions, special_law, usage = suggest_articles(body.proceeding, case.facts, case.timeline)
    except Exception as e:
        logger.warning("Limitation suggestions for case %s unavailable: %s", case_id, type(e).__name__)
        raise HTTPException(status_code=502, detail="Articles could not be suggested. Try again, "
                                                    "or choose the Article yourself.")
    record_tokens(db, current_user, LIMITATION_SUGGEST, usage.total, len(body.proceeding))
    audit(db_factory, "case.limitation_suggest", user_id=current_user.id, resource=f"case:{case_id}",
          ip=client_ip(http), details={"articles": [s["article"]["number"] for s in suggestions],
                                       "tokens": usage.total})
    return {"suggestions": suggestions, "special_law": special_law, "tokens_used": usage.total}


@router.post("/deadlines")
def add_deadline(case_id: str, body: DeadlineRequest, http: Request,
                 current_user: User = Depends(get_current_user),
                 db: Session = Depends(get_db), db_factory=Depends(get_db_factory)):
    case = get_owned_case(db, case_id, current_user)
    article = limitation.get_article(body.article)
    if article is None:
        raise HTTPException(status_code=422, detail="No such Article in the Schedule")
    if body.period_index >= len(article.periods):
        raise HTTPException(status_code=422, detail="This Article does not have that period")
    period = article.periods[body.period_index]
    last = limitation.last_date(body.start_date, period)
    if last is None:
        raise HTTPException(status_code=422, detail="This period cannot be counted automatically")
    current = CaseLimitation.model_validate(case.limitation or {})
    if len(current.deadlines) >= MAX_DEADLINES:
        raise HTTPException(status_code=409, detail=f"At most {MAX_DEADLINES} deadlines per case")
    deadline = {
        "id": uuid.uuid4().hex[:12], "proceeding": " ".join(body.proceeding.split()),
        "article": article.number, "article_title": article.title[:300], "period_index": body.period_index,
        "period_text": period.text, "start_date": body.start_date.isoformat(),
        "start_note": " ".join(body.start_note.split()), "last_date": last.isoformat(),
        "created_at": datetime.utcnow().isoformat(timespec="seconds"),
    }
    case.limitation = CaseLimitation.model_validate(
        {"deadlines": [d.model_dump() for d in current.deadlines] + [deadline]}).model_dump()
    db.commit()
    audit(db_factory, "case.limitation_add", user_id=current_user.id, resource=f"case:{case_id}",
          ip=client_ip(http), details={"article": article.number})
    return case.limitation


@router.delete("/deadlines/{deadline_id}")
def delete_deadline(case_id: str, deadline_id: str, http: Request,
                    current_user: User = Depends(get_current_user),
                    db: Session = Depends(get_db), db_factory=Depends(get_db_factory)):
    case = get_owned_case(db, case_id, current_user)
    current = CaseLimitation.model_validate(case.limitation or {})
    kept = [d.model_dump() for d in current.deadlines if d.id != deadline_id]
    if len(kept) == len(current.deadlines):
        raise HTTPException(status_code=404, detail="Deadline not found")
    case.limitation = {"deadlines": kept}
    db.commit()
    audit(db_factory, "case.limitation_delete", user_id=current_user.id, resource=f"case:{case_id}",
          ip=client_ip(http))
    return case.limitation


def next_deadline(case, today: date = None) -> dict:
    """Earliest last date from today on, for the cases list badge (None if none)."""
    today = today or datetime.utcnow().date()
    upcoming = [d for d in CaseLimitation.model_validate(case.limitation or {}).deadlines
                if d.last_date >= today.isoformat()]
    return {"last_date": upcoming[0].last_date, "article": upcoming[0].article} if upcoming else None
