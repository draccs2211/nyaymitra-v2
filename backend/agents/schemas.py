"""
Pydantic output schemas for every NyayMitra agent.

Each agent builds one of the *Output models and returns `to_state(model)`,
a partial dict merged into NyayMitraState by LangGraph. Fields left as None
are dropped, so an agent only writes the state keys it actually sets.
"""
import re
from typing import Any, Dict, List, Literal, Optional, get_args

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_serializer, model_validator

from backend.config import LEGAL_DOMAINS

# ─── Shared types ─────────────────────────────────────────────────────────────

Language = Literal["en", "hi", "hinglish"]
Urgency = Literal["critical", "high", "medium", "low"]
# Actions the user asked for; executed in fixed pipeline order, not list order
RequestedAction = Literal["research", "drafting", "referral", "case_summary", "revise_draft", "conversation"]
# What a message that is not a question of law is ("conversation" action)
ConversationKind = Literal["greeting", "thanks", "about_assistant", "off_topic", "unclear",
                           "about_chat", "rework_answer", "no_draft"]
EmergencyType = Literal[
    "physical_threat", "domestic_violence", "sexual_assault", "custody_emergency",
    "illegal_detention", "anticipatory_bail_urgent", "property_emergency",
    "court_emergency", "self_harm", "other",
]
ApprovalStatus = Literal["not_required", "pending", "approved", "rejected"]
DocumentType = Literal[
    "legal_notice", "rti_application", "consumer_complaint",
    "police_complaint", "vakalatnama", "other",
]


class _Base(BaseModel):
    model_config = ConfigDict(extra="forbid")


def to_state(model: BaseModel) -> Dict[str, Any]:
    """Serialize an agent output to a partial state update (None fields omitted)."""
    return model.model_dump(exclude_none=True)


def _coerce_choice(value: Any, choices: tuple, default: str) -> str:
    """Normalize an LLM-provided enum value; unknown values fall back to default."""
    if isinstance(value, str):
        v = value.strip().lower()
        if v in choices:
            return v
    return default


# ─── Guardian ─────────────────────────────────────────────────────────────────

class GuardianLLMOutput(BaseModel):
    """Raw urgency classification from the guardian LLM."""
    model_config = ConfigDict(extra="ignore")

    is_emergency: bool = False
    emergency_type: str = ""
    writer_at_risk: bool = False     # self_harm only: the person at risk is the one writing
    reasoning: str = ""

    @model_validator(mode="after")
    def _consistent(self):
        if not self.is_emergency:
            self.emergency_type = ""
        else:
            self.emergency_type = _coerce_choice(self.emergency_type, get_args(EmergencyType), "other")
        if self.emergency_type != "self_harm":
            self.writer_at_risk = False
        return self


class GuardianOutput(_Base):
    tokens_used: Optional[int] = None
    is_emergency: bool
    emergency_type: str = ""
    urgency_level: Literal["", "CRITICAL", "HIGH", "MEDIUM"] = ""
    urgent_alert: str = ""
    writer_at_risk: bool = False
    guardian_status: Literal["checked", "unavailable"]


# ─── Orchestrator ─────────────────────────────────────────────────────────────

class CitedProvision(BaseModel):
    """A provision the user explicitly cites: full Act name + section number."""
    model_config = ConfigDict(extra="ignore")
    act: str = ""
    section: str = ""

    @field_validator("act", "section", mode="before")
    @classmethod
    def _clean(cls, v):
        return " ".join(str(v or "").split())[:200]


