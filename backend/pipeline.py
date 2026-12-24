from langgraph.graph import END, START, StateGraph
from backend.state import NyayMitraState, initial_state
from backend.agents.guardian import guardian_agent
from backend.agents.facts import facts_agent
from backend.agents.orchestrator import orchestrator_agent
from backend.agents.conversation import conversation_agent, support_agent
from backend.agents.overview import overview_agent
from backend.agents.research import research_agent
from backend.agents.drafting import drafting_agent
from backend.agents.analysis import analysis_agent
from backend.agents.verification import verification_agent
from backend.agents.referral import referral_agent
from backend.agents.schemas import (
    ApprovalDecision, ApprovalRecord, HumanApprovalOutput, to_state
)
from langgraph.checkpoint.memory import InMemorySaver
from backend.config import CHECKPOINTER, DATABASE_URL
from langgraph.types import Command, interrupt
from datetime import datetime, timezone
from typing import Literal, Optional
import asyncio
import logging
import re
import uuid

logger = logging.getLogger("nyaymitra.pipeline")


def _wants(state: NyayMitraState, action: str) -> bool:
    return action in (state.get("requested_actions") or ["research"])


def route_after_orchestrator(state: NyayMitraState) -> Literal[
        "research", "referral_only", "overview", "conversation", "revise", "support"]:
    # The person writing may harm themselves: a support reply with the helpline, nothing else (lawyer test K5)
    if state.get("emergency_type") == "self_harm" and state.get("writer_at_risk"):
        return "support"
    # Research + analysis are skipped only when referral is the sole request
    actions = set(state.get("requested_actions") or ["research"])
    if actions == {"referral"}:
        return "referral_only"
    # A recap of the matter needs no law; an emergency still gets the full answer with its alert
    if actions == {"case_summary"} and not state.get("is_emergency"):
        return "overview"
    if actions == {"conversation"} and not state.get("is_emergency"):
        return "conversation"
    # Changing a draft needs the draft, not a new search; verification still adds the alert
    if actions == {"revise_draft"}:
        return "revise"
    return "research"


def route_after_analysis(state: NyayMitraState) -> Literal["drafting", "referral", "verification"]:
    # asked to help with something unlawful (lawyer test K8: a threatening notice was drafted): no document
    unlawful = bool(((state.get("case_analysis") or {}).get("unlawful_request") or "").strip())
    if (_wants(state, "drafting") or _wants(state, "revise_draft")) and not unlawful:
        return "drafting"
    if _wants(state, "referral"):
        return "referral"
    return "verification"


def route_after_drafting(state: NyayMitraState) -> Literal["referral", "verification"]:
    if _wants(state, "referral"):
        return "referral"
    return "verification"


def route_after_verification(state: NyayMitraState) -> Literal["end", "human_approval"]:
    if state.get("human_approval_needed", False):
        return "human_approval"
    return "end"


def human_approval_node(state: NyayMitraState) -> dict:
    """
    Pause the run until a reviewer decides (LangGraph interrupt).
    Everything before interrupt() re-runs on resume, so keep it side-effect free.
    """
    raw = interrupt({
        "type": "approval_request",
        "final_response": state.get("final_response", ""),
        "draft_document": state.get("draft_document", ""),
        "document_type": state.get("document_type", ""),
        "draft_missing_fields": state.get("draft_missing_fields", []),
        "draft_unverified_citations": state.get("draft_unverified_citations", []),
        "confidence_score": state.get("confidence_score", 0.0),
        "hallucination_detected": state.get("hallucination_detected", False),
        "verified_sources": state.get("verified_sources", []),
    })
    decision = ApprovalDecision.model_validate(raw)
    edited = decision.edited_response is not None
    new_en = decision.edited_document_english
    new_hi = decision.edited_document_hindi
    en_changed = new_en is not None and new_en != state.get("document_english")
    hi_changed = new_hi is not None and new_hi != state.get("document_hindi")
    return to_state(HumanApprovalOutput(
        approval_status=decision.decision,
        approval=ApprovalRecord(
            reviewer_id=decision.reviewer_id,
            notes=decision.notes,
            decided_at=datetime.now(timezone.utc).isoformat(),
            edited=edited,
            edited_document=en_changed or hi_changed,
        ),
        final_response=decision.edited_response if edited else None,
        document_english=new_en if en_changed else None,
        document_hindi=new_hi if hi_changed else None,
    ))


def dispatch_node(state: NyayMitraState) -> dict:
    """Join point after the parallel guardian + orchestrator; routing happens on its edges."""
    return {}


