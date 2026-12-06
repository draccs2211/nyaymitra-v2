from sqlalchemy import Column, String, DateTime, Float, Boolean, Text, Integer, ForeignKey, JSON, UniqueConstraint
from sqlalchemy.orm import declarative_base, relationship
from datetime import datetime
import uuid

Base = declarative_base()


def generate_uuid():
    return str(uuid.uuid4())


class Firm(Base):
    __tablename__ = "firms"

    id = Column(String, primary_key=True, default=generate_uuid)
    name = Column(String, nullable=False)
    email = Column(String, unique=True, nullable=False)
    plan = Column(String, default="free")       # free, pro, firm
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime, default=datetime.utcnow)

    users = relationship("User", back_populates="firm")
    cases = relationship("Case", back_populates="firm")


class User(Base):
    __tablename__ = "users"

    id = Column(String, primary_key=True, default=generate_uuid)
    firm_id = Column(String, ForeignKey("firms.id"), nullable=True, index=True)
    name = Column(String, nullable=False)
    email = Column(String, unique=True, nullable=False)
    hashed_password = Column(String, nullable=False)
    role = Column(String, default="associate")   # admin, senior, associate
    is_active = Column(Boolean, default=True)
    # Bumped on logout-all / role change / deactivation: invalidates every older token
    token_version = Column(Integer, nullable=False, default=0, server_default="0")
    created_at = Column(DateTime, default=datetime.utcnow)

    firm = relationship("Firm", back_populates="users")
    cases = relationship("Case", back_populates="user")
    queries = relationship("QueryLog", back_populates="user")


class Invite(Base):
    """One-time firm invitation. Only the SHA-256 of the token is stored."""
    __tablename__ = "invites"

    id = Column(String, primary_key=True, default=generate_uuid)
    token_hash = Column(String(64), unique=True, nullable=False)
    firm_id = Column(String, ForeignKey("firms.id"), nullable=False, index=True)
    email = Column(String, nullable=False, index=True)
    role = Column(String, nullable=False)
    created_by = Column(String, ForeignKey("users.id"), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    expires_at = Column(DateTime, nullable=False)
    used_at = Column(DateTime, nullable=True)
    used_by = Column(String, ForeignKey("users.id"), nullable=True)


class RevokedToken(Base):
    """Individually revoked JWTs (logout). Rows can be purged after expires_at."""
    __tablename__ = "revoked_tokens"

    jti = Column(String, primary_key=True)
    expires_at = Column(DateTime, nullable=False, index=True)


class Case(Base):
    __tablename__ = "cases"

    id = Column(String, primary_key=True, default=generate_uuid)
    user_id = Column(String, ForeignKey("users.id"), nullable=False, index=True)
    firm_id = Column(String, ForeignKey("firms.id"), nullable=True, index=True)
    title = Column(String, nullable=False)
    legal_domain = Column(String)
    status = Column(String, default="active")   # active, closed, archived
    notes = Column(Text)
    # Facts sheet of the matter (CaseFacts dict): built from the conversation, edited by
    # the lawyer. Client information — kept with the case, like its documents.
    facts = Column(JSON, nullable=True)
    # Dated events of the matter (CaseTimeline dict), proposed from facts and case files and
    # saved by the lawyer. Client information, like the facts sheet.
    timeline = Column(JSON, nullable=True)
    # Limitation deadlines (CaseLimitation dict): Article + start date confirmed by the lawyer
    limitation = Column(JSON, nullable=True)
    # Contradictions between the case's sources (CaseContradictions dict) the lawyer kept
    contradictions = Column(JSON, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, index=True)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    # Set when the status becomes "closed", cleared on reopening: case files are deleted
    # RETENTION_CASE_FILES_DAYS after this date
    closed_at = Column(DateTime, nullable=True, index=True)

    user = relationship("User", back_populates="cases")
    firm = relationship("Firm", back_populates="cases")
    documents = relationship("Document", back_populates="case")
    queries = relationship("QueryLog", back_populates="case")


class CaseFile(Base):
    """
    A document or photo the lawyer uploaded to a case (FIR, notice, agreement, order...).
    The file itself is encrypted on disk (backend/utils/file_store.py); its name is
    client information too, so it is stored encrypted. Visible to the case creator only.
    """
    __tablename__ = "case_files"

    id = Column(String, primary_key=True, default=generate_uuid)
    case_id = Column(String, ForeignKey("cases.id"), nullable=False, index=True)
    user_id = Column(String, ForeignKey("users.id"), nullable=False, index=True)
    firm_id = Column(String, ForeignKey("firms.id"), nullable=True, index=True)
    name_enc = Column(Text, nullable=False)          # encrypted original file name
    media_type = Column(String, nullable=False)      # application/pdf, image/jpeg, image/png
    size_bytes = Column(Integer, nullable=False)
    storage_key = Column(String, nullable=False)     # path under UPLOAD_DIR
    status = Column(String, nullable=False, default="processing", index=True)  # processing/ready/failed
    error = Column(String, nullable=True)            # short code when failed, never client text
    page_count = Column(Integer, nullable=True)
    ocr_pages = Column(Integer, nullable=True)       # pages whose text came from OCR
    # Agreement review the lawyer saved (AgreementReview JSON, encrypted: it quotes the file)
    review_enc = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, index=True)
    processed_at = Column(DateTime, nullable=True)

    pages = relationship("CaseFilePage", back_populates="file", cascade="all, delete-orphan",
                         order_by="CaseFilePage.page_no")


