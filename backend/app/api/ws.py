import asyncio
import logging
import struct
from collections.abc import Callable
from time import perf_counter
from typing import Any, Literal
from uuid import UUID

import numpy as np
from fastapi import APIRouter, HTTPException, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy.exc import SQLAlchemyError

from app.assistant.runner import open_conversation, run_turn
from app.core.config import settings
from app.core.security import SESSION_COOKIE, authenticated_user
from app.db.base import AsyncSessionFactory
from app.db.models.enums import ChatMode
from app.services.voice.asr import transcribe_pcm_chunk
from app.services.voice.tts import get_piper_voice, synthesize_text_to_pcm

router = APIRouter(prefix="/ws", tags=["Voice"])
logger = logging.getLogger(__name__)

RATE = 16_000
MAX_BYTES = RATE * 2 * 15
SILENCE_BYTES = RATE * 2 * 3 // 5
MIN_VOICED_BYTES = RATE * 2 // 5
PREROLL_BYTES = RATE * 2 * 3 // 20
TRAILING_BYTES = RATE * 2 // 10
MAX_CONNECTIONS = 5
_connections = asyncio.BoundedSemaphore(MAX_CONNECTIONS)
_compute = asyncio.BoundedSemaphore(1)


async def speech_compute[T](fn: Callable[[], T]) -> T:
    async with asyncio.timeout(20):
        await _compute.acquire()
        job = asyncio.create_task(asyncio.to_thread(fn))

        def release(task: asyncio.Task[T]) -> None:
            _compute.release()
            if not task.cancelled():
                task.exception()

        job.add_done_callback(release)
        return await asyncio.shield(job)


class AudioBuffer:
    def __init__(self) -> None:
        self.data = bytearray()
        self.preroll = bytearray()
        self.voiced = 0
        self.silence = 0

    def receive(self, pcm: bytes) -> bytes | None:
        if not 0 < len(pcm) <= 8192 or len(pcm) % 2:
            return None
        samples = np.frombuffer(pcm, dtype="<i2").astype(np.float32)
        rms = float(np.sqrt(np.mean(samples**2)))
        if rms >= 450:
            if self.voiced == 0:
                self.data.extend(self.preroll)
                self.preroll.clear()
            self.voiced += len(pcm)
            self.silence = 0
        elif self.voiced:
            self.silence += len(pcm)
        else:
            self.preroll.extend(pcm)
            del self.preroll[:-PREROLL_BYTES]
            return None
        self.data.extend(pcm)
        if self.silence < SILENCE_BYTES and len(self.data) < MAX_BYTES:
            return None
        result = (
            bytes(self.data[: len(self.data) - max(0, self.silence - TRAILING_BYTES)])
            if self.voiced >= MIN_VOICED_BYTES
            else None
        )
        self.data.clear()
        self.voiced = self.silence = 0
        return result


class Control(BaseModel):
    model_config = ConfigDict(extra="forbid")
    type: Literal[
        "end_session",
        "playback_complete",
        "interrupt",
        "free_input",
        "option_response",
        "permission_response",
    ]
    turn_id: int = Field(ge=0, le=2**32 - 1)
    text: str = Field(default="", max_length=500)
    selected: str = Field(default="", max_length=500)
    confirmation_id: UUID | None = None
    approved: bool | None = None


