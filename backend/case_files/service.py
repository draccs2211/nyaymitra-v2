"""
Processing and housekeeping of case files (rows in case_files / case_file_pages).

process_file() runs after the upload response (FastAPI background task, worker thread):
read the encrypted file, extract the text of every page, store it encrypted, mark the
file ready or failed. At most OCR_WORKERS files are processed at once (OCR is CPU-heavy).
"""
import logging
import re
import threading
import unicodedata
from datetime import datetime
from typing import Callable, List, Optional, Sequence, Tuple

from sqlalchemy.orm import Session

from backend import config
from backend.case_files import extract
from backend.database.models import CaseFile, CaseFileChunk, CaseFilePage
from backend.utils import file_store

logger = logging.getLogger("nyaymitra.case_files")

_slots = threading.BoundedSemaphore(max(1, config.OCR_WORKERS))


def clean_name(name: str) -> str:
    """Display name from the uploaded file name: last path part, no control characters."""
    name = re.split(r"[\\/]", name or "")[-1]
    name = "".join(ch for ch in unicodedata.normalize("NFC", name) if unicodedata.category(ch)[0] != "C")
    return name.strip()[:200] or "document"


def ascii_name(name: str) -> str:
    """ASCII fallback for Content-Disposition (Hindi names drop out)."""
    stem, dot, ext = name.rpartition(".")
    stem = stem if dot else name
    safe = re.sub(r"_+", "_", re.sub(r"[^A-Za-z0-9.-]+", "_", stem)).strip("_.") or "document"
    ext = re.sub(r"[^A-Za-z0-9]", "", ext)[:5] if dot else ""
    return safe[:100] + (f".{ext}" if ext else "")


def file_name(f: CaseFile) -> str:
    try:
        return file_store.decrypt_text(f.name_enc)
    except file_store.FileStoreError:
        return "document"


def page_ref(name: str, media_type: str, page_no: int) -> str:
    """How a page is cited: "FIR.pdf, p.2" (PDF) or the file name (photo)."""
    return f"{name}, p.{page_no}" if media_type == "application/pdf" else name


def case_pages(db: Session, case_id: str, user_id: str, file_ids: Optional[Sequence[str]],
               max_chars: int) -> Tuple[List[Tuple[str, str]], List[str], List[str], int]:
    """
    Decrypted page text of a case's ready files ([(page ref, text)]), oldest file first, for a
    prompt of at most `max_chars`. Whole files only: a file is read completely or skipped.
    `file_ids` None = every ready file. Returns (pages, used file ids, skipped file ids, chars).
    """
    q = db.query(CaseFile).filter(CaseFile.case_id == case_id, CaseFile.user_id == user_id,
                                  CaseFile.status == "ready")
    if file_ids is not None:
        q = q.filter(CaseFile.id.in_(list(file_ids)))
    pages, used, skipped, chars = [], [], [], 0
    for f in q.order_by(CaseFile.created_at).all():
        name = file_name(f)
        texts = [(page_ref(name, f.media_type, p.page_no), file_store.decrypt_text(p.text_enc)) for p in f.pages]
        texts = [(m, t) for m, t in texts if t.strip()]
        if not texts:
            continue
        size = sum(len(m) + len(t) + 4 for m, t in texts)
        if chars + size > max_chars:
            skipped.append(f.id)
            continue
        pages += texts
        used.append(f.id)
        chars += size
    return pages, used, skipped, chars


def file_summary(f: CaseFile) -> dict:
    """List entry: no page text."""
    low = [p.page_no for p in f.pages if p.confidence_low]
    return {
        "id": f.id, "case_id": f.case_id, "name": file_name(f), "media_type": f.media_type,
        "size_bytes": f.size_bytes, "status": f.status, "error": f.error,
        "page_count": f.page_count, "ocr_pages": f.ocr_pages, "low_confidence_pages": low,
        "has_review": bool(f.review_enc),
        "created_at": f.created_at.isoformat() if f.created_at else None,
        "processed_at": f.processed_at.isoformat() if f.processed_at else None,
    }


def page_payload(p: CaseFilePage) -> dict:
    return {"page_no": p.page_no, "text": p.text, "method": p.method,
            "confidence": p.ocr_confidence, "low_confidence": p.confidence_low, "edited": bool(p.edited)}


def _store_pages(db: Session, f: CaseFile, pages: List[extract.PageText]) -> None:
    db.query(CaseFilePage).filter(CaseFilePage.file_id == f.id).delete()
    for p in pages:
        db.add(CaseFilePage(file_id=f.id, page_no=p.page_no, text_enc=file_store.encrypt_text(p.text),
                            method=p.method, ocr_confidence=p.confidence, char_count=len(p.text)))
    f.page_count = len(pages)
    f.ocr_pages = sum(1 for p in pages if p.method == "ocr")


def process_file(db_factory: Callable, file_id: str) -> Optional[str]:
    """Extract and store the text of one file. Returns the final status (None if the file is gone)."""
    with _slots:
        db = db_factory()
        try:
            f = db.get(CaseFile, file_id)
            if f is None:
                return None
            f.status, f.error = "processing", None
            db.commit()
            try:
                pages = extract.extract(file_store.read_file(f.storage_key), f.media_type)
                _store_pages(db, f, pages)
                from backend.case_files.search import index_file
                index_file(db, f, {p.page_no: p.text for p in pages})
                f.status = "ready"
            except extract.ExtractionError as e:
                db.rollback()
                f = db.get(CaseFile, file_id)
                f.status, f.error = "failed", e.code
                logger.warning("Case file %s failed: %s", file_id, e.code)
            except Exception as e:                       # never leave a file stuck in "processing"
                db.rollback()
                f = db.get(CaseFile, file_id)
                f.status, f.error = "failed", "internal"
                logger.exception("Case file %s failed (%s)", file_id, type(e).__name__)
            f.processed_at = datetime.utcnow()
            db.commit()
            return f.status
        finally:
            db.close()


def mark_interrupted(db: Session) -> int:
    """At startup: files left "processing" by a restart can be retried by the lawyer."""
    n = db.query(CaseFile).filter(CaseFile.status == "processing") \
        .update({CaseFile.status: "failed", CaseFile.error: "interrupted"}, synchronize_session=False)
    db.commit()
    return n


def delete_case_file(db: Session, f: CaseFile) -> None:
    """Remove the stored file, its page text and the row (commit included)."""
    file_store.delete_file(f.storage_key)
    db.query(CaseFileChunk).filter(CaseFileChunk.file_id == f.id).delete()
    db.query(CaseFilePage).filter(CaseFilePage.file_id == f.id).delete()
    db.delete(f)
    db.commit()