class CaseFilePage(Base):
    """Text of one page of a case file (encrypted). The lawyer can correct it."""
    __tablename__ = "case_file_pages"
    __table_args__ = (UniqueConstraint("file_id", "page_no", name="uq_case_file_pages_file_page"),)

    id = Column(String, primary_key=True, default=generate_uuid)
    file_id = Column(String, ForeignKey("case_files.id"), nullable=False, index=True)
    page_no = Column(Integer, nullable=False)        # 1-based
    text_enc = Column(Text, nullable=False)          # encrypted page text
    method = Column(String, nullable=False)          # text (PDF text layer) / ocr
    ocr_confidence = Column(Float, nullable=True)    # mean Tesseract word confidence, 0-100
    char_count = Column(Integer, nullable=False, default=0)
    edited = Column(Boolean, nullable=False, default=False)   # corrected by the lawyer

    file = relationship("CaseFile", back_populates="pages")

    LOW_CONFIDENCE = 70.0

    @property
    def text(self) -> str:
        from backend.utils.file_store import decrypt_text
        return decrypt_text(self.text_enc)

    @property
    def confidence_low(self) -> bool:
        """OCR text the lawyer should check: low mean confidence or nothing read."""
        return self.method == "ocr" and not self.edited and (
            self.ocr_confidence is None or self.ocr_confidence < self.LOW_CONFIDENCE)


class CaseFileChunk(Base):
    """
    Search index of a case file: a span of one page's text and its embedding (encrypted),
    so questions on the case can use the relevant passages without re-embedding every time.
    """
    __tablename__ = "case_file_chunks"

    id = Column(String, primary_key=True, default=generate_uuid)
    file_id = Column(String, ForeignKey("case_files.id"), nullable=False, index=True)
    page_no = Column(Integer, nullable=False)
    start_char = Column(Integer, nullable=False)     # span in the page text
    end_char = Column(Integer, nullable=False)
    embedding_enc = Column(Text, nullable=True)      # encrypted float32 vector; null if embedding failed


class Document(Base):
    __tablename__ = "documents"

    id = Column(String, primary_key=True, default=generate_uuid)
    case_id = Column(String, ForeignKey("cases.id"), nullable=True, index=True)
    user_id = Column(String, ForeignKey("users.id"), nullable=False, index=True)
    run_id = Column(String, nullable=True, index=True)   # pipeline run that produced it
    doc_type = Column(String)                    # legal_notice, rti, complaint
    content_hindi = Column(Text)
    content_english = Column(Text)
    status = Column(String, default="draft")     # draft, final (approved), rejected, sent
    created_at = Column(DateTime, default=datetime.utcnow)

    case = relationship("Case", back_populates="documents")


class Approval(Base):
    """
    Durable record of a run awaiting / given human review. Holds no client
    text (that lives in the run state). Authorisation and the reviewer queue
    use this table, so they keep working even if the run state is lost.
    """
    __tablename__ = "approvals"

    run_id = Column(String, primary_key=True)
    requester_id = Column(String, ForeignKey("users.id"), nullable=False, index=True)
    firm_id = Column(String, ForeignKey("firms.id"), nullable=True, index=True)
    case_id = Column(String, ForeignKey("cases.id"), nullable=True)
    document_type = Column(String)
    status = Column(String, nullable=False, default="pending", index=True)  # pending/approved/rejected/expired
    reviewer_id = Column(String, ForeignKey("users.id"), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, index=True)
    decided_at = Column(DateTime, nullable=True)


class QueryLog(Base):
    __tablename__ = "query_logs"

    id = Column(String, primary_key=True, default=generate_uuid)
    user_id = Column(String, ForeignKey("users.id"), nullable=False, index=True)
    case_id = Column(String, ForeignKey("cases.id"), nullable=True, index=True)
    query = Column(Text, nullable=True)            # raw text only if STORE_QUERY_TEXT=true
    query_hmac = Column(String(64), index=True)    # HMAC-SHA256 of the query (correlation without text)
    query_chars = Column(Integer)
    language = Column(String)
    legal_domain = Column(String)
    confidence_score = Column(Float)
    response_time_ms = Column(Integer)
    is_emergency = Column(Boolean, default=False)
    tokens_used = Column(Integer)
    created_at = Column(DateTime, default=datetime.utcnow, index=True)

    user = relationship("User", back_populates="queries")
    case = relationship("Case", back_populates="queries")


class AuditLog(Base):
    __tablename__ = "audit_logs"

    id = Column(String, primary_key=True, default=generate_uuid)
    user_id = Column(String, ForeignKey("users.id"), nullable=True, index=True)
    action = Column(String, nullable=False, index=True)
    resource = Column(String)
    details = Column(JSON)
    ip_address = Column(String)
    created_at = Column(DateTime, default=datetime.utcnow, index=True)