@router.websocket("/voice")
async def voice(websocket: WebSocket) -> None:
    if websocket.headers.get("origin") not in settings.parsed_origins:
        await websocket.close(code=1008)
        return
    token = websocket.cookies.get(SESSION_COOKIE)
    try:
        raw_id = websocket.query_params.get("session_id")
        requested = UUID(raw_id) if raw_id else None
        async with AsyncSessionFactory.begin() as db:
            user = await authenticated_user(db, token)
            if user is None:
                raise HTTPException(401)
            user_id = user.id
            session_id = await open_conversation(db, user_id, requested, ChatMode.voice)
    except (ValueError, HTTPException):
        await websocket.close(code=1008)
        return

    if _connections.locked():
        await websocket.close(code=1013)
        return
    await _connections.acquire()
    active: asyncio.Task[None] | None = None
    audio = AudioBuffer()
    phase = "listening"
    turn_id = 0

    async def emit(event: dict[str, Any], current: int) -> None:
        if current == turn_id:
            await websocket.send_json(event | {"turn_id": current})

    async def next_listen(event: str) -> None:
        nonlocal phase, audio
        phase = "listening"
        audio = AudioBuffer()
        await emit({"type": event}, turn_id)

    async def speak(message: str, current: int) -> None:
        nonlocal phase

        def render() -> tuple[bytes, int]:
            rate = get_piper_voice().config.sample_rate
            return synthesize_text_to_pcm(message[:900]), rate

        pcm, rate = await speech_compute(render)
        await emit({"type": "audio_format", "sample_rate": rate}, current)
        header = struct.pack("<I", current)
        for offset in range(0, len(pcm), 32768):
            if current != turn_id:
                return
            await websocket.send_bytes(header + pcm[offset : offset + 32768])
        phase = "playing"
        await emit({"type": "playback_ended"}, current)

    async def turn(
        current: int,
        *,
        pcm: bytes | None = None,
        message: str = "",
        confirmation_id: UUID | None = None,
        approved: bool | None = None,
    ) -> None:
        try:
            if pcm is not None:
                started = perf_counter()
                await emit({"type": "status", "status": "transcribing"}, current)
                message = (await speech_compute(lambda: transcribe_pcm_chunk(pcm)))[
                    :500
                ].strip()
                await emit(
                    {
                        "type": "partial_transcript",
                        "text": message,
                        "timing": perf_counter() - started,
                    },
                    current,
                )
                if not message:
                    fallback = "I did not catch that. Try again."
                    await emit({"type": "response", "text": fallback}, current)
                    await speak(fallback, current)
                    return
            await emit({"type": "status", "status": "thinking"}, current)
            result = await run_turn(
                session_id, user_id, token, message, confirmation_id, approved
            )
            await emit(result.event(), current)
            await speak(result.text, current)
        except HTTPException as exc:
            if exc.status_code == 401:
                await emit(
                    {
                        "type": "voice_error",
                        "text": "Your session expired. Sign in again.",
                    },
                    current,
                )
                await websocket.close(code=1008)
            else:
                await emit({"type": "response", "text": str(exc.detail)}, current)
                await next_listen("listening")
        except (
            TimeoutError,
            OSError,
            ValueError,
            RuntimeError,
            SQLAlchemyError,
        ) as exc:
            logger.warning("voice_turn_failed type=%s", type(exc).__name__)
            await emit(
                {
                    "type": "voice_error",
                    "text": "Speech processing is unavailable. Continue in Text Mode.",
                },
                current,
            )
            await websocket.close(code=1011)

    try:
        await websocket.accept()
        await emit({"type": "session_started", "session_id": str(session_id)}, turn_id)
        if not settings.voice_assets_present:
            await emit(
                {"type": "voice_error", "text": "Local speech models are unavailable."},
                turn_id,
            )
            await websocket.close(code=1011)
            return
        await next_listen("listening")
        async with asyncio.timeout(1800):
            while True:
                frame = await websocket.receive()
                if frame["type"] == "websocket.disconnect":
                    break
                binary = frame.get("bytes")
                if binary is not None:
                    if (
                        phase == "listening"
                        and 4 < len(binary) <= 8196
                        and struct.unpack_from("<I", binary)[0] == turn_id
                    ):
                        pcm = audio.receive(binary[4:])
                        if pcm:
                            phase = "processing"
                            turn_id += 1
                            active = asyncio.create_task(turn(turn_id, pcm=pcm))
                    continue
                raw = frame.get("text")
                if not raw or len(raw) > 4096:
                    continue
                try:
                    control = Control.model_validate_json(raw)
                except ValidationError:
                    continue
                if control.type == "end_session":
                    break
                if control.turn_id != turn_id:
                    continue
                if control.type == "playback_complete" and phase == "playing":
                    await next_listen("listening")
                elif control.type == "interrupt":
                    turn_id += 1
                    if active and not active.done():
                        active.cancel()
                        await asyncio.gather(active, return_exceptions=True)
                    await next_listen("stop_playback")
                elif (
                    control.type
                    in {"free_input", "option_response", "permission_response"}
                    and phase == "listening"
                ):
                    message = (control.text or control.selected).strip()
                    if control.type == "permission_response":
                        if control.confirmation_id is None or control.approved is None:
                            continue
                        message = "Confirm" if control.approved else "Cancel"
                    if message:
                        phase = "processing"
                        turn_id += 1
                        active = asyncio.create_task(
                            turn(
                                turn_id,
                                message=message,
                                confirmation_id=control.confirmation_id,
                                approved=control.approved,
                            )
                        )
    except (TimeoutError, WebSocketDisconnect):
        pass
    finally:
        if active is not None:
            # A thread already inside ASR/TTS keeps its compute slot until it exits.
            if not active.done():
                active.cancel()
            await asyncio.gather(active, return_exceptions=True)
        _connections.release()
