from __future__ import annotations

import io
import wave

import numpy as np

from .constants import EDGE_MARGIN_MS, FADE_MS, MAX_GAIN, MIN_GAIN, SAMPLE_RATE, TARGET_ACTIVE_RMS


def smooth_sentence_audio(wav: np.ndarray, sample_rate: int = SAMPLE_RATE) -> np.ndarray:
    """Trim excess silence, apply cosine edge fades, and gently stabilize loudness."""
    if wav.size == 0:
        return np.zeros(0, dtype=np.float32)

    wav = np.asarray(wav, dtype=np.float32)

    # 1. Remove any DC offset
    wav = wav - float(np.mean(wav))

    # 2. Gently trim dead silence while keeping natural margins
    active_idx = np.flatnonzero(np.abs(wav) > 0.004)
    if active_idx.size > 0:
        margin = int(sample_rate * EDGE_MARGIN_MS / 1000.0)
        lo = max(0, int(active_idx[0]) - margin)
        hi = min(wav.size, int(active_idx[-1]) + margin + 1)
        wav = wav[lo:hi].copy()

    # 3. Gentle active-speech RMS normalization (keeps volume steady across sentences)
    active = wav[np.abs(wav) > 0.01]
    if active.size >= int(sample_rate * 0.05):
        rms = float(np.sqrt(np.mean(active * active)))
        if rms > 1e-4:
            gain = max(MIN_GAIN, min(MAX_GAIN, TARGET_ACTIVE_RMS / rms))
            wav = wav * gain

    # 4. Soft limiter ceiling so peaks never harshly clip
    peak = float(np.max(np.abs(wav)))
    if peak > 0.95:
        wav = 0.95 * np.tanh(wav / 0.95)

    # 5. Cosine fade-in and fade-out (eliminates clicks/pops between chunks)
    fade_len = min(int(sample_rate * FADE_MS / 1000.0), wav.size // 2)
    if fade_len > 1:
        ramp = 0.5 * (1.0 - np.cos(np.linspace(0.0, np.pi, fade_len, dtype=np.float32)))
        wav[:fade_len] *= ramp
        wav[-fade_len:] *= ramp[::-1]

    return wav


def float32_to_pcm16_bytes(audio: np.ndarray) -> bytes:
    """Convert float32 waveform [-1, 1] to raw little-endian int16 mono PCM bytes."""
    if audio.size == 0:
        return b""
    return (np.clip(audio, -1.0, 1.0) * 32_767.0).astype("<i2", copy=False).tobytes()


def pcm16_to_wav_bytes(pcm_bytes: bytes, sample_rate: int = SAMPLE_RATE) -> bytes:
    """Wrap raw mono int16 PCM bytes in a standard RIFF/WAVE header."""
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sample_rate)
        w.writeframes(pcm_bytes)
    return buf.getvalue()