class ClassificationLLMOutput(BaseModel):
    """Validates the raw JSON returned by the orchestrator LLM (lenient per field)."""
    model_config = ConfigDict(extra="ignore")

    message_type: str = "legal"   # "legal", "change_draft" or a ConversationKind; unknown values count as legal
    draft_number: int = 1         # which listed draft a change is for (1 = latest)
    legal_domain: str = "general"
    requested_actions: List[RequestedAction] = Field(default_factory=lambda: ["research"])
    language: Language = "en"
    search_query_en: str = ""
    search_terms_en: str = ""     # statutory vocabulary for the issue (no Acts / section numbers)
    cited_provisions: List[CitedProvision] = Field(default_factory=list)   # only what the user cites
    jurisdiction: str = "IN"      # IN-XX if the query names an Indian state/UT (or a city in it)
    district: str = ""            # official district name if the query names a district/city
    urgency: Urgency = "low"
    key_issues: List[str] = Field(default_factory=list)
    suggested_acts: List[str] = Field(default_factory=list)
    reasoning: str = ""

    @field_validator("legal_domain", mode="before")
    @classmethod
    def _domain(cls, v):
        return _coerce_choice(v, tuple(LEGAL_DOMAINS), "general")

    @field_validator("district", mode="before")
    @classmethod
    def _district(cls, v):
        v = " ".join(str(v or "").split())[:80]
        return "" if v.lower() in ("", "none", "null", "unknown", "n/a") else v

    @field_validator("jurisdiction", mode="before")
    @classmethod
    def _jurisdiction(cls, v):
        v = str(v or "").strip().upper()
        return v if re.match(r"^IN(-[A-Z]{2})?$", v) else "IN"

    @field_validator("search_query_en", "search_terms_en", mode="before")
    @classmethod
    def _search_query(cls, v):
        return " ".join(str(v).split())[:300] if v else ""

    @field_validator("cited_provisions", mode="before")
    @classmethod
    def _cited(cls, v):
        # keep well-formed {act, section} items with a section; drop anything else
        items = v if isinstance(v, list) else []
        return [i for i in items if isinstance(i, dict) and str(i.get("section") or "").strip()][:5]

    @field_validator("search_terms_en", mode="after")
    @classmethod
    def _terms_no_numbers(cls, v):
        # section numbers in search terms can point retrieval at the wrong code (IPC vs BNS
        # numbering); the prompt forbids them, this drops any phrase that still has one
        return ", ".join(p.strip() for p in v.split(",") if p.strip() and not any(c.isdigit() for c in p))

    @field_validator("language", mode="before")
    @classmethod
    def _language(cls, v):
        return _coerce_choice(v, get_args(Language), "en")

    @field_validator("urgency", mode="before")
    @classmethod
    def _urgency(cls, v):
        return _coerce_choice(v, get_args(Urgency), "low")

    @field_validator("requested_actions", mode="before")
    @classmethod
    def _actions(cls, v):
        """Keep known actions, de-duplicated in order; never empty."""
        if isinstance(v, str):
            v = [v]
        allowed = get_args(RequestedAction)
        out = []
        for a in v or []:
            a = a.strip().lower() if isinstance(a, str) else a
            if a in allowed and a not in out:
                out.append(a)
        # whether it is conversation is decided by message_type
        return [a for a in out if a != "conversation"] or ["research"]

    @field_validator("draft_number", mode="before")
    @classmethod
    def _draft_number(cls, v):
        return int(v) if str(v).strip().isdigit() else 1

    @field_validator("message_type", mode="before")
    @classmethod
    def _message_type(cls, v):
        return _coerce_choice(v, get_args(ConversationKind) + ("change_draft",), "legal")

    @field_validator("key_issues", "suggested_acts", mode="before")
    @classmethod
    def _str_list(cls, v):
        if v is None:
            return []
        if isinstance(v, str):
            return [v]
        return [str(x) for x in v if x]


class ClassificationMeta(_Base):
    urgency: Urgency
    key_issues: List[str] = Field(default_factory=list)
    suggested_acts: List[str] = Field(default_factory=list)
    reasoning: str = ""


class OrchestratorOutput(_Base):
    tokens_used: Optional[int] = None
    legal_domain: str
    requested_actions: List[RequestedAction] = Field(min_length=1)
    conversation_kind: str = ""
    previous_draft: Optional[Dict[str, Any]] = None      # set when an older draft of the chat is meant
    language: Language
    search_query_en: str = ""
    search_terms_en: str = ""
    cited_provisions: List[CitedProvision] = Field(default_factory=list)
    jurisdiction: Optional[str] = None
    district: Optional[str] = None
    classification: ClassificationMeta


class OverviewOutput(_Base):
    """Recap of the matter from its own records (overview agent): no legal search, nothing to review."""
    final_response: str
    next_steps: List[str] = Field(default_factory=list)
    verified_sources: List[str] = Field(default_factory=list)
    confidence_score: float = 1.0
    human_approval_needed: bool = False
    approval_status: ApprovalStatus = "not_required"


