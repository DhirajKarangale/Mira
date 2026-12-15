"""Independent local offline English Text-to-Speech module (Paradee hf_alpha)."""

from .tts_engine import HFAlphaTTS, LANGUAGE, SAMPLE_RATE, VOICE_NAME
from .tts_router import (
    get_tts_status,
    init_tts_state,
    router as voice_tts_router,
    shutdown_tts_state,
)

__all__ = [
    "HFAlphaTTS",
    "LANGUAGE",
    "SAMPLE_RATE",
    "VOICE_NAME",
    "voice_tts_router",
    "init_tts_state",
    "shutdown_tts_state",
    "get_tts_status",
]