def _psycopg_url(url: str) -> str:
    """SQLAlchemy URL ("postgresql+psycopg2://...") -> libpq URL for psycopg 3."""
    return re.sub(r"^postgres(?:ql)?(\+\w+)?://", "postgresql://", url)


def get_checkpointer(kind: str = CHECKPOINTER):
    """
    Checkpointer holding run state; it matters for runs paused at human approval.
    - "postgres": durable PostgresSaver on DATABASE_URL (pending reviews survive restarts
      and are shared by workers). Tables are created by setup_checkpointer() at startup.
      The pool connects lazily, so an unreachable database fails requests (and /ready),
      not the import.
    - "memory": InMemorySaver, lost on restart (development, tests).
    Only runs awaiting or given review are kept: other runs are deleted when they finish
    (forget_run), because the state holds the client's question and facts.
    """
    if kind == "postgres":
        from langgraph.checkpoint.postgres import PostgresSaver
        from psycopg.rows import dict_row
        from psycopg_pool import ConnectionPool
        pool = ConnectionPool(
            _psycopg_url(DATABASE_URL), min_size=1, max_size=10, timeout=10, open=True,
            kwargs={"autocommit": True, "prepare_threshold": 0, "row_factory": dict_row},
        )
        return PostgresSaver(pool)
    if kind != "memory":
        raise ValueError(f"CHECKPOINTER must be 'postgres' or 'memory', not {kind!r}")
    return InMemorySaver()


def setup_checkpointer() -> None:
    """Create / migrate the checkpoint tables (idempotent). No-op for the in-memory saver."""
    saver = nyaymitra_graph.checkpointer
    if hasattr(saver, "setup"):
        saver.setup()


def checkpointer_status() -> dict:
    """Readiness of the checkpointer: {"ok", "kind"}; Postgres is pinged with its tables."""
    saver = nyaymitra_graph.checkpointer
    if not hasattr(saver, "setup"):
        return {"ok": True, "kind": "memory"}
    try:
        with saver.conn.connection(timeout=3) as conn:
            conn.execute("SELECT 1 FROM checkpoint_migrations LIMIT 1")
        return {"ok": True, "kind": "postgres"}
    except Exception as e:
        return {"ok": False, "kind": "postgres", "error": type(e).__name__}


async def forget_run(run_id: str) -> None:
    """Delete a run's state (client text) from the checkpointer; never raises."""
    try:
        await asyncio.to_thread(nyaymitra_graph.checkpointer.delete_thread, run_id)
    except Exception as e:
        logger.warning("Could not delete run state %s: %s", run_id, type(e).__name__)


def build_graph(checkpointer=None):
    workflow = StateGraph(NyayMitraState)

    # Add all nodes
    workflow.add_node("guardian", guardian_agent)
    workflow.add_node("orchestrator", orchestrator_agent)
    workflow.add_node("facts", facts_agent)
    workflow.add_node("overview", overview_agent)
    workflow.add_node("conversation", conversation_agent)
    workflow.add_node("support", support_agent)
    workflow.add_node("research", research_agent)
    workflow.add_node("analysis", analysis_agent)
    workflow.add_node("drafting", drafting_agent)
    workflow.add_node("verification", verification_agent)
    workflow.add_node("referral", referral_agent)
    workflow.add_node("human_approval", human_approval_node)
    workflow.add_node("dispatch", dispatch_node)

    # Guardian (urgency), orchestrator (classification) and facts (case facts
    # sheet) are independent LLM calls: run them in parallel, join at dispatch.
    # The orchestrator reads the sheet as it was before this message.
    workflow.add_edge(START, "guardian")
    workflow.add_edge(START, "orchestrator")
    workflow.add_edge(START, "facts")
    workflow.add_edge(["guardian", "orchestrator", "facts"], "dispatch")

    # Dispatch → research or referral only
    workflow.add_conditional_edges(
        "dispatch",
        route_after_orchestrator,
        {
            "research": "research",
            "referral_only": "referral",
            "overview": "overview",
            "conversation": "conversation",
            "revise": "drafting",
            "support": "support",
        }
    )
    workflow.add_edge("overview", END)
    workflow.add_edge("support", END)
    # Reviewed only when a reworked answer names something the chat did not contain
    workflow.add_conditional_edges("conversation", route_after_verification,
                                   {"end": END, "human_approval": "human_approval"})

    # Research → analysis (always)
    workflow.add_edge("research", "analysis")

    # Analysis → drafting / referral / verification
    workflow.add_conditional_edges(
        "analysis",
        route_after_analysis,
        {
            "drafting": "drafting",
            "referral": "referral",
            "verification": "verification"
        }
    )

    # Drafting → referral / verification
    workflow.add_conditional_edges(
        "drafting",
        route_after_drafting,
        {
            "referral": "referral",
            "verification": "verification"
        }
    )

    # Referral → verification
    workflow.add_edge("referral", "verification")

    # Verification → end or human approval
    workflow.add_conditional_edges(
        "verification",
        route_after_verification,
        {
            "end": END,
            "human_approval": "human_approval"
        }
    )

    # Human approval → end
    workflow.add_edge("human_approval", END)

    return workflow.compile(checkpointer=checkpointer)


