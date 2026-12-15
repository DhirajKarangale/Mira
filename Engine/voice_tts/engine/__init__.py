from __future__ import annotations

from .alignment import _Token, _pair_tokens, _spread, _text_words, _word_times
from .audio_utils import float32_to_pcm16_bytes, pcm16_to_wav_bytes, smooth_sentence_audio
from .cache import ByteBoundedLRUCache
from .constants import (
    DURATIONS_OUTPUT,
    EDGE_MARGIN_MS,
    FADE_MS,
    LANGUAGE,
    MAX_GAIN,
    MAX_PHONEMES,
    MIN_GAIN,
    SAMPLE_RATE,
    SENTENCE_PAUSE_MS,
    TARGET_ACTIVE_RMS,
    VOICE_NAME,
)
from .g2p import EnglishG2P
from .synthesizer import HFAlphaTTS
from .text_normalizer import normalize_english_text

__all__ = [
    "SAMPLE_RATE",
    "MAX_PHONEMES",
    "DURATIONS_OUTPUT",
    "VOICE_NAME",
    "LANGUAGE",
    "TARGET_ACTIVE_RMS",
    "MIN_GAIN",
    "MAX_GAIN",
    "FADE_MS",
    "EDGE_MARGIN_MS",
    "SENTENCE_PAUSE_MS",
    "normalize_english_text",
    "smooth_sentence_audio",
    "float32_to_pcm16_bytes",
    "pcm16_to_wav_bytes",
    "ByteBoundedLRUCache",
    "EnglishG2P",
    "HFAlphaTTS",
    "_Token",
    "_text_words",
    "_pair_tokens",
    "_word_times",
    "_spread",
]
