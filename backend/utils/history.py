"""
Reading the conversation kept in the session (backend/main.py `_save_session`).

Stored answers carry what the screen shows around them (disclaimer, sources). Agents that look back at
the chat need the answer itself, so it is cut out here in one place.
"""
from typing import List

# Written by verification_agent after the answer text
_AFTER_ANSWER = ("\n\n⚠️ Disclaimer:", "\n\n⚠️ अस्वीकरण:", "\n\n📚 Sources:")


def answer_body(text: str) -> str:
    """A stored answer without the disclaimer and the sources list."""
    text = text or ""
    cut = min([i for i in (text.find(m) for m in _AFTER_ANSWER) if i >= 0], default=len(text))
    return text[:cut].strip()


def user_messages(history: List[dict]) -> List[str]:
    return [m.get("content", "") for m in history or [] if m.get("role") == "user"]


def answers(history: List[dict]) -> List[str]:
    return [answer_body(m.get("content", "")) for m in history or [] if m.get("role") == "assistant"]


def recent_context(history: List[dict], messages: int = 4, chars: int = 300) -> str:
    """The last messages, each shortened, for prompts that only need to know what "it" refers to."""
    lines = []
    for m in (history or [])[-messages:]:
        text = answer_body(m.get("content", "")) if m.get("role") == "assistant" else m.get("content", "")
        lines.append(f"{str(m.get('role', '')).upper()}: {' '.join(text.split())[:chars]}")
    return "\n".join(lines)
