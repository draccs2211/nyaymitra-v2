"""
Firm administration (admin only): invitations and colleague management.

Role changes and deactivation bump the user's token_version, which revokes
every token they hold immediately.
"""
from datetime import datetime, timedelta
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import case as sql_case, func
from sqlalchemy.orm import Session

from backend.config import DAILY_TOKEN_BUDGET
from backend.database.connection import get_db, get_db_factory
from backend.database.models import Firm, Invite, QueryLog, User
from backend.utils.audit import audit, client_ip
from backend.utils.auth import get_current_user
from backend.utils.invites import create_invite
from backend.utils.usage import IS_QUESTION as _IS_QUESTION   # query_logs also counts document/timeline tokens

router = APIRouter(prefix="/api/firms", tags=["firms"])

Role = Literal["associate", "senior", "admin"]


def require_firm_admin(current_user: User = Depends(get_current_user)) -> User:
    if not current_user.firm_id or current_user.role != "admin":
        raise HTTPException(status_code=403, detail="Firm admin only")
    return current_user


class InviteRequest(BaseModel):
    email: str = Field(max_length=254)
    role: Role = "associate"

    @field_validator("email")
    @classmethod
    def _email(cls, v: str) -> str:
        v = v.strip().lower()
        if "@" not in v or v.startswith("@") or v.endswith("@"):
            raise ValueError("invalid email address")
        return v


class UserUpdate(BaseModel):
    role: Optional[Role] = None
    is_active: Optional[bool] = None


@router.post("/invites")
def invite_colleague(
    body: InviteRequest,
    http: Request,
    admin: User = Depends(require_firm_admin),
    db: Session = Depends(get_db),
    db_factory=Depends(get_db_factory),
):
    """Create a one-time invite. The token is returned ONCE; share it with the invitee."""
    if db.query(User).filter(User.email == body.email).first():
        raise HTTPException(status_code=409, detail="A user with this email already exists")
    # Re-inviting replaces the firm's older open invites for this email (one usable code at a time)
    now = datetime.utcnow()
    db.query(Invite).filter(Invite.firm_id == admin.firm_id, Invite.email == body.email,
                            Invite.used_at.is_(None), Invite.expires_at >= now)         .delete(synchronize_session=False)
    invite, token = create_invite(db, firm_id=admin.firm_id, email=body.email, role=body.role,
                                  created_by=admin.id)
    db.commit()
    audit(db_factory, "firm.invite", user_id=admin.id, resource=f"invite:{invite.id}", ip=client_ip(http),
          details={"role": body.role})
    return {"invite_token": token, "email": invite.email, "role": invite.role,
            "expires_at": invite.expires_at.isoformat()}


@router.get("/invites")
def list_invites(admin: User = Depends(require_firm_admin), db: Session = Depends(get_db)):
    now = datetime.utcnow()
    rows = db.query(Invite).filter(Invite.firm_id == admin.firm_id) \
        .order_by(Invite.created_at.desc()).limit(100).all()
    return [
        {"id": i.id, "email": i.email, "role": i.role,
         "status": "used" if i.used_at else ("expired" if i.expires_at < now else "open"),
         "expires_at": i.expires_at.isoformat()}
        for i in rows
    ]


@router.delete("/invites/{invite_id}", status_code=204)
def cancel_invite(
    invite_id: str,
    http: Request,
    admin: User = Depends(require_firm_admin),
    db: Session = Depends(get_db),
    db_factory=Depends(get_db_factory),
):
    """Cancel an unused invite so its code no longer works."""
    invite = db.query(Invite).filter(Invite.id == invite_id, Invite.firm_id == admin.firm_id).first()
    if invite is None:
        raise HTTPException(status_code=404, detail="Invite not found")
    if invite.used_at is not None:
        raise HTTPException(status_code=409, detail="Invite already used")
    db.delete(invite)
    db.commit()
    audit(db_factory, "firm.invite_cancel", user_id=admin.id, resource=f"invite:{invite_id}", ip=client_ip(http))


def _iso(dt) -> Optional[str]:
    return dt.isoformat() if dt else None


