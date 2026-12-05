"""Daily LLM token budget per firm (per user without a firm), counted from query_logs."""
from datetime import datetime

from sqlalchemy import func
from sqlalchemy.orm import Session

from backend.database.models import QueryLog, User

# query_logs rows that are not questions (no text, no case: they stay out of case history)
DOCUMENT_FACTS = "document_facts"


def tokens_used_today(db: Session, user: User) -> int:
    """LLM tokens used since 00:00 UTC by the user's firm (or the user if solo)."""
    since = datetime.utcnow().replace(hour=0, minute=0, second=0, microsecond=0)
    q = db.query(func.coalesce(func.sum(QueryLog.tokens_used), 0)).filter(QueryLog.created_at >= since)
    if user.firm_id:
        q = q.join(User, QueryLog.user_id == User.id).filter(User.firm_id == user.firm_id)
    else:
        q = q.filter(QueryLog.user_id == user.id)
    return int(q.scalar() or 0)


def record_tokens(db: Session, user: User, kind: str, tokens: int, chars: int = 0) -> None:
    """Count an LLM call that is not a question (e.g. facts from a document) against the budget."""
    db.add(QueryLog(user_id=user.id, case_id=None, query=None, query_chars=chars,
                    legal_domain=kind, tokens_used=int(tokens or 0)))
    db.commit()
