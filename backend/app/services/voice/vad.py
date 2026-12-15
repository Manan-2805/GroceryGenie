"""Frame-based, adaptive energy detection for 16 kHz mono PCM."""

import numpy as np

from app.core.config import settings

RATE = 16_000
BYTES_PER_MS = RATE * 2 // 1000
FRAME_BYTES = 20 * BYTES_PER_MS
MAX_BYTES = 15_000 * BYTES_PER_MS
PREROLL_BYTES = 160 * BYTES_PER_MS
TRAILING_BYTES = 100 * BYTES_PER_MS


class AudioBuffer:
    def __init__(self) -> None:
        self.data = bytearray()
        self.preroll = bytearray()
        self.pending = bytearray()
        self.noise_rms = settings.VOICE_RMS_FLOOR / settings.VOICE_NOISE_MULTIPLIER
        self.voiced = 0
        self.silence = 0
        self.onset = 0

    def receive(self, pcm: bytes) -> bytes | None:
        if not 0 < len(pcm) <= 8192 or len(pcm) % 2:
            return None
        self.pending.extend(pcm)
        for offset in range(0, len(self.pending) - FRAME_BYTES + 1, FRAME_BYTES):
            result = self.frame(self.pending[offset : offset + FRAME_BYTES])
            if result is not None:
                self.pending.clear()
                return result
        del self.pending[: len(self.pending) // FRAME_BYTES * FRAME_BYTES]
        return None

    def frame(self, pcm: bytearray) -> bytes | None:
        samples = np.frombuffer(pcm, dtype="<i2").astype(np.float32)
        samples -= samples.mean()
        rms = float(np.sqrt(np.mean(samples * samples)))
        crossings = float(np.mean((samples[:-1] > 0) != (samples[1:] > 0)))
        threshold = max(
            settings.VOICE_RMS_FLOOR, self.noise_rms * settings.VOICE_NOISE_MULTIPLIER
        )
        if self.voiced:
            threshold *= 0.65
        speech = rms >= threshold and 0.008 <= crossings <= 0.42
        if not self.voiced:
            self.preroll.extend(pcm)
            del self.preroll[:-PREROLL_BYTES]
            self.onset = self.onset + 1 if speech else 0
            if self.onset < 2:
                if not speech:
                    self.noise_rms = 0.94 * self.noise_rms + 0.06 * min(rms, 4000)
                return None
            self.data.extend(self.preroll)
            self.preroll.clear()
            self.voiced = self.onset * FRAME_BYTES
            self.onset = 0
            return None

        self.data.extend(pcm)
        if speech:
            self.voiced += FRAME_BYTES
            self.silence = 0
        else:
            self.silence += FRAME_BYTES
        if (
            self.silence < settings.VOICE_END_SILENCE_MS * BYTES_PER_MS
            and len(self.data) < MAX_BYTES
        ):
            return None
        result = (
            bytes(
                self.data[
                    : min(
                        MAX_BYTES,
                        len(self.data) - max(0, self.silence - TRAILING_BYTES),
                    )
                ]
            )
            if self.voiced >= settings.VOICE_MIN_SPEECH_MS * BYTES_PER_MS
            else None
        )
        self.data.clear()
        self.voiced = self.silence = 0
        return result