class ConversationOutput(_Base):
    """Reply to a message that is not a question of law (conversation agent): no legal search."""
    tokens_used: Optional[int] = None
    final_response: str
    verified_sources: List[str] = Field(default_factory=list)
    analysis_unverified_citations: List[str] = Field(default_factory=list)
    hallucination_detected: bool = False
    confidence_score: float = 1.0
    human_approval_needed: bool = False
    approval_status: ApprovalStatus = "not_required"


# ─── Case facts (memory across messages) ──────────────────────────────────────

FactCategory = Literal["parties", "dates", "amounts", "place", "events",
                       "documents", "client_goal", "other"]
# user = from the conversation; lawyer = typed/edited by the lawyer in the facts panel;
# document = read from an uploaded case file (ref says where)
FactSource = Literal["user", "lawyer", "document"]
MAX_FACT_ITEMS = 40
MAX_FACT_CHARS = 300
MAX_FACT_SUMMARY_CHARS = 600
MAX_FACT_REF_CHARS = 120


class FactItem(BaseModel):
    model_config = ConfigDict(extra="ignore")

    category: str = "other"
    text: str = Field(min_length=1)
    source: FactSource = "user"
    ref: str = ""            # where a document fact comes from, e.g. "FIR.pdf, p.2"

    @field_validator("ref", mode="before")
    @classmethod
    def _ref(cls, v):
        return " ".join(str(v or "").split())[:MAX_FACT_REF_CHARS]

    @model_serializer(mode="wrap")
    def _drop_empty_ref(self, handler):
        data = handler(self)
        if not data.get("ref"):
            data.pop("ref", None)       # only document facts carry a ref
        return data

    @field_validator("category", mode="before")
    @classmethod
    def _category(cls, v):
        return _coerce_choice(v, get_args(FactCategory), "other")

    @field_validator("source", mode="before")
    @classmethod
    def _source(cls, v):
        return v if v in get_args(FactSource) else "user"

    @field_validator("text", mode="before")
    @classmethod
    def _text(cls, v):
        return " ".join(str(v or "").split())[:MAX_FACT_CHARS]


class CaseFacts(BaseModel):
    """The running facts sheet of a matter: built from the conversation, editable by the lawyer."""
    model_config = ConfigDict(extra="ignore")

    summary: str = ""
    items: List[FactItem] = Field(default_factory=list)

    @field_validator("summary", mode="before")
    @classmethod
    def _summary(cls, v):
        return " ".join(str(v or "").split())[:MAX_FACT_SUMMARY_CHARS]

    @field_validator("items", mode="before")
    @classmethod
    def _items(cls, v):
        # Drop malformed/empty entries instead of failing the whole sheet; dedupe; cap
        out, seen = [], set()
        for raw in v or []:
            try:
                item = FactItem.model_validate(raw)
            except Exception:
                continue
            key = item.text.casefold()
            if key in seen:
                continue
            seen.add(key)
            out.append(item)
        return out[:MAX_FACT_ITEMS]


class FactsLLMOutput(CaseFacts):
    changes: List[str] = Field(default_factory=list)   # what the newest message added or corrected

    @field_validator("changes", mode="before")
    @classmethod
    def _changes(cls, v):
        return [" ".join(str(c).split())[:MAX_FACT_CHARS] for c in (v or []) if str(c).strip()][:10]


# ─── Case timeline ────────────────────────────────────────────────────────────

TimelineSource = Literal["document", "facts", "lawyer"]
MAX_TIMELINE_EVENTS = 100
MAX_TIMELINE_DATE_TEXT = 80