# Compile the graph
nyaymitra_graph = build_graph(checkpointer=get_checkpointer())


def _config(run_id: str) -> dict:
    return {"configurable": {"thread_id": run_id}}


async def _snapshot_result(run_id: str) -> dict:
    snap = await asyncio.to_thread(nyaymitra_graph.get_state, _config(run_id))
    return _result_of(snap, run_id)


def _result_of(snap, run_id: str) -> dict:
    result = dict(snap.values)
    result["run_id"] = run_id
    if "human_approval" in (snap.next or ()):
        result["approval_status"] = "pending"
    return result


async def run_pipeline(
    query: str,
    session_id: str,
    user_id: str,
    conversation_history: list = None,
    run_id: Optional[str] = None,
    jurisdiction: str = "IN",
    case_facts: Optional[dict] = None,
    case_id: Optional[str] = None,
    drafts: Optional[list] = None,
    earlier_questions: Optional[list] = None,
) -> dict:
    """Run the graph. If approval is needed, returns with approval_status='pending'."""
    run_id = run_id or str(uuid.uuid4())
    state = initial_state(
        user_query=query,
        session_id=session_id,
        user_id=user_id,
        conversation_history=conversation_history or [],
        jurisdiction=jurisdiction,
        case_facts=case_facts or {},
        case_id=case_id or "",
        previous_draft=(drafts or [{}])[0],
        drafts=drafts or [],
        earlier_questions=earlier_questions or [],
    )
    # Sync invoke in a worker thread: agents are sync (would block the event
    # loop) and interrupt() needs contextvars that ainvoke loses on Python 3.10
    await asyncio.to_thread(nyaymitra_graph.invoke, state, _config(run_id))
    result = await _snapshot_result(run_id)
    if result.get("approval_status") != "pending":
        await forget_run(run_id)          # data minimisation: only reviewed runs keep state
    return result


async def get_run(run_id: str) -> Optional[dict]:
    """Current state of a run, or None if unknown."""
    snap = await asyncio.to_thread(nyaymitra_graph.get_state, _config(run_id))
    if not snap.values:
        return None
    return _result_of(snap, run_id)          # one read of the run state, not two


# Human-readable stage for progress UIs, keyed by the node about to run.
STAGES = {
    "guardian": "screening", "orchestrator": "classifying", "facts": "classifying", "dispatch": "classifying",
    "research": "researching", "overview": "analysing",
    "conversation": "analysing", "support": "analysing", "analysis": "analysing", "drafting": "drafting",
    "referral": "finding_legal_aid", "verification": "verifying", "human_approval": "awaiting_approval",
}


async def run_progress(run_id: str) -> Optional[dict]:
    """
    Lightweight progress for polling while a run executes. None if unknown.
    status: running | awaiting_approval | completed
    """
    snap = await asyncio.to_thread(nyaymitra_graph.get_state, _config(run_id))
    if not snap.values:
        return None
    nxt = list(snap.next or ())
    if not nxt:
        status, stage = "completed", "completed"
    elif nxt == ["human_approval"] and snap.tasks and any(t.interrupts for t in snap.tasks):
        status, stage = "awaiting_approval", "awaiting_approval"
    else:
        status, stage = "running", STAGES.get(nxt[0], nxt[0])
    return {"run_id": run_id, "status": status, "stage": stage, "next": nxt,
            "user_id": snap.values.get("user_id")}


async def resume_pipeline(run_id: str, decision: dict) -> dict:
    """
    Resume a paused run with a reviewer decision.
    Raises KeyError if run is unknown, ValueError if it isn't awaiting approval
    or the decision is invalid (validated before resuming, so a bad decision
    doesn't consume the interrupt).
    """
    current = await get_run(run_id)
    if current is None:
        raise KeyError(run_id)
    if current.get("approval_status") != "pending":
        raise ValueError(f"run is not awaiting approval (status: {current.get('approval_status')})")
    validated = ApprovalDecision.model_validate(decision)
    await asyncio.to_thread(
        nyaymitra_graph.invoke, Command(resume=validated.model_dump()), _config(run_id)
    )
    return await _snapshot_result(run_id)
