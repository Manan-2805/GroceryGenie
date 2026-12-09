import asyncio
import logging
import struct
from collections.abc import Callable
from time import perf_counter
from typing import Any, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy.exc import SQLAlchemyError

from app.assistant.runner import open_conversation, run_turn
from app.core.config import settings
from app.core.security import SESSION_COOKIE, authenticated_user
from app.db.base import AsyncSessionFactory
from app.db.models.enums import ChatMode
from app.services.voice.asr import transcribe_pcm_chunk
from app.services.voice.tts import stream_pcm
from app.services.voice.vad import AudioBuffer

router = APIRouter(prefix="/ws", tags=["Voice"])
logger = logging.getLogger(__name__)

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
    if _connections.locked():
        await websocket.close(code=1013)
        return
    await _connections.acquire()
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
        _connections.release()
        await websocket.close(code=1008)
        return
    except BaseException:
        _connections.release()
        raise

    connection_id = uuid4()
    active: asyncio.Task[None] | None = None
    audio = AudioBuffer()
    phase = "listening"
    vad_cpu_s = 0.0
    turn_id = 0

    async def emit(event: dict[str, Any], current: int) -> None:
        if current == turn_id:
            await websocket.send_json(event | {"turn_id": current})

    async def next_listen(event: str) -> None:
        nonlocal phase, audio, vad_cpu_s
        phase = "listening"
        vad_cpu_s = 0.0
        audio = AudioBuffer()
        await emit({"type": event}, turn_id)

    async def speak(message: str, current: int) -> None:
        nonlocal phase

        started = perf_counter()
        first_audio_ms = None
        samples_sent = 0
        rate = None
        played_from = started
        header = struct.pack("<I", current)
        chunks = stream_pcm(message[:900])
        # Pull one Piper sentence at a time. The next native call is never queued
        # while this client is backpressured, and interruption prevents another call.
        async with asyncio.timeout(70):
            while current == turn_id:
                chunk = await speech_compute(lambda: next(chunks, None))
                if chunk is None:
                    break
                sample_rate, pcm = chunk
                if rate is None:
                    rate = sample_rate
                    await emit({"type": "audio_format", "sample_rate": rate}, current)
                    played_from = perf_counter()
                elif sample_rate != rate:
                    raise ValueError("TTS sample rate changed within a turn.")
                for offset in range(0, len(pcm), 8192):
                    piece = pcm[offset : offset + 8192]
                    delay = played_from + samples_sent / rate - perf_counter() - 1.25
                    if delay > 0:
                        await asyncio.sleep(delay)
                    if current != turn_id:
                        return
                    async with asyncio.timeout(3):
                        await websocket.send_bytes(header + piece)
                    if first_audio_ms is None:
                        first_audio_ms = round((perf_counter() - started) * 1000)
                    samples_sent += len(piece) // 2
        logger.info(
            "voice_tts connection_id=%s turn_id=%d first_pcm_ms=%s elapsed_ms=%d samples=%d",
            connection_id,
            current,
            first_audio_ms,
            (perf_counter() - started) * 1000,
            samples_sent,
        )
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
                asr_s = perf_counter() - started
                logger.info(
                    "voice_asr connection_id=%s turn_id=%d elapsed_ms=%d",
                    connection_id,
                    current,
                    asr_s * 1000,
                )
                await emit(
                    {
                        "type": "partial_transcript",
                        "text": message,
                        "timing": asr_s,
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
        except asyncio.CancelledError:
            logger.info(
                "voice_turn_cancelled connection_id=%s turn_id=%d",
                connection_id,
                current,
            )
            raise
        except WebSocketDisconnect:
            return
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
                        vad_started = perf_counter()
                        pcm = audio.receive(binary[4:])
                        vad_cpu_s += perf_counter() - vad_started
                        if pcm:
                            logger.info(
                                "voice_vad connection_id=%s turn_id=%d compute_ms=%d audio_ms=%d",
                                connection_id,
                                turn_id + 1,
                                vad_cpu_s * 1000,
                                len(pcm) // 32,
                            )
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
                if control.turn_id != turn_id and not (
                    control.type == "interrupt"
                    and phase == "processing"
                    and control.turn_id == turn_id - 1
                ):
                    continue
                if control.type == "playback_complete" and phase == "playing":
                    await next_listen("listening")
                elif control.type == "interrupt":
                    interrupted_at = perf_counter()
                    turn_id += 1
                    if active and not active.done():
                        active.cancel()
                        await asyncio.gather(active, return_exceptions=True)
                    await next_listen("stop_playback")
                    logger.info(
                        "voice_interrupt connection_id=%s turn_id=%d elapsed_ms=%d",
                        connection_id,
                        turn_id,
                        (perf_counter() - interrupted_at) * 1000,
                    )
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