class TimelineEvent(BaseModel):
    """One dated event of a matter. `date` is ISO, possibly partial ("2026-03" / "2026")."""
    model_config = ConfigDict(extra="ignore")

    date: str
    text: str = Field(min_length=1)
    date_text: str = ""        # the date as written in the source ("05/03/2026", "12 अक्टूबर 2026")
    source: TimelineSource = "lawyer"
    ref: str = ""              # "FIR.pdf, p.1" for document events
    uncertain: bool = False    # date not stated in full (e.g. year taken from context): check it

    @field_validator("date", mode="before")
    @classmethod
    def _date(cls, v):
        from backend.utils.dates import valid_partial_iso
        v = str(v or "").strip()
        if not valid_partial_iso(v):
            raise ValueError("date must be YYYY, YYYY-MM or YYYY-MM-DD")
        return v

    @field_validator("text", mode="before")
    @classmethod
    def _text(cls, v):
        return " ".join(str(v or "").split())[:MAX_FACT_CHARS]

    @field_validator("date_text", mode="before")
    @classmethod
    def _date_text(cls, v):
        return " ".join(str(v or "").split())[:MAX_TIMELINE_DATE_TEXT]

    @field_validator("ref", mode="before")
    @classmethod
    def _ref(cls, v):
        return " ".join(str(v or "").split())[:MAX_FACT_REF_CHARS]

    @field_validator("source", mode="before")
    @classmethod
    def _source(cls, v):
        return v if v in get_args(TimelineSource) else "lawyer"


class CaseTimeline(BaseModel):
    """Dated events of a matter, oldest first (partial dates sort before full ones of that period)."""
    model_config = ConfigDict(extra="ignore")

    events: List[TimelineEvent] = Field(default_factory=list)

    @field_validator("events", mode="before")
    @classmethod
    def _events(cls, v):
        out, seen = [], set()
        for raw in v or []:
            try:
                ev = TimelineEvent.model_validate(raw)
            except Exception:
                continue
            key = (ev.date, ev.text.casefold())
            if key not in seen:
                seen.add(key)
                out.append(ev)
        out.sort(key=lambda e: e.date)          # stable: same-date events keep their order
        return out[:MAX_TIMELINE_EVENTS]


# ─── Limitation deadlines ─────────────────────────────────────────────────────

MAX_DEADLINES = 20


class LimitationDeadline(BaseModel):
    """A last date counted from a Limitation Act Article the lawyer chose and a start date they confirmed."""
    model_config = ConfigDict(extra="ignore")

    id: str
    proceeding: str = Field(min_length=1, max_length=300)    # e.g. "Suit to recover the loan"
    article: str
    article_title: str = ""
    period_index: int = 0
    period_text: str
    start_date: str                                          # YYYY-MM-DD
    start_note: str = Field(default="", max_length=300)      # what the start date is (event / ref)
    last_date: str                                           # YYYY-MM-DD, start day excluded (s.12(1))
    created_at: str = ""


class CaseLimitation(BaseModel):
    model_config = ConfigDict(extra="ignore")

    deadlines: List[LimitationDeadline] = Field(default_factory=list)

    @field_validator("deadlines", mode="before")
    @classmethod
    def _deadlines(cls, v):
        out = []
        for raw in v or []:
            try:
                out.append(LimitationDeadline.model_validate(raw))
            except Exception:
                continue
        out.sort(key=lambda d: d.last_date)
        return out[:MAX_DEADLINES]


# ─── Contradictions between sources ───────────────────────────────────────────

MAX_CONTRADICTIONS = 50
MAX_QUOTE_CHARS = 400
ContradictionTopic = Literal["date", "amount", "name", "place", "sequence", "other"]
QuoteSource = Literal["document", "facts"]


class ContradictionSide(BaseModel):
    """What one source says: an exact quote and where it is (page ref, or the facts sheet)."""
    model_config = ConfigDict(extra="ignore")

    quote: str = Field(min_length=1)
    value: str = ""            # the differing detail, as written inside the quote
    source: QuoteSource = "document"
    ref: str = ""              # "FIR.pdf, p.1"; empty for the facts sheet

    @field_validator("value", mode="before")
    @classmethod
    def _value(cls, v):
        return " ".join(str(v or "").split())[:120]

    @field_validator("quote", mode="before")
    @classmethod
    def _quote(cls, v):
        return " ".join(str(v or "").split())[:MAX_QUOTE_CHARS]

    @field_validator("ref", mode="before")
    @classmethod
    def _ref(cls, v):
        return " ".join(str(v or "").split())[:MAX_FACT_REF_CHARS]


