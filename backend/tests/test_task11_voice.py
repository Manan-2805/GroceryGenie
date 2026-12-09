import asyncio
from threading import Event

import numpy as np
import pytest

from app.api.ws import speech_compute
from app.services.voice.vad import (
    FRAME_BYTES,
    PREROLL_BYTES,
    TRAILING_BYTES,
    AudioBuffer,
)


def pulse(amplitude: int = 800) -> bytes:
    samples = np.arange(FRAME_BYTES // 2)
    return (
        (amplitude * np.sin(2 * np.pi * 450 * samples / 16000)).astype("<i2").tobytes()
    )


def test_voice_detector_requires_speech_then_silence():
    buffer = AudioBuffer()
    silence = bytes(FRAME_BYTES)
    speech = pulse(320)
    for _ in range(25):
        assert buffer.receive(silence) is None
    assert not buffer.data

    for _ in range(8):
        assert buffer.receive(speech) is None

    results = [buffer.receive(silence) for _ in range(32)]
    assert [sample for sample in results if sample] == [
        bytes(PREROLL_BYTES - 2 * FRAME_BYTES) + speech * 8 + bytes(TRAILING_BYTES)
    ]
    assert not buffer.data


def test_voice_detector_bounds_frames_and_utterance():
    buffer = AudioBuffer()
    assert buffer.receive(b"x" * 9000) is None
    assert buffer.receive(b"x") is None
    speech = pulse() * 6
    results = [buffer.receive(speech) for _ in range(130)]
    assert len([sample for sample in results if sample]) == 1
    assert len(buffer.data) < 15 * 32_000


@pytest.mark.asyncio
async def test_cancelled_waiter_retains_compute_capacity_until_engine_stops():
    started = Event()
    release = Event()
    second_started = Event()

    def first_call():
        started.set()
        if not release.wait(5):
            raise TimeoutError

    def second_call():
        second_started.set()
        return 42

    task = asyncio.create_task(speech_compute(first_call))
    try:
        assert await asyncio.to_thread(started.wait, 2)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        next_task = asyncio.create_task(speech_compute(second_call))
        await asyncio.sleep(0)
        assert not second_started.is_set()
    finally:
        release.set()
    assert await next_task == 42


def test_voice_detector_ignores_noise_and_bridges_a_natural_pause():
    rng = np.random.default_rng(15)
    buffer = AudioBuffer()
    for _ in range(60):
        noise = rng.normal(0, 280, FRAME_BYTES // 2).astype("<i2").tobytes()
        assert buffer.receive(noise) is None
    assert not buffer.data
    for frame in [pulse(1500)] * 8 + [bytes(FRAME_BYTES)] * 12 + [pulse(1500)] * 8:
        assert buffer.receive(frame) is None
    assert any(buffer.receive(bytes(FRAME_BYTES)) for _ in range(30))
