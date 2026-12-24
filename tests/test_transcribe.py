"""
Speak instead of typing: POST /api/transcribe (OpenAI transcription, 2026-12-24). Free tests: the OpenAI
client is a fake. The audio is never stored or logged; tokens count against the firm's daily budget.
"""
import logging
from types import SimpleNamespace

import pytest

from backend import config, llm
from backend.api import transcribe
from backend.database.models import QueryLog
from backend.utils.usage import TRANSCRIBE
from tests.test_approval_api import client  # noqa: F401  (fixture)

AUDIO = b"\x1aE\xdf\xa3 fake webm audio"


def fake_openai(monkeypatch, text="My client's cheque bounced under Section 138", fail=False, seen=None):
    class Transcriptions:
        def create(self, **kw):
            if seen is not None:
                seen.append(kw)
            if fail:
                raise RuntimeError("upstream down")
            return SimpleNamespace(text=text, usage=SimpleNamespace(type="tokens", input_tokens=40, output_tokens=12,
                                                                    total_tokens=52))

    class FakeOpenAI:
        def __init__(self, **kw):
            self.audio = SimpleNamespace(transcriptions=Transcriptions())

    llm.reset_clients()
    monkeypatch.setattr(transcribe, "OpenAI", FakeOpenAI)


def post(client, who="associate", body=AUDIO, ctype="audio/webm;codecs=opus", language=""):
    q = f"?language={language}" if language else ""
    return client.post(f"/api/transcribe{q}", content=body,
                       headers={**client.headers_for(who), "Content-Type": ctype})


def test_audio_becomes_text_and_counts_against_the_budget(client, monkeypatch, caplog):
    seen = []
    fake_openai(monkeypatch, text="  My client's cheque\n bounced under Section 138 ", seen=seen)
    caplog.set_level(logging.DEBUG)
    r = post(client, language="en")
    assert r.status_code == 200 and r.json() == {"text": "My client's cheque bounced under Section 138"}
    call = seen[0]
    assert call["model"] == config.TRANSCRIBE_MODEL and call["language"] == "en"
    assert call["file"] == ("speech.webm", AUDIO, "audio/webm")
    assert "Section 138" in call["prompt"]                            # legal spelling hint
    db = client.Session()
    rows = db.query(QueryLog).filter(QueryLog.legal_domain == TRANSCRIBE).all()
    assert [(r.tokens_used, r.query, r.case_id) for r in rows] == [(52, None, None)]   # no text kept
    db.close()
    assert "cheque" not in caplog.text                                 # neither audio nor text in the logs


def test_auto_language_sends_none(client, monkeypatch):
    seen = []
    fake_openai(monkeypatch, seen=seen)
    assert post(client).status_code == 200
    assert "language" not in seen[0]


def test_needs_sign_in_audio_type_and_size(client, monkeypatch):
    fake_openai(monkeypatch)
    assert client.post("/api/transcribe", content=AUDIO, headers={"Content-Type": "audio/webm"}).status_code == 401
    assert post(client, ctype="application/pdf").status_code == 415
    assert post(client, language="fr").status_code == 422
    assert post(client, body=b"").status_code == 422
    monkeypatch.setattr(config, "MAX_AUDIO_MB", 1)
    assert post(client, body=b"x" * (1024 * 1024 + 1)).status_code == 413


def test_provider_failure_is_a_clear_502_and_nothing_is_counted(client, monkeypatch):
    fake_openai(monkeypatch, fail=True)
    r = post(client)
    assert r.status_code == 502 and "type" in r.json()["detail"]
    db = client.Session()
    assert db.query(QueryLog).filter(QueryLog.legal_domain == TRANSCRIBE).count() == 0
    db.close()


def test_daily_budget_reached(client, monkeypatch):
    fake_openai(monkeypatch)
    monkeypatch.setattr(config, "DAILY_TOKEN_BUDGET", 50)
    db = client.Session()
    db.add(QueryLog(user_id=client.ids["associate"], legal_domain="general", tokens_used=60)); db.commit(); db.close()
    assert post(client).status_code == 429


def test_not_a_question_in_history():
    from backend.utils.usage import NOT_QUESTIONS
    assert TRANSCRIBE in NOT_QUESTIONS


def test_waiting_for_openai_does_not_block_other_requests():
    """One API worker serves everyone: the OpenAI call must not run on the event loop (speed audit 2026-12-24)."""
    import inspect
    src = inspect.getsource(transcribe.transcribe)
    assert "run_in_threadpool(lambda: client.audio.transcriptions.create" in src
    assert "await run_in_threadpool(tokens_used_today" in src and "await run_in_threadpool(record_tokens" in src