class Contradiction(BaseModel):
    """Two sources of a matter that say different things about the same point. No view on which is right."""
    model_config = ConfigDict(extra="ignore")

    id: str = Field(min_length=1, max_length=40)
    topic: ContradictionTopic = "other"
    text: str = Field(min_length=1)            # what differs, neutral
    a: ContradictionSide
    b: ContradictionSide
    status: Literal["open", "resolved"] = "open"
    note: str = ""                             # the lawyer's note (e.g. how it was explained)

    @field_validator("topic", mode="before")
    @classmethod
    def _topic(cls, v):
        return v if v in get_args(ContradictionTopic) else "other"

    @field_validator("text", mode="before")
    @classmethod
    def _text(cls, v):
        return " ".join(str(v or "").split())[:300]

    @field_validator("note", mode="before")
    @classmethod
    def _note(cls, v):
        return str(v or "").strip()[:1000]


class CaseContradictions(BaseModel):
    """Contradictions the lawyer kept for a case (open first, in the order they were saved)."""
    model_config = ConfigDict(extra="ignore")

    items: List[Contradiction] = Field(default_factory=list)

    @field_validator("items", mode="before")
    @classmethod
    def _items(cls, v):
        out, seen = [], set()
        for raw in v or []:
            try:
                c = Contradiction.model_validate(raw)
            except Exception:
                continue
            if c.id not in seen:
                seen.add(c.id)
                out.append(c)
        out.sort(key=lambda c: c.status != "open")
        return out[:MAX_CONTRADICTIONS]


# ─── Agreement review (one case file) ─────────────────────────────────────────

def _one_line(v, n: int) -> str:
    return " ".join(str(v or "").split())[:n]


class ReviewClause(BaseModel):
    """One term of the agreement: a neutral summary and the exact words it rests on (checked on the page)."""
    model_config = ConfigDict(extra="ignore")

    heading: str = Field(min_length=1)
    summary: str = Field(min_length=1)
    quote: str = Field(min_length=1)
    ref: str = ""

    @model_validator(mode="before")
    @classmethod
    def _clean(cls, v):
        if isinstance(v, dict):
            v = {**v, "heading": _one_line(v.get("heading"), 80), "summary": _one_line(v.get("summary"), 400),
                 "quote": _one_line(v.get("quote"), MAX_QUOTE_CHARS), "ref": _one_line(v.get("ref"), MAX_FACT_REF_CHARS)}
        return v


class ReviewGap(BaseModel):
    """A term such agreements usually state that this one does not: a question for the lawyer."""
    model_config = ConfigDict(extra="ignore")

    point: str = Field(min_length=1)
    question: str = Field(min_length=1)

    @model_validator(mode="before")
    @classmethod
    def _clean(cls, v):
        if isinstance(v, dict):
            v = {**v, "point": _one_line(v.get("point"), 120), "question": _one_line(v.get("question"), 300)}
        return v


class ReviewProvision(BaseModel):
    """A corpus provision that may bear on the agreement (Act, section, title and text from the corpus)."""
    model_config = ConfigDict(extra="ignore")

    act: str = Field(min_length=1)
    section: str = ""
    title: str = ""
    jurisdiction: str = "IN"
    repealed_by: str = ""
    excerpt: str = ""
    why: str = ""              # the AI's pointer: which term, what to check

    @model_validator(mode="before")
    @classmethod
    def _clean(cls, v):
        if isinstance(v, dict):
            v = {**v, "excerpt": str(v.get("excerpt") or "").strip()[:600], "why": _one_line(v.get("why"), 400)}
        return v