@router.get("/users")
def list_colleagues(admin: User = Depends(require_firm_admin), db: Session = Depends(get_db)):
    """Colleagues with activity: last question and number of questions in the last 30 days."""
    users = db.query(User).filter(User.firm_id == admin.firm_id).order_by(User.created_at).all()
    since = datetime.utcnow() - timedelta(days=30)
    recent = dict(db.query(QueryLog.user_id, func.count()).join(User, QueryLog.user_id == User.id)
                  .filter(User.firm_id == admin.firm_id, QueryLog.created_at >= since, _IS_QUESTION)
                  .group_by(QueryLog.user_id).all())
    last = dict(db.query(QueryLog.user_id, func.max(QueryLog.created_at)).join(User, QueryLog.user_id == User.id)
                .filter(User.firm_id == admin.firm_id).group_by(QueryLog.user_id).all())
    return [{"id": u.id, "name": u.name, "email": u.email, "role": u.role, "is_active": u.is_active,
             "created_at": _iso(u.created_at), "last_active": _iso(last.get(u.id)),
             "queries_30d": int(recent.get(u.id, 0))}
            for u in users]


@router.get("/me")
def firm_summary(admin: User = Depends(require_firm_admin), db: Session = Depends(get_db)):
    """Firm name, members and today's AI usage against the daily budget (resets 00:00 UTC)."""
    firm = db.get(Firm, admin.firm_id)
    members = db.query(User).filter(User.firm_id == admin.firm_id)
    today = datetime.utcnow().replace(hour=0, minute=0, second=0, microsecond=0)
    usage = db.query(func.coalesce(func.sum(QueryLog.tokens_used), 0), func.count(sql_case((_IS_QUESTION, QueryLog.id))))         .join(User, QueryLog.user_id == User.id)         .filter(User.firm_id == admin.firm_id, QueryLog.created_at >= today).one()
    return {
        "id": firm.id, "name": firm.name, "plan": firm.plan,
        "members": members.count(),
        "active_members": members.filter(User.is_active.is_(True)).count(),
        "tokens_used_today": int(usage[0] or 0),
        "queries_today": int(usage[1] or 0),
        "daily_token_budget": DAILY_TOKEN_BUDGET,   # 0 = no limit
        "reranker": _reranker_summary(),
        "case_law_search": _case_law_summary(),
    }


def _reranker_summary() -> dict:
    """Search ranking state for the admin page: 'ok', 'paused' (answers use the basic order), 'off' or 'unknown'."""
    try:
        from backend.rag.hybrid_search import hybrid_rag
        s = hybrid_rag.rerank_status()
    except Exception:
        return {"state": "unknown"}
    return {k: s.get(k) for k in ("state", "paused_for_seconds", "last_error_status", "last_error_at")}


def _case_law_summary() -> dict:
    """Indian Kanoon case-law search for the admin page: 'ok', 'refused', 'error', 'off' or 'unknown'."""
    try:
        from backend.agents.research import case_law_status
        return case_law_status()
    except Exception:
        return {"state": "unknown"}


@router.post("/users/{user_id}")
def update_colleague(
    user_id: str,
    body: UserUpdate,
    http: Request,
    admin: User = Depends(require_firm_admin),
    db: Session = Depends(get_db),
    db_factory=Depends(get_db_factory),
):
    """Change a colleague's role or (de)activate them. Revokes all their tokens."""
    if user_id == admin.id:
        raise HTTPException(status_code=400, detail="Admins cannot change their own role or status")
    target = db.query(User).filter(User.id == user_id, User.firm_id == admin.firm_id).first()
    if target is None:
        raise HTTPException(status_code=404, detail="User not found")
    if body.role is None and body.is_active is None:
        raise HTTPException(status_code=422, detail="Nothing to update")
    if body.role is not None:
        target.role = body.role
    if body.is_active is not None:
        target.is_active = body.is_active
    target.token_version = (target.token_version or 0) + 1
    db.commit()
    audit(db_factory, "firm.user_update", user_id=admin.id, resource=f"user:{target.id}", ip=client_ip(http),
          details={"role": body.role, "is_active": body.is_active})
    return {"id": target.id, "role": target.role, "is_active": target.is_active}
