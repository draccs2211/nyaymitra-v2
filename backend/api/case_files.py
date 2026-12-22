"""
Case files: documents and photos a lawyer uploads to one of their cases.

Visible to the case creator only (like the case itself; others get 404). Every upload,
view, download, edit and delete is audited (who / which file, never the content).

Upload: POST the raw file as the request body (Content-Type = its type, X-File-Name =
URL-encoded name). Not multipart: the multipart parser spools files over 1 MB to an
unencrypted temporary file, this way the file is only ever in memory and then encrypted.
"""
import logging
from datetime import datetime
from typing import List, Optional
from urllib.parse import quote, unquote

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.orm import Session

from backend import config
from backend.case_files import extract, service
from backend.database.connection import get_db, get_db_factory
from backend.database.models import CaseFile, CaseFilePage, User
from backend.utils import file_store
from backend.utils.audit import audit, client_ip
from backend.utils.auth import get_current_user
from backend.utils.cases import get_owned_case
from backend.utils.rate_limit import limit_by_user
from backend.utils.usage import (AGREEMENT_REVIEW, DOCUMENT_FACTS, DOCUMENT_PROVISIONS, record_tokens,
                                 tokens_used_today)

router = APIRouter(prefix="/api/cases/{case_id}/files", tags=["case files"])
logger = logging.getLogger("nyaymitra.case_files")

MAX_PAGE_TEXT = 100_000
PREVIEW_DPI = 110


class PageEdit(BaseModel):
    text: str = Field(max_length=MAX_PAGE_TEXT)


class FactsFromFile(BaseModel):
    pages: Optional[List[int]] = Field(default=None, max_length=200)   # None = every page


def _owned_file(db: Session, case_id: str, file_id: str, user: User) -> CaseFile:
    get_owned_case(db, case_id, user)
    f = db.query(CaseFile).filter(CaseFile.id == file_id, CaseFile.case_id == case_id,
                                  CaseFile.user_id == user.id).first()
    if f is None:
        raise HTTPException(status_code=404, detail="File not found")
    return f


async def _read_body(request: Request, limit: int) -> bytes:
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > limit:
        raise HTTPException(status_code=413, detail=f"File larger than {config.MAX_UPLOAD_MB} MB")
    body = bytearray()
    async for chunk in request.stream():
        body += chunk
        if len(body) > limit:
            raise HTTPException(status_code=413, detail=f"File larger than {config.MAX_UPLOAD_MB} MB")
    return bytes(body)


@router.post("", status_code=202)
async def upload_file(
    case_id: str,
    request: Request,
    background: BackgroundTasks,
    current_user: User = Depends(limit_by_user("upload", config.RATE_LIMIT_UPLOAD_PER_MIN)),
    db: Session = Depends(get_db),
    db_factory=Depends(get_db_factory),
):
    """Store the file encrypted and extract its text in the background (poll the file's status)."""
    case = get_owned_case(db, case_id, current_user)
    if case.status != "active":
        raise HTTPException(status_code=409, detail="Reopen the case to add files")
    count = db.query(func.count(CaseFile.id)).filter(CaseFile.case_id == case_id).scalar()
    if count >= config.MAX_FILES_PER_CASE:
        raise HTTPException(status_code=409, detail=f"A case can hold {config.MAX_FILES_PER_CASE} files")
    data = await _read_body(request, config.MAX_UPLOAD_MB * 1024 * 1024)
    if not data:
        raise HTTPException(status_code=422, detail="Empty file")
    media_type = extract.sniff_media_type(data)
    if media_type is None:
        raise HTTPException(status_code=415, detail="Only PDF, JPG and PNG files can be uploaded")
    if media_type != extract.PDF:
        try:
            data = extract.sanitize_image(data, media_type)        # upright, metadata (GPS) removed
        except extract.ExtractionError as e:
            raise HTTPException(status_code=422, detail=f"Image cannot be used ({e.code})")
    name = service.clean_name(unquote(request.headers.get("x-file-name", "")))
    key = file_store.save_file(case_id, data)
    f = CaseFile(case_id=case_id, user_id=current_user.id, firm_id=current_user.firm_id,
                 name_enc=file_store.encrypt_text(name), media_type=media_type, size_bytes=len(data),
                 storage_key=key, status="processing")
    db.add(f)
    case.updated_at = datetime.utcnow()
    db.commit()
    audit(db_factory, "case_file.upload", user_id=current_user.id, resource=f"case_file:{f.id}",
          ip=client_ip(request), details={"case_id": case_id, "media_type": media_type, "bytes": len(data)})
    background.add_task(service.process_file, db_factory, f.id)
    return service.file_summary(f)