class AgreementReview(BaseModel):
    """Review of one agreement: terms as written, terms not written, provisions to check. No verdicts."""
    model_config = ConfigDict(extra="ignore")

    agreement_type: str = ""
    clauses: List[ReviewClause] = Field(default_factory=list)
    not_written: List[ReviewGap] = Field(default_factory=list)
    provisions: List[ReviewProvision] = Field(default_factory=list)
    outside_corpus: List[str] = Field(default_factory=list)    # laws named only, not in NyayMitra's texts
    created_at: str = ""

    @field_validator("agreement_type", mode="before")
    @classmethod
    def _type(cls, v):
        return _one_line(v, 120)

    @field_validator("clauses", "not_written", "provisions", mode="before")
    @classmethod
    def _lists(cls, v, info):
        model, cap = {"clauses": (ReviewClause, 40), "not_written": (ReviewGap, 10),
                      "provisions": (ReviewProvision, 8)}[info.field_name]
        out = []
        for raw in v or []:
            try:
                out.append(model.model_validate(raw))
            except Exception:
                continue
        return out[:cap]

    @field_validator("outside_corpus", mode="before")
    @classmethod
    def _outside(cls, v):
        out = []
        for name in v or []:
            name = _one_line(name, 80)
            if name and name.casefold() not in {n.casefold() for n in out}:
                out.append(name)
        return out[:5]


class FactsOutput(_Base):
    tokens_used: Optional[int] = None
    case_facts: Dict[str, Any]                 # CaseFacts.model_dump()
    facts_changes: List[str] = Field(default_factory=list)
    facts_status: Literal["updated", "unchanged", "unavailable"]


# ─── Research ─────────────────────────────────────────────────────────────────

class RetrievedDoc(BaseModel):
    model_config = ConfigDict(extra="allow")  # retriever may add scores later

    id: str
    content: str
    metadata: Dict[str, Any] = Field(default_factory=dict)
    score: Optional[float] = None
    source: Optional[str] = None            # dense / sparse
    rrf_score: Optional[float] = None
    rerank_score: Optional[float] = None


class KanoonCase(_Base):
    title: str = ""
    citation: str = ""
    court: str = ""
    date: str = ""
    snippet: str = ""
    url: str = ""
    tid: str = ""
    source: str = "Indian Kanoon (Discovery only — verify before citing)"

    @field_validator("*", mode="before")
    @classmethod
    def _stringify(cls, v):
        return "" if v is None else str(v)


SourceStatus = Literal["ok", "not_configured", "auth_failed", "unavailable", "error", "skipped"]


class CaseDocExcerpt(BaseModel):
    """A passage of one of the case's uploaded files (client evidence, not law)."""
    model_config = ConfigDict(extra="ignore")

    ref: str                                  # "FIR.pdf, p.2"
    file_id: str = ""
    page_no: int = 0
    text: str


class ResearchOutput(_Base):
    tokens_used: Optional[int] = None
    law_match: Literal["found", "weak", "none"] = "found"    # did the search find law on this question?
    library_acts: List[str] = Field(default_factory=list)    # Acts expected by the orchestrator that the corpus holds
    research_results: List[RetrievedDoc] = Field(default_factory=list)
    kanoon_cases: List[KanoonCase] = Field(default_factory=list)
    ipc_sections: List[RetrievedDoc] = Field(default_factory=list)
    cited_sections: List[RetrievedDoc] = Field(default_factory=list)     # exact text of user-cited provisions
    unresolved_provisions: List[str] = Field(default_factory=list)       # cited but not in the corpus
    referenced_sections: List[RetrievedDoc] = Field(default_factory=list)  # sections those provisions refer to
    whole_sections: List[RetrievedDoc] = Field(default_factory=list)  # text of retrieved sections held in several chunks
    source_status: Dict[str, SourceStatus] = Field(default_factory=dict)
    case_documents: List[CaseDocExcerpt] = Field(default_factory=list)  # passages of the case's files
    document_warnings: List[Dict[str, str]] = Field(default_factory=list)  # sentences addressed to an AI, removed
    premise_notes: List[Dict[str, str]] = Field(default_factory=list)  # named provisions the question calls something else


# ─── Analysis ─────────────────────────────────────────────────────────────────

def _to_str_list(v) -> List[str]:
    if v is None:
        return []
    if isinstance(v, str):
        v = [v]
    return [str(x).strip() for x in v if x is not None and str(x).strip()]


