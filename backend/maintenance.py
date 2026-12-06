"""
Data retention maintenance.

    python -m backend.maintenance purge                 # use configured retention
    python -m backend.maintenance purge --dry-run
    python -m backend.maintenance purge --query-log-days 30 --audit-days 365
    python -m backend.maintenance preflight             # configuration check before going live

Deletes query logs and audit entries older than the retention period, and the run state
(client question, facts, answer) of reviews older than the query-log retention: reviews
still pending then are marked expired. Approval rows (no client text) are kept.
Uploaded case files (file, page text, search index) are deleted RETENTION_CASE_FILES_DAYS
after their case was closed; reopening a case stops that clock.
Run daily (cron / scheduled task). Documents (lawyer work product) are kept.
Redis data expires on its own TTLs (sessions 1 h, query cache 24 h).
"""
import argparse
from datetime import datetime, timedelta
from typing import Callable, Dict, Optional

from sqlalchemy import func

from backend.config import (CHECKPOINTER, RETENTION_AUDIT_DAYS, RETENTION_CASE_FILES_DAYS,
                            RETENTION_QUERY_LOG_DAYS)
from backend.database.models import (Approval, AuditLog, Case, CaseFile, CaseFileChunk, CaseFilePage, Firm,
                                     QueryLog, RevokedToken)


def _expired_case_files(db, cutoff: datetime) -> list:
    """Files of cases closed before cutoff (still closed)."""
    return (db.query(CaseFile).join(Case, CaseFile.case_id == Case.id)
            .filter(Case.status == "closed", Case.closed_at.isnot(None), Case.closed_at < cutoff).all())


def _forget_review_runs(db, saver, cutoff: datetime, now: datetime, dry_run: bool) -> int:
    """Delete the stored run state of reviews older than cutoff; returns how many had state."""
    rows = db.query(Approval).filter(func.coalesce(Approval.decided_at, Approval.created_at) < cutoff).all()
    n = 0
    for row in rows:
        config = {"configurable": {"thread_id": row.run_id}}
        if saver is not None and saver.get_tuple(config) is not None:
            n += 1
            if not dry_run:
                saver.delete_thread(row.run_id)
        if row.status == "pending" and not dry_run:
            row.status, row.decided_at = "expired", now
    return n


def purge(db_factory: Callable, *, query_log_days: int, audit_days: int,
          case_files_days: int = RETENTION_CASE_FILES_DAYS,
          dry_run: bool = False, now: datetime = None, checkpointer=None) -> Dict[str, int]:
    """checkpointer: the run-state saver (Postgres in production), or None to skip run state."""
    now = now or datetime.utcnow()
    storage_keys = []
    targets = {
        "query_logs": (QueryLog, now - timedelta(days=query_log_days)),
        "audit_logs": (AuditLog, now - timedelta(days=audit_days)),
    }
    db = db_factory()
    counts: Dict[str, int] = {}
    try:
        for name, (model, cutoff) in targets.items():
            q = db.query(model).filter(model.created_at < cutoff)
            counts[name] = q.count() if dry_run else q.delete(synchronize_session=False)
        expired_tokens = db.query(RevokedToken).filter(RevokedToken.expires_at < now)
        counts["revoked_tokens"] = expired_tokens.count() if dry_run else expired_tokens.delete(synchronize_session=False)
        counts["review_runs"] = _forget_review_runs(db, checkpointer, now - timedelta(days=query_log_days),
                                                    now, dry_run)
        files = _expired_case_files(db, now - timedelta(days=case_files_days))
        counts["case_files"] = len(files)
        if not dry_run and files:
            ids = [f.id for f in files]
            storage_keys = [f.storage_key for f in files]
            db.query(CaseFileChunk).filter(CaseFileChunk.file_id.in_(ids)).delete(synchronize_session=False)
            db.query(CaseFilePage).filter(CaseFilePage.file_id.in_(ids)).delete(synchronize_session=False)
            db.query(CaseFile).filter(CaseFile.id.in_(ids)).delete(synchronize_session=False)
        if dry_run:
            db.rollback()
        else:
            db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()
    # encrypted files go after the rows are gone (a failure here leaves an unreadable orphan,
    # never a row pointing at a missing file)
    from backend.utils import file_store
    for key in storage_keys:
        try:
            file_store.delete_file(key)
        except Exception:
            counts["case_files_not_removed_from_disk"] = counts.get("case_files_not_removed_from_disk", 0) + 1
    return counts


def create_firm(db_factory: Callable, *, name: str, admin_email: str) -> str:
    """Create a firm and a one-time admin invite; returns the invite token."""
    from backend.utils.invites import create_invite
    db = db_factory()
    try:
        firm = Firm(name=name, email=admin_email.strip().lower())
        db.add(firm)
        db.flush()
        _, token = create_invite(db, firm_id=firm.id, email=admin_email, role="admin")
        db.commit()
        return token
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("purge", help="delete data past its retention period")
    p.add_argument("--query-log-days", type=int, default=RETENTION_QUERY_LOG_DAYS)
    p.add_argument("--audit-days", type=int, default=RETENTION_AUDIT_DAYS)
    p.add_argument("--case-files-days", type=int, default=RETENTION_CASE_FILES_DAYS,
                   help="days after a case is closed")
    p.add_argument("--dry-run", action="store_true")
    c = sub.add_parser("create-firm", help="create a firm + one-time admin invite (production onboarding)")
    c.add_argument("--name", required=True)
    c.add_argument("--admin-email", required=True)
    sub.add_parser("preflight", help="check this server's configuration before going live (exit 1 on errors)")
    args = parser.parse_args()

    from backend.database.connection import get_db_factory
    if args.command == "preflight":
        from backend import preflight
        raise SystemExit(preflight.report(preflight.run(get_db_factory())))
    if args.command == "create-firm":
        token = create_firm(get_db_factory(), name=args.name, admin_email=args.admin_email)
        print(f"Firm created. One-time admin invite for {args.admin_email} (shown once):\n{token}")
        return
    saver: Optional[object] = None
    if CHECKPOINTER == "postgres":          # in-memory run state lives only in the API process
        from backend.pipeline import get_checkpointer
        saver = get_checkpointer("postgres")
    counts = purge(get_db_factory(), query_log_days=args.query_log_days,
                   audit_days=args.audit_days, case_files_days=args.case_files_days,
                   dry_run=args.dry_run, checkpointer=saver)
    verb = "Would delete" if args.dry_run else "Deleted"
    for name, n in counts.items():
        print(f"{verb} {n} {name}")


if __name__ == "__main__":
    main()
