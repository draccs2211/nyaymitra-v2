"""Case ownership: cases (and everything attached to them) are visible to their creator only."""
from fastapi import HTTPException
from sqlalchemy.orm import Session

from backend.database.models import Case, User


def get_owned_case(db: Session, case_id: str, user: User) -> Case:
    """The user's own case, or 404 (never 403: don't reveal other users' cases)."""
    case = db.query(Case).filter(Case.id == case_id, Case.user_id == user.id).first()
    if case is None:
        raise HTTPException(status_code=404, detail="Case not found")
    return case