class AnalysisLLMOutput(BaseModel):
    """Structured analysis from the LLM. No verdict fields by design (CLAUDE.md)."""
    model_config = ConfigDict(extra="ignore")

    question_type: Literal["law", "matter"] = "matter"   # "law": a general question, no client's matter behind it
    working: List[str] = Field(default_factory=list)      # steps of a calculation (share, amount, date)
    answer: str = ""                                      # the direct answer, shown first
    summary: str = ""                                     # only when a reply has no answer
    applicable_law: List[str] = Field(default_factory=list)
    action_plan: List[str] = Field(default_factory=list)
    evidence_needed: List[str] = Field(default_factory=list)
    missing_facts: List[str] = Field(default_factory=list)
    uncertainties: List[str] = Field(default_factory=list)
    questions_for_lawyer: List[str] = Field(default_factory=list)
    timeline: str = ""
    costs: str = ""
    unlawful_request: str = ""                            # what was asked that cannot lawfully be done

    @field_validator("question_type", mode="before")
    @classmethod
    def _type(cls, v):
        return _coerce_choice(v, ("law", "matter"), "matter")

    @model_validator(mode="after")
    def _has_text(self):
        if not self.answer and not self.summary:
            raise ValueError("neither answer nor summary")
        return self

    @field_validator("working", "applicable_law", "action_plan", "evidence_needed", "missing_facts",
                     "uncertainties", "questions_for_lawyer", mode="before")
    @classmethod
    def _lists(cls, v):
        # "1. Send the notice": the rendering numbers the steps itself
        return [re.sub(r"^\d{1,2}[.)]\s+(?=\D)", "", x) for x in _to_str_list(v)]

    @field_validator("answer", "summary", "timeline", "costs", mode="before")
    @classmethod
    def _strings(cls, v):
        if isinstance(v, list):
            v = " ".join(str(x) for x in v)
        return "" if v is None else str(v).strip()


class AnalysisDetail(_Base):
    analysis: str
    domain: Optional[str] = None
    cases_found: Optional[int] = None
    rag_results: Optional[int] = None
    error: Optional[str] = None
    question_type: Optional[str] = None
    working: List[str] = Field(default_factory=list)
    answer: Optional[str] = None
    summary: Optional[str] = None
    applicable_law: List[str] = Field(default_factory=list)
    action_plan: List[str] = Field(default_factory=list)
    evidence_needed: List[str] = Field(default_factory=list)
    missing_facts: List[str] = Field(default_factory=list)
    uncertainties: List[str] = Field(default_factory=list)
    questions_for_lawyer: List[str] = Field(default_factory=list)
    timeline: Optional[str] = None
    costs: Optional[str] = None
    unlawful_request: Optional[str] = None


class AnalysisOutput(_Base):
    tokens_used: Optional[int] = None
    case_analysis: AnalysisDetail
    next_steps: List[str] = Field(default_factory=list)
    final_response: str
    analysis_unverified_citations: List[str] = Field(default_factory=list)


# ─── Drafting ─────────────────────────────────────────────────────────────────

_EMPTY_MARKERS = {"", "null", "none", "n/a", "na", "unknown", "not provided", "not mentioned"}


class DraftFields(BaseModel):
    """Facts extracted from the query by the LLM. None = not stated (never guessed)."""
    model_config = ConfigDict(extra="ignore")

    document_type: DocumentType = "legal_notice"
    document_title: str = ""
    client_name: Optional[str] = None
    client_address: Optional[str] = None
    client_phone: Optional[str] = None
    opposite_party_name: Optional[str] = None
    opposite_party_address: Optional[str] = None
    authority_name: Optional[str] = None       # police station / PIO dept / forum / court
    authority_address: Optional[str] = None
    subject: Optional[str] = None
    facts: Optional[str] = None
    relief_sought: Optional[str] = None
    amount: Optional[str] = None
    incident_date: Optional[str] = None
    incident_location: Optional[str] = None

    @field_validator("document_type", mode="before")
    @classmethod
    def _doc_type(cls, v):
        return _coerce_choice(v, get_args(DocumentType), "other")

    @field_validator("*", mode="before")
    @classmethod
    def _blank_to_none(cls, v, info):
        if info.field_name in ("document_type", "document_title"):
            return v if v is not None else ""
        if v is None:
            return None
        v = str(v).strip()
        return None if v.lower() in _EMPTY_MARKERS else v


class DraftLLMOutput(BaseModel):
    model_config = ConfigDict(extra="ignore")
    english: str = Field(min_length=20)
    hindi: str = Field(min_length=20)


