"""
Speech to text for the question box (owner's choice 2026-12-24: the browser's own speech recognition was
too slow; OpenAI's transcription model with the key the app already has).

POST /api/transcribe?language=en|hi  — the recorded audio as the raw request body (Content-Type = its type,
as the browser's MediaRecorder gives it). Returns {"text": ...}. The audio is read into memory, sent to OpenAI
and dropped: it is never written to disk, stored or logged, and neither is the text. The words go into the
question box only; the advocate reads and corrects them and asks as usual. Tokens count against the firm's
daily budget as a non-question `query_logs` row (`TRANSCRIBE`).
"""
import logging

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from openai import OpenAI
from sqlalchemy.orm import Session

from backend import config
from backend.database.connection import get_db
from backend.database.models import User
from backend.llm import get_client
from backend.utils.rate_limit import limit_by_user
from backend.utils.usage import TRANSCRIBE, record_tokens, tokens_used_today

logger = logging.getLogger("nyaymitra.transcribe")
router = APIRouter(prefix="/api/transcribe", tags=["transcribe"])

# What MediaRecorder gives in Chrome/Edge (webm), Firefox (ogg) and Safari (mp4), plus plain files
AUDIO_TYPES = {"audio/webm": "webm", "audio/ogg": "ogg", "audio/mp4": "mp4", "audio/mpeg": "mp3",
               "audio/wav": "wav", "audio/x-wav": "wav", "audio/m4a": "m4a", "audio/x-m4a": "m4a"}
LANGUAGES = {"", "en", "hi"}
# Spelling of the words a lawyer is likely to say, so they come out as written in the law (a hint, not a list
# the text is checked against)
LEGAL_TERMS_PROMPT = ("An Indian advocate's legal question. It may name BNS, BNSS, BSA, IPC, CrPC, CPC, the NI Act, "
                      "Section 138, Order XXXIX Rule 1, Article 21, FIR, bail, anticipatory bail, a legal notice, "
                      "a vakalatnama, a High Court or the Supreme Court.")


async def _read_audio(request: Request) -> bytes:
    limit = config.MAX_AUDIO_MB * 1024 * 1024
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > limit:
        raise HTTPException(status_code=413, detail=f"Recording larger than {config.MAX_AUDIO_MB} MB: speak for a shorter time")
    body = bytearray()
    async for chunk in request.stream():
        body += chunk
        if len(body) > limit:
            raise HTTPException(status_code=413, detail=f"Recording larger than {config.MAX_AUDIO_MB} MB: speak for a shorter time")
    return bytes(body)


def _tokens(response) -> int:
    usage = getattr(response, "usage", None)
    if usage is None:
        return 0
    total = getattr(usage, "total_tokens", None)
    if total is not None:
        return int(total or 0)
    return int(getattr(usage, "input_tokens", 0) or 0) + int(getattr(usage, "output_tokens", 0) or 0)


@router.post("")
async def transcribe(
    request: Request,
    language: str = "",
    current_user: User = Depends(limit_by_user("transcribe", config.RATE_LIMIT_TRANSCRIBE_PER_MIN)),
    db: Session = Depends(get_db),
):
    media_type = (request.headers.get("content-type") or "").split(";")[0].strip().lower()
    ext = AUDIO_TYPES.get(media_type)
    if ext is None:
        raise HTTPException(status_code=415, detail="Unsupported audio type")
    if language not in LANGUAGES:
        raise HTTPException(status_code=422, detail="language must be en, hi or empty")
    # the database and OpenAI calls block: they run in the thread pool so the one API worker keeps serving
    # other requests (progress polls, the next phrase) meanwhile (speed audit 2026-12-24)
    if config.DAILY_TOKEN_BUDGET and await run_in_threadpool(tokens_used_today, db, current_user) >= config.DAILY_TOKEN_BUDGET:
        raise HTTPException(status_code=429, detail="Daily AI usage limit reached for your firm. "
                                                    "It resets at 00:00 UTC.")
    audio = await _read_audio(request)
    if not audio:
        raise HTTPException(status_code=422, detail="Empty recording")
    try:
        args = {"model": config.TRANSCRIBE_MODEL, "file": (f"speech.{ext}", audio, media_type),
                "prompt": LEGAL_TERMS_PROMPT, "response_format": "json"}
        if language:
            args["language"] = language
        client = get_client(OpenAI)
        response = await run_in_threadpool(lambda: client.audio.transcriptions.create(**args))
    except Exception as e:                       # the audio and its text are never logged
        logger.warning(f"Transcription failed: {type(e).__name__}")
        raise HTTPException(status_code=502, detail="Speech could not be turned into text. Try again, or type.")
    finally:
        del audio
    text = " ".join(str(getattr(response, "text", "") or "").split())
    await run_in_threadpool(record_tokens, db, current_user, TRANSCRIBE, _tokens(response), len(text))
    return {"text": text}