@router.get("")
def list_files(
    case_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    get_owned_case(db, case_id, current_user)
    files = db.query(CaseFile).filter(CaseFile.case_id == case_id, CaseFile.user_id == current_user.id) \
        .order_by(CaseFile.created_at.desc()).all()
    return [service.file_summary(f) for f in files]


@router.get("/{file_id}")
def get_file(
    case_id: str,
    file_id: str,
    http: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    db_factory=Depends(get_db_factory),
):
    """The file's details and the text of every page."""
    f = _owned_file(db, case_id, file_id, current_user)
    audit(db_factory, "case_file.view", user_id=current_user.id, resource=f"case_file:{file_id}", ip=client_ip(http))
    return {**service.file_summary(f), "pages": [service.page_payload(p) for p in f.pages]}


@router.put("/{file_id}/pages/{page_no}")
def edit_page(
    case_id: str,
    file_id: str,
    page_no: int,
    body: PageEdit,
    http: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    db_factory=Depends(get_db_factory),
):
    """The lawyer's corrected text of one page (OCR mistakes)."""
    f = _owned_file(db, case_id, file_id, current_user)
    page = db.query(CaseFilePage).filter(CaseFilePage.file_id == f.id, CaseFilePage.page_no == page_no).first()
    if page is None:
        raise HTTPException(status_code=404, detail="Page not found")
    page.text_enc = file_store.encrypt_text(body.text)
    page.char_count = len(body.text)
    page.edited = True
    from backend.case_files.search import index_page
    index_page(db, f.id, page, body.text)           # questions use the corrected text
    db.commit()
    audit(db_factory, "case_file.edit", user_id=current_user.id, resource=f"case_file:{file_id}",
          ip=client_ip(http), details={"page": page_no})
    return service.page_payload(page)


@router.post("/{file_id}/retry", status_code=202)
def retry_file(
    case_id: str,
    file_id: str,
    background: BackgroundTasks,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    db_factory=Depends(get_db_factory),
):
    """Extract again after a failure (e.g. the server restarted while processing)."""
    f = _owned_file(db, case_id, file_id, current_user)
    if f.status != "failed":
        raise HTTPException(status_code=409, detail="Only failed files can be retried")
    f.status, f.error = "processing", None
    db.commit()
    background.add_task(service.process_file, db_factory, f.id)
    return service.file_summary(f)


def _disposition(name: str) -> str:
    return f"attachment; filename=\"{service.ascii_name(name)}\"; filename*=UTF-8''{quote(name, safe='')}"


@router.get("/{file_id}/download")
def download_file(
    case_id: str,
    file_id: str,
    http: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    db_factory=Depends(get_db_factory),
):
    """The stored file (photos: the cleaned copy without metadata)."""
    f = _owned_file(db, case_id, file_id, current_user)
    try:
        data = file_store.read_file(f.storage_key)
    except file_store.FileStoreError:
        raise HTTPException(status_code=410, detail="The stored file is no longer available")
    audit(db_factory, "case_file.download", user_id=current_user.id, resource=f"case_file:{file_id}",
          ip=client_ip(http))
    return Response(content=data, media_type=f.media_type,
                    headers={"Content-Disposition": _disposition(service.file_name(f)),
                             "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"})


@router.get("/{file_id}/pages/{page_no}/image")
def page_image(
    case_id: str,
    file_id: str,
    page_no: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Picture of one page, shown next to its text so the lawyer can check it."""
    f = _owned_file(db, case_id, file_id, current_user)
    if page_no < 1 or (f.page_count and page_no > f.page_count) or (f.media_type != extract.PDF and page_no != 1):
        raise HTTPException(status_code=404, detail="Page not found")
    try:
        data = file_store.read_file(f.storage_key)
    except file_store.FileStoreError:
        raise HTTPException(status_code=410, detail="The stored file is no longer available")
    media_type = f.media_type
    if f.media_type == extract.PDF:
        try:
            data = extract.render_pdf_page(data, page_no, dpi=PREVIEW_DPI, gray=False)
        except extract.ExtractionError as e:
            raise HTTPException(status_code=503, detail=f"Page picture unavailable ({e.code})")
        media_type = extract.PNG
    return Response(content=data, media_type=media_type,
                    headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"})


@router.delete("/{file_id}", status_code=204)
def delete_file(
    case_id: str,
    file_id: str,
    http: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    db_factory=Depends(get_db_factory),
):
    f = _owned_file(db, case_id, file_id, current_user)
    service.delete_case_file(db, f)
    audit(db_factory, "case_file.delete", user_id=current_user.id, resource=f"case_file:{file_id}",
          ip=client_ip(http), details={"case_id": case_id})


@router.post("/{file_id}/facts")
def facts_from_file(
    case_id: str,
    file_id: str,
    body: FactsFromFile,
    http: Request,
    current_user: User = Depends(limit_by_user("query", config.RATE_LIMIT_QUERY_PER_MIN)),
    db: Session = Depends(get_db),
    db_factory=Depends(get_db_factory),
):
    """
    Proposed facts sheet with what this file adds (page text goes to the LLM). Nothing is
    saved: the lawyer reviews the proposal and saves it with PUT /api/cases/{case_id}/facts.
    """
    from backend.agents import doc_guard
    from backend.agents.facts import MAX_DOCUMENT_FACTS_CHARS, facts_from_document
    case = get_owned_case(db, case_id, current_user)
    f = _owned_file(db, case_id, file_id, current_user)
    if f.status != "ready":
        raise HTTPException(status_code=409, detail="The file's text is not ready")
    wanted = set(body.pages) if body.pages else None
    name = service.file_name(f)
    pages = [(service.page_ref(name, f.media_type, p.page_no), file_store.decrypt_text(p.text_enc))
             for p in f.pages if wanted is None or p.page_no in wanted]
    pages = [(m, t) for m, t in pages if t.strip()]
    if not pages:
        raise HTTPException(status_code=422, detail="No text on the selected pages")
    chars = sum(len(t) for _, t in pages)
    if chars > MAX_DOCUMENT_FACTS_CHARS:
        raise HTTPException(status_code=422,
                            detail=f"Too much text ({chars} characters, limit {MAX_DOCUMENT_FACTS_CHARS}): "
                                   "select fewer pages")
    if config.DAILY_TOKEN_BUDGET and tokens_used_today(db, current_user) >= config.DAILY_TOKEN_BUDGET:
        raise HTTPException(status_code=429, detail="Daily AI usage limit reached for your firm. "
                                                    "It resets at 00:00 UTC.")
    try:
        # sentences addressed to an AI are taken out first (K2, lawyer test 2026-12-15)
        pages, warnings, guard_usage = doc_guard.screen_pages(pages)
        sheet, changes, usage = facts_from_document(case.facts, pages)
        usage = usage + guard_usage
    except Exception as e:
        logger.warning("Facts from case file %s unavailable: %s", file_id, type(e).__name__)
        raise HTTPException(status_code=502, detail="Facts could not be read from the file. Try again.")
    record_tokens(db, current_user, DOCUMENT_FACTS, usage.total, chars)
    audit(db_factory, "case_file.facts", user_id=current_user.id, resource=f"case_file:{file_id}",
          ip=client_ip(http), details={"pages": len(pages), "tokens": usage.total, "ai_text_removed": len(warnings)})
    return {"facts": sheet, "changes": changes, "tokens_used": usage.total, "warnings": warnings}


@router.post("/{file_id}/provisions")
def provisions_in_file(
    case_id: str,
    file_id: str,
    body: FactsFromFile,
    http: Request,
    current_user: User = Depends(limit_by_user("query", config.RATE_LIMIT_QUERY_PER_MIN)),
    db: Session = Depends(get_db),
    db_factory=Depends(get_db_factory),
):
    """
    Provisions the file itself lists (e.g. an FIR's sections), each checked to be written on its
    page, with the BNS counterpart of IPC sections (exact table) or the corpus title. Not saved.
    """
    from backend.agents import doc_guard
    from backend.case_files.provisions import IPC, MAX_PROVISIONS_CHARS, bns_savings, provisions_in_document
    get_owned_case(db, case_id, current_user)
    f = _owned_file(db, case_id, file_id, current_user)
    if f.status != "ready":
        raise HTTPException(status_code=409, detail="The file's text is not ready")
    wanted = set(body.pages) if body.pages else None
    name = service.file_name(f)
    pages = [(service.page_ref(name, f.media_type, p.page_no), file_store.decrypt_text(p.text_enc))
             for p in f.pages if wanted is None or p.page_no in wanted]
    pages = [(m, t) for m, t in pages if t.strip()]
    if not pages:
        raise HTTPException(status_code=422, detail="No text on the selected pages")
    chars = sum(len(t) for _, t in pages)
    if chars > MAX_PROVISIONS_CHARS:
        raise HTTPException(status_code=422,
                            detail=f"Too much text ({chars} characters, limit {MAX_PROVISIONS_CHARS}): "
                                   "select fewer pages")
    if config.DAILY_TOKEN_BUDGET and tokens_used_today(db, current_user) >= config.DAILY_TOKEN_BUDGET:
        raise HTTPException(status_code=429, detail="Daily AI usage limit reached for your firm. "
                                                    "It resets at 00:00 UTC.")
    try:
        # sentences addressed to an AI are taken out first (K2, lawyer test 2026-12-15); a section is kept only if
        # its number is on the cleaned page, so a section named only in such a sentence is not listed
        pages, warnings, guard_usage = doc_guard.screen_pages(pages)
        items, dropped, usage = provisions_in_document(pages)
        usage = usage + guard_usage
    except Exception as e:
        logger.warning("Provisions of case file %s unavailable: %s", file_id, type(e).__name__)
        raise HTTPException(status_code=502, detail="The sections could not be read from the file. Try again.")
    record_tokens(db, current_user, DOCUMENT_PROVISIONS, usage.total, chars)
    audit(db_factory, "case_file.provisions", user_id=current_user.id, resource=f"case_file:{file_id}",
          ip=client_ip(http), details={"pages": len(pages), "found": len(items), "tokens": usage.total,
                                       "ai_text_removed": len(warnings)})
    has_ipc = any(i["act"] == IPC for i in items)
    return {"provisions": items, "dropped": dropped, "savings": bns_savings() if has_ipc else None,
            "tokens_used": usage.total, "warnings": warnings}


class ReviewRequest(BaseModel):
    review: dict


def _saved_review(f: CaseFile) -> Optional[dict]:
    from backend.agents.schemas import AgreementReview
    if not f.review_enc:
        return None
    try:
        return AgreementReview.model_validate_json(file_store.decrypt_text(f.review_enc)).model_dump()
    except Exception:
        return None


@router.post("/{file_id}/review")
def review_file(
    case_id: str,
    file_id: str,
    http: Request,
    current_user: User = Depends(limit_by_user("query", config.RATE_LIMIT_QUERY_PER_MIN)),
    db: Session = Depends(get_db),
    db_factory=Depends(get_db_factory),
):
    """
    Agreement review of the whole file (its text goes to the LLM; the legal corpus is searched for
    provisions that may bear on it). Not saved: the lawyer saves it with PUT.
    """
    from backend.agents import doc_guard
    from backend.agents.agreement_review import MAX_REVIEW_CHARS, review_agreement
    get_owned_case(db, case_id, current_user)
    f = _owned_file(db, case_id, file_id, current_user)
    if f.status != "ready":
        raise HTTPException(status_code=409, detail="The file's text is not ready")
    name = service.file_name(f)
    pages = [(service.page_ref(name, f.media_type, p.page_no), file_store.decrypt_text(p.text_enc)) for p in f.pages]
    pages = [(m, t) for m, t in pages if t.strip()]
    if not pages:
        raise HTTPException(status_code=422, detail="The file has no text")
    chars = sum(len(m) + len(t) + 4 for m, t in pages)
    if chars > MAX_REVIEW_CHARS:
        raise HTTPException(status_code=422,
                            detail=f"The agreement is too long to review at once ({chars} characters, "
                                   f"limit {MAX_REVIEW_CHARS})")
    if config.DAILY_TOKEN_BUDGET and tokens_used_today(db, current_user) >= config.DAILY_TOKEN_BUDGET:
        raise HTTPException(status_code=429, detail="Daily AI usage limit reached for your firm. "
                                                    "It resets at 00:00 UTC.")
    try:
        # sentences addressed to an AI are taken out first (K2, lawyer test 2026-12-15); the terms' quotes
        # are then checked against the cleaned pages, so no term can come from such a sentence
        pages, warnings, guard_usage = doc_guard.screen_pages(pages)
        review, dropped, usage = review_agreement(pages)
        usage = usage + guard_usage
    except Exception as e:
        logger.warning("Review of case file %s unavailable: %s", file_id, type(e).__name__)
        raise HTTPException(status_code=502, detail="The agreement could not be reviewed. Try again.")
    record_tokens(db, current_user, AGREEMENT_REVIEW, usage.total, chars)
    audit(db_factory, "case_file.review", user_id=current_user.id, resource=f"case_file:{file_id}",
          ip=client_ip(http), details={"terms": len(review["clauses"]), "dropped": dropped,
                                       "provisions": len(review["provisions"]), "tokens": usage.total,
                                       "ai_text_removed": len(warnings)})
    return {"review": review, "dropped": dropped, "tokens_used": usage.total, "warnings": warnings}


@router.get("/{file_id}/review")
def get_review(case_id: str, file_id: str, http: Request, current_user: User = Depends(get_current_user),
               db: Session = Depends(get_db), db_factory=Depends(get_db_factory)):
    f = _owned_file(db, case_id, file_id, current_user)
    audit(db_factory, "case_file.review_view", user_id=current_user.id, resource=f"case_file:{file_id}",
          ip=client_ip(http))
    return {"review": _saved_review(f)}


@router.put("/{file_id}/review")
def save_review(case_id: str, file_id: str, body: ReviewRequest, http: Request,
                current_user: User = Depends(get_current_user),
                db: Session = Depends(get_db), db_factory=Depends(get_db_factory)):
    """Save a review the lawyer accepted (terms they removed stay out)."""
    from backend.agents.schemas import AgreementReview
    f = _owned_file(db, case_id, file_id, current_user)
    try:
        review = AgreementReview.model_validate(body.review)
    except Exception:
        raise HTTPException(status_code=422, detail="Not a valid review")
    if not review.agreement_type and not review.clauses:
        raise HTTPException(status_code=422, detail="Nothing to save")
    f.review_enc = file_store.encrypt_text(review.model_dump_json())
    db.commit()
    audit(db_factory, "case_file.review_save", user_id=current_user.id, resource=f"case_file:{file_id}",
          ip=client_ip(http), details={"terms": len(review.clauses)})
    return {"review": review.model_dump()}


@router.delete("/{file_id}/review")
def delete_review(case_id: str, file_id: str, http: Request, current_user: User = Depends(get_current_user),
                  db: Session = Depends(get_db), db_factory=Depends(get_db_factory)):
    f = _owned_file(db, case_id, file_id, current_user)
    f.review_enc = None
    db.commit()
    audit(db_factory, "case_file.review_delete", user_id=current_user.id, resource=f"case_file:{file_id}",
          ip=client_ip(http))
    return {"review": None}