class RevisionLLMOutput(BaseModel):
    """The draft with the asked changes made, and what was (not) done."""
    model_config = ConfigDict(extra="ignore")
    english: str = Field(min_length=20)
    hindi: str = Field(min_length=20)
    changes: List[str] = Field(default_factory=list)
    not_done: List[str] = Field(default_factory=list)

    @field_validator("changes", "not_done", mode="before")
    @classmethod
    def _lists(cls, v):
        return _to_str_list(v)[:10]


class RevisionOutput(_Base):
    """A revision request: the changed draft, or only a note when it could not be changed."""
    tokens_used: Optional[int] = None
    final_response: str
    draft_document: Optional[str] = None
    document_type: Optional[DocumentType] = None
    document_hindi: Optional[str] = None
    document_english: Optional[str] = None
    draft_missing_fields: Optional[List[str]] = None
    draft_unverified_citations: Optional[List[str]] = None
    draft_method: Optional[Literal["llm_revision"]] = None
    cited_sections: Optional[List[RetrievedDoc]] = None
    unresolved_provisions: Optional[List[str]] = None


class DraftingOutput(_Base):
    tokens_used: Optional[int] = None
    draft_document: str
    document_type: DocumentType
    document_hindi: str
    document_english: str
    draft_missing_fields: List[str] = Field(default_factory=list)
    draft_unverified_citations: List[str] = Field(default_factory=list)
    draft_method: Literal["llm", "template_fallback"]


# ─── Referral ─────────────────────────────────────────────────────────────────

class DlsaOffice(_Base):
    name: str
    district: str = ""
    state: str = ""
    secretary: str = ""
    phone: str = ""
    as_of: str = ""                 # date the contact was collected
    source_url: str = ""
    verified_by_human: bool = False
    helpline: str = "15100"
    for_district: str = ""          # district asked about, when it has no DLSA of its own
    basis_url: str = ""             # official document showing which DLSA serves it


class ReferralOutput(_Base):
    dlsa_offices: List[DlsaOffice] = Field(default_factory=list)
    lawyer_referrals: List[Dict[str, Any]] = Field(default_factory=list)
    final_response: str


# ─── Verification ─────────────────────────────────────────────────────────────

class VerificationOutput(_Base):
    confidence_score: float = Field(ge=0.0, le=1.0)
    hallucination_detected: bool
    human_approval_needed: bool
    approval_status: Literal["not_required", "pending"]
    verified_sources: List[str] = Field(default_factory=list)
    source_details: List[Dict[str, Any]] = Field(default_factory=list)   # utils.sources.source_detail
    final_response: str
    urgent_alert: Optional[str] = None      # set only when rebuilt in the answer's language


# ─── Human approval ───────────────────────────────────────────────────────────

class ApprovalDecision(_Base):
    """Reviewer input used to resume an interrupted run."""
    decision: Literal["approved", "rejected"]
    reviewer_id: str = Field(min_length=1)
    notes: str = ""
    edited_response: Optional[str] = None   # approved only: reviewer's corrected text
    # approved only: the draft with its blanks filled (by the requester and/or reviewer)
    edited_document_english: Optional[str] = None
    edited_document_hindi: Optional[str] = None

    @model_validator(mode="after")
    def _edit_only_on_approve(self):
        edits = (self.edited_response, self.edited_document_english, self.edited_document_hindi)
        if any(e is not None for e in edits) and self.decision != "approved":
            raise ValueError("edits are only allowed when approving")
        if self.decision == "rejected" and not self.notes.strip():
            raise ValueError("notes are required when rejecting")
        return self


class ApprovalRecord(_Base):
    reviewer_id: str
    notes: str = ""
    decided_at: str              # ISO-8601 UTC
    edited: bool = False
    edited_document: bool = False   # approved draft differs from the generated one (blanks filled / edited)


class HumanApprovalOutput(_Base):
    approval_status: Literal["approved", "rejected"]
    approval: ApprovalRecord
    final_response: Optional[str] = None    # set only when reviewer edited
    document_english: Optional[str] = None  # set only when the approved draft was edited
    document_hindi: Optional[str] = None
