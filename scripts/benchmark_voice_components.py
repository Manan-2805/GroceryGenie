"""Compare baseline and adaptive VAD and time Piper sentence production."""

import json
import statistics
import sys
from time import perf_counter

import numpy as np
from benchmark_voice_session import phrase_pcm

from app.services.voice.tts import stream_pcm
from app.services.voice.vad import FRAME_BYTES, AudioBuffer

FRAME_MS = 20


def legacy_detector(pcm: bytes) -> tuple[int | None, int | None]:
    voiced = silent = 0
    first = None
    for offset in range(0, len(pcm) - FRAME_BYTES + 1, FRAME_BYTES):
        frame = pcm[offset : offset + FRAME_BYTES]
        samples = np.frombuffer(frame, dtype="<i2").astype(np.float32)
        elapsed = (offset // FRAME_BYTES + 1) * FRAME_MS
        if float(np.sqrt(np.mean(samples**2))) >= 450:
            voiced += FRAME_BYTES
            silent = 0
            if first is None:
                first = elapsed
        elif voiced:
            silent += FRAME_BYTES
        if silent >= 19_200:
            return first, elapsed if voiced >= 6_400 else None
    return first, None


def adaptive_detector(pcm: bytes) -> tuple[int | None, int | None]:
    detector = AudioBuffer()
    first = None
    for offset in range(0, len(pcm) - FRAME_BYTES + 1, FRAME_BYTES):
        result = detector.receive(pcm[offset : offset + FRAME_BYTES])
        elapsed = (offset // FRAME_BYTES + 1) * FRAME_MS
        if first is None and detector.voiced:
            first = elapsed
        if result:
            return first, elapsed
    return first, None


def fixtures() -> dict[str, bytes]:
    rng = np.random.default_rng(825)
    speech = np.frombuffer(phrase_pcm(), dtype="<i2")
    audible = np.flatnonzero(np.abs(speech.astype(np.int32)) >= 150)
    if audible.size:
        speech = speech[max(0, audible[0] - 320) : audible[-1] + 321]
    silence = np.zeros(16000, dtype="<i2")
    leading = silence[: 16000 // 4]
    volume = max(1, np.max(np.abs(speech.astype(np.float32))))
    quiet = (speech.astype(np.float32) * 1200 / volume).astype("<i2")
    peak = int(np.argmax(np.abs(speech.astype(np.int32))))
    short = speech[max(0, peak - 1400) : peak + 1400]
    noise_only = rng.normal(0, 1100, 16000 * 3).astype("<i2")
    noisy = np.clip(
        np.concatenate([leading, speech, silence]).astype(np.int32)
        + rng.normal(0, 220, len(leading) + len(speech) + len(silence)),
        -32768,
        32767,
    ).astype("<i2")
    return {
        "silence": silence.tobytes(),
        "white_noise": noise_only.tobytes(),
        "noise_burst": np.concatenate(
            [leading, noise_only[: 16000 // 2], silence]
        ).tobytes(),
        "clean_command": np.concatenate([leading, speech, silence]).tobytes(),
        "quiet_command": np.concatenate([leading, quiet, silence]).tobytes(),
        "noisy_command": noisy.tobytes(),
        "short_command_fragment": np.concatenate([leading, short, silence]).tobytes(),
        "long_with_pause": np.concatenate(
            [leading, speech, silence[:4000], speech, silence]
        ).tobytes(),
    }


def tts() -> dict:
    content = "Your cart contains two packages of rice. The subtotal is 200 rupees. Confirm your delivery address to check out."
    list(stream_pcm("Warm up the speech engine."))
    first, full, buffered = [], [], []
    for _ in range(7):
        start = perf_counter()
        chunks = stream_pcm(content)
        next(chunks)
        first.append((perf_counter() - start) * 1000)
        remaining = list(chunks)
        full.append((perf_counter() - start) * 1000)
        start = perf_counter()
        b"".join(pcm for _, pcm in stream_pcm(content))
        buffered.append((perf_counter() - start) * 1000)
    return {
        "samples": len(first),
        "chunks": len(remaining) + 1,
        "stream_first_ms_p50": statistics.median(first),
        "stream_full_synthesis_ms_p50": statistics.median(full),
        "buffered_first_ms_p50": statistics.median(buffered),
    }


def main() -> None:
    report = {}
    for name, pcm in fixtures().items():
        duration = {}
        for label, detect in (
            ("fixed", legacy_detector),
            ("adaptive", adaptive_detector),
        ):
            start = perf_counter()
            onset, returned = detect(pcm)
            duration[label] = {
                "start_ms": onset,
                "returned_ms": returned,
                "cpu_wall_ms": (perf_counter() - start) * 1000,
            }
        report[name] = duration
    sys.stdout.write(json.dumps({"vad": report, "tts": tts()}, indent=2) + "\n")


if __name__ == "__main__":
    main()
