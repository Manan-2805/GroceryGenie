"""Measure real local authenticated voice sessions with synthetic audio and no cloud calls."""

import argparse
import asyncio
import json
import os
import struct
import sys
from statistics import median
from time import perf_counter
from urllib.parse import urlsplit
from uuid import uuid4

import numpy as np
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from websockets.asyncio.client import connect
from websockets.exceptions import InvalidStatus

from app.core.security import SESSION_COOKIE, create_login_session
from app.db.models.user import User
from app.services.voice.tts import get_piper_voice


async def session_keys(count: int) -> list[str]:
    url = os.environ["TEST_DATABASE_URL"]
    if "test" not in url.rsplit("/", 1)[-1].lower():
        raise ValueError("Use a disposable test database for voice fixtures.")
    engine = create_async_engine(url)
    try:
        async with AsyncSession(engine) as db, db.begin():
            keys = []
            for _ in range(count):
                subject = uuid4()
                user = User(
                    google_sub=f"voice-benchmark:{subject}",
                    email=f"{subject}@example.invalid",
                    name="Voice fixture",
                )
                db.add(user)
                await db.flush()
                keys.append(create_login_session(db, user))
            return keys
    finally:
        await engine.dispose()


def phrase_pcm() -> bytes:
    voice = get_piper_voice()
    raw = b"".join(
        chunk.audio_int16_bytes for chunk in voice.synthesize("Show my orders.")
    )
    samples = np.frombuffer(raw, dtype="<i2")
    resampled = np.arange(0, samples.size, voice.config.sample_rate / 16000)
    return (
        np.interp(resampled, np.arange(samples.size), samples).astype("<i2").tobytes()
    )


async def exercise(
    url: str, origin: str, key: str, pcm: bytes, *, interrupt: bool = False
) -> dict:
    try:
        async with (
            connect(
                url,
                origin=origin,
                additional_headers={"Cookie": f"{SESSION_COOKIE}={key}"},
            ) as socket,
            asyncio.timeout(90),
        ):
            ready_at = perf_counter()
            while True:
                frame = await socket.recv()
                if isinstance(frame, str) and json.loads(frame)["type"] == "listening":
                    break
            startup_s = perf_counter() - ready_at
            header = struct.pack("<I", 0)
            for _ in range(4):
                await socket.send(header + bytes(1024))
                await asyncio.sleep(1024 / 32000)
            for offset in range(0, len(pcm), 1024):
                await socket.send(header + pcm[offset : offset + 1024])
                await asyncio.sleep(1024 / 32000)
            ended = perf_counter()

            async def trailing_silence():
                for _ in range(20):
                    await socket.send(header + bytes(1024))
                    await asyncio.sleep(1024 / 32000)

            sender = asyncio.create_task(trailing_silence())
            transcript, response, asr_s = "", "", 0.0
            rate = 22050
            first_pcm = response_at = intent_at = 0.0
            samples = 0
            interrupted_at = 0.0
            try:
                while True:
                    frame = await socket.recv()
                    now = perf_counter()
                    if isinstance(frame, bytes):
                        samples += (len(frame) - 4) // 2
                        if not first_pcm:
                            first_pcm = now
                            if interrupt:
                                interrupted_at = now
                                turn = struct.unpack_from("<I", frame)[0]
                                await socket.send(
                                    json.dumps({"type": "interrupt", "turn_id": turn})
                                )
                        continue
                    event = json.loads(frame)
                    kind = event["type"]
                    if kind == "status" and event.get("status") == "transcribing":
                        intent_at = now
                    if kind == "partial_transcript":
                        transcript, asr_s = event["text"], event["timing"]
                    if kind == "response":
                        response, response_at = event["text"], now
                    if kind == "audio_format":
                        rate = event["sample_rate"]
                    if kind == "playback_ended" and not interrupt:
                        ended_audio = now
                        await asyncio.sleep(max(0, first_pcm + samples / rate - now))
                        playback_ack_at = perf_counter()
                        await socket.send(
                            json.dumps(
                                {
                                    "type": "playback_complete",
                                    "turn_id": event["turn_id"],
                                }
                            )
                        )
                    if kind == "voice_error":
                        raise RuntimeError("Voice endpoint returned an error.")
                    if kind == "stop_playback" and interrupt:
                        return {
                            "verified": bool(transcript and response),
                            "interrupt_ack_s": now - interrupted_at,
                        }
                    if kind == "listening" and first_pcm:
                        return {
                            "verified": bool(transcript and "No orders" in response),
                            "session_start_s": startup_s,
                            "end_of_speech_to_asr_start_s": intent_at - ended,
                            "end_of_speech_to_first_pcm_s": first_pcm - ended,
                            "end_of_speech_to_response_s": response_at - ended,
                            "asr_s": asr_s,
                            "response_to_first_pcm_s": first_pcm - response_at,
                            "full_audio_transport_s": ended_audio - ended,
                            "simulated_playback_completion_s": playback_ack_at - ended,
                            "return_to_listening_s": now - playback_ack_at,
                        }
            finally:
                sender.cancel()
                await asyncio.gather(sender, return_exceptions=True)
    except InvalidStatus as exc:
        return {
            "verified": False,
            "rejected": True,
            "http_status": exc.response.status_code,
        }
    except TimeoutError:
        return {"verified": False, "failure": "timeout"}


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="ws://127.0.0.1:8000/api/v1/ws/voice")
    parser.add_argument("--origin", default="http://localhost:5173")
    parser.add_argument("--sessions", type=int, choices=range(1, 21), default=1)
    parser.add_argument("--interrupt", action="store_true")
    args = parser.parse_args()
    if urlsplit(args.url).hostname not in {"localhost", "127.0.0.1", "::1"}:
        parser.error("Run against a loopback GroceryGenie server.")
    keys = await session_keys(args.sessions)
    pcm = phrase_pcm()
    results = await asyncio.gather(
        *(
            exercise(args.url, args.origin, key, pcm, interrupt=args.interrupt)
            for key in keys
        )
    )
    failures = sum(not row["verified"] and not row.get("rejected") for row in results)
    rejected = sum(bool(row.get("rejected")) for row in results)
    latency = [
        row["end_of_speech_to_first_pcm_s"]
        for row in results
        if row["verified"] and not args.interrupt
    ]
    sys.stdout.write(
        json.dumps(
            {
                "sessions": args.sessions,
                "failures": failures,
                "rejected": rejected,
                "sample_type": "Piper-generated speech",
                "first_pcm_p50_s": median(latency) if latency else None,
                "results": results,
            },
            indent=2,
        )
        + "\n"
    )
    if failures:
        raise SystemExit(1)


if __name__ == "__main__":
    asyncio.run(main())
