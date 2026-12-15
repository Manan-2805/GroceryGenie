import logging
from collections.abc import Iterator
from functools import lru_cache

from piper import PiperVoice

from app.core.config import settings

# Piper debug output includes the exact text and phonemes it synthesizes.
logging.getLogger("piper").setLevel(logging.WARNING)


@lru_cache(maxsize=1)
def get_piper_voice() -> PiperVoice:
    return PiperVoice.load(settings.piper_model, config_path=settings.piper_config)


def stream_pcm(text: str) -> Iterator[tuple[int, bytes]]:
    for chunk in get_piper_voice().synthesize(text):
        yield chunk.sample_rate, chunk.audio_int16_bytes


def synthesize_text_to_pcm(text: str) -> bytes:
    return b"".join(pcm for _, pcm in stream_pcm(text))
