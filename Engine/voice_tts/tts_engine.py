"""Production-optimized, 100% offline, strictly English TTS engine (Paradee hf_alpha).

Uses the Paradee-8M-v1.3 INT8 voice locked to `hf_alpha` with a pure English
(`en-us`) G2P pipeline (183k+ gold/silver lexicon + English number/unit/acronym
normalizer + batched `g2p.onnx` in `<en-us>` mode).

Runtime dependencies: numpy, onnxruntime (+ Python stdlib).
"""
from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass
import gzip
import io
import json
import pathlib
import re
import threading
from typing import Iterator
import unicodedata
import wave

import numpy as np
import onnxruntime as ort

SAMPLE_RATE = 24_000
MAX_PHONEMES = 510  # Model accepts max 512 tokens including leading & trailing 0 pad tokens
DURATIONS_OUTPUT = "/Clip_output_0"
VOICE_NAME = "hf_alpha"
LANGUAGE = "en-us"

# Audio smoothing / loudness constants
TARGET_ACTIVE_RMS = 0.15
MIN_GAIN = 0.6
MAX_GAIN = 1.8
FADE_MS = 5.0
EDGE_MARGIN_MS = 35.0
SENTENCE_PAUSE_MS = 160.0

# ---------------------------------------------------------------------------
# Pure-stdlib English text normalization (numbers, currency, time, units, etc.)
# ---------------------------------------------------------------------------

_ONES = (
    "zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine",
    "ten", "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen",
    "seventeen", "eighteen", "nineteen",
)
_TENS = ("", "", "twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety")
_ORDINAL_IRREGULAR = {
    "one": "first",
    "two": "second",
    "three": "third",
    "five": "fifth",
    "eight": "eighth",
    "nine": "ninth",
    "twelve": "twelfth",
}
_LETTER_NAMES = {
    "A": "ˈA", "B": "bˈi", "C": "sˈi", "D": "dˈi", "E": "ˈi", "F": "ˈɛf",
    "G": "ʤˈi", "H": "ˈAʧ", "I": "ˈI", "J": "ʤˈA", "K": "kˈA", "L": "ˈɛl",
    "M": "ˈɛm", "N": "ˈɛn", "O": "ˈO", "P": "pˈi", "Q": "kjˈu", "R": "ˈɑɹ",
    "S": "ˈɛs", "T": "tˈi", "U": "jˈu", "V": "vˈi", "W": "dˈʌbᵊljˌu",
    "X": "ˈɛks", "Y": "wˈI", "Z": "zˈi",
}
_DEVANAGARI_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")

_CUSTOM_PHONEMES: dict[str, str] = {
    "mira": "mˈɪəɹə",
    "Mira": "mˈɪəɹə",
    "MIRA": "mˈɪəɹə",
    "dhiraj": "dˈɪɹɑʤ",
    "karangale": "kˈɑɹəŋɡˌɑlA",
    "paradee": "pˈæɹədˌi",
    "fastapi": "fˈæst ˈA pˈi ˈI",
    "uvicorn": "jˈuvɪkˌɔɹn",
    "onnx": "ˈɑn ˌɛks",
    "onnxruntime": "ˈɑn ˌɛks ɹˈʌntˌIm",
    "qdrant": "kjˈu dɹænt",
    "redis": "ɹˈɛdɪs",
    "groq": "ɡɹˈɑk",
    "gemini": "ʤˈɛmɪnˌI",
    "chatgpt": "ʧˈæt ʤˈi pˈi tˈi",
    "openai": "ˈOpən ˈA ˈI",
    "tauri": "tˈɔɹi",
    "kubernetes": "kjˈubəɹnˌɛɾiz",
    "wifi": "wˈI fˌI",
    "api": "ˈA pˈi ˈI",
    "API": "ˈA pˈi ˈI",
    "apis": "ˈA pˈi ˈIz",
    "APIs": "ˈA pˈi ˈIz",
    "ai": "ˈA ˈI",
    "AI": "ˈA ˈI",
    "ui": "jˈu ˈI",
    "UI": "jˈu ˈI",
    "ux": "jˈu ˈɛks",
    "UX": "jˈu ˈɛks",
    "os": "ˈO ˈɛs",
    "OS": "ˈO ˈɛs",
    "llm": "ˈɛl ˈɛl ˈɛm",
    "LLM": "ˈɛl ˈɛl ˈɛm",
    "llms": "ˈɛl ˈɛl ˈɛmz",
    "LLMs": "ˈɛl ˈɛl ˈɛmz",
    "tts": "tˈi tˈi ˈɛs",
    "TTS": "tˈi tˈi ˈɛs",
    "stt": "ˈɛs tˈi tˈi",
    "STT": "ˈɛs tˈi tˈi",
    "ocr": "ˈO sˈi ˈɑɹ",
    "OCR": "ˈO sˈi ˈɑɹ",
    "sql": "ˌɛskjˈuˈɛl",
    "SQL": "ˌɛskjˈuˈɛl",
    "cpu": "sˈi pˈi jˈu",
    "CPU": "sˈi pˈi jˈu",
    "gpu": "ʤˈi pˈi jˈu",
    "GPU": "ʤˈi pˈi jˈu",
    "url": "jˈu ˈɑɹ ˈɛl",
    "URL": "jˈu ˈɑɹ ˈɛl",
    "uri": "jˈu ˈɑɹ ˈI",
    "URI": "jˈu ˈɑɹ ˈI",
    "http": "ˈAʧ tˈi tˈi pˈi",
    "HTTP": "ˈAʧ tˈi tˈi pˈi",
    "https": "ˈAʧ tˈi tˈi pˈi ˈɛs",
    "HTTPS": "ˈAʧ tˈi tˈi pˈi ˈɛs",
    "ws": "dˈʌbᵊljˌu ˈɛs",
    "WS": "dˈʌbᵊljˌu ˈɛs",
    "json": "ʤˈAsən",
    "JSON": "ʤˈAsən",
    "html": "ˈAʧ tˈi ˈɛm ˈɛl",
    "HTML": "ˈAʧ tˈi ˈɛm ˈɛl",
    "css": "sˈi ˈɛs ˈɛs",
    "CSS": "sˈi ˈɛs ˈɛs",
    "pdf": "pˈi dˈi ˈɛf",
    "PDF": "pˈi dˈi ˈɛf",
    "usb": "jˈu ˈɛs bˈi",
    "USB": "jˈu ˈɛs bˈi",
    "cli": "sˈi ˈɛl ˈI",
    "CLI": "sˈi ˈɛl ˈI",
    "ide": "ˈI dˈi ˈi",
    "IDE": "ˈI dˈi ˈi",
    "ip": "ˈI pˈi",
    "IP": "ˈI pˈi",
    "db": "dˈi bˈi",
    "DB": "dˈi bˈi",
    "sdk": "ˈɛs dˈi kˈA",
    "SDK": "ˈɛs dˈi kˈA",
    "faq": "ˈɛf ˈA kjˈu",
    "FAQ": "ˈɛf ˈA kjˈu",
    "id": "ˈI dˈi",
    "ID": "ˈI dˈi",
    "uuid": "jˈu jˈu ˈI dˈi",
    "UUID": "jˈu jˈu ˈI dˈi",
    "wav": "wˈAv",
    "WAV": "wˈAv",
    "pcm": "pˈi sˈi ˈɛm",
    "PCM": "pˈi sˈi ˈɛm",
    "ok": "OkˈA",
    "OK": "OkˈA",
    "okay": "OkˈA",
    "US": "jˈu ˈɛs",
    "UK": "jˈu kˈA",
    "EU": "ˈi jˈu",
    "AM": "ˈA ˈɛm",
    "PM": "pˈi ˈɛm",
    "etc": "ɛtsˈɛɾəɹə",
    "g2p": "ʤˈi tˈu pˈi",
    "G2P": "ʤˈi tˈu pˈi",
    "hf_alpha": "ˈAʧ ˈɛf ˈælfə",
    "int8": "ˈɪnt ˈAt",
    "fp16": "ˈɛf pˈi sˈɪkstˌin",
    "github": "ɡˈɪthˌʌb",
    "postgresql": "pˈOstɡɹˌɛs kjˈu ˈɛl",
    "sqlite": "ˌɛskjˈulˌIt",
    "whisper": "wˈɪspəɹ",
    "khz": "kˈɪləhˌɜɹts",
    "kHz": "kˈɪləhˌɜɹts",
    "hz": "hˈɜɹts",
    "Hz": "hˈɜɹts",
    "ms": "mˈɪlɪsˌɛkəndz",
}

_CURRENCY_NAMES = {
    "$": ("dollar", "dollars", "cent", "cents"),
    "₹": ("rupee", "rupees", "paisa", "paise"),
    "€": ("euro", "euros", "cent", "cents"),
    "£": ("pound", "pounds", "penny", "pence"),
}


def _int_to_words(n: int) -> str:
    if n < 0:
        return "minus " + _int_to_words(-n)
    if n < 20:
        return _ONES[n]
    if n < 100:
        q, r = divmod(n, 10)
        return _TENS[q] if r == 0 else f"{_TENS[q]} {_ONES[r]}"
    if n < 1000:
        q, r = divmod(n, 100)
        return f"{_ONES[q]} hundred" if r == 0 else f"{_ONES[q]} hundred {_int_to_words(r)}"
    for div, label in ((10**12, "trillion"), (10**9, "billion"), (10**6, "million"), (1000, "thousand")):
        if n >= div:
            q, r = divmod(n, div)
            return f"{_int_to_words(q)} {label}" if r == 0 else f"{_int_to_words(q)} {label} {_int_to_words(r)}"
    return " ".join(_ONES[int(d)] for d in str(n))


def _digits_to_words(digits: str) -> str:
    return " ".join(_ONES[int(d)] for d in digits if d.isdigit())


def _decimal_to_words(num_str: str) -> str:
    clean = num_str.replace(",", "")
    if "." not in clean:
        try:
            n = int(clean)
            if len(clean) >= 13 or (len(clean) > 1 and clean.startswith("0")):
                return _digits_to_words(clean)
            return _int_to_words(n)
        except ValueError:
            return clean
    whole, frac = clean.split(".", 1)
    whole_w = _int_to_words(int(whole)) if whole else "zero"
    frac_w = _digits_to_words(frac)
    return f"{whole_w} point {frac_w}" if frac_w else whole_w


def _year_to_words(year: int) -> str:
    if 2000 <= year <= 2009:
        r = year - 2000
        return "two thousand" if r == 0 else f"two thousand {_ONES[r]}"
    hi, lo = divmod(year, 100)
    if lo == 0:
        return f"{_int_to_words(hi)} hundred"
    if lo < 10:
        return f"{_int_to_words(hi)} oh {_ONES[lo]}"
    return f"{_int_to_words(hi)} {_int_to_words(lo)}"


def _to_ordinal(n: int) -> str:
    words = _int_to_words(n).split()
    if not words:
        return str(n)
    last = words[-1]
    if last in _ORDINAL_IRREGULAR:
        words[-1] = _ORDINAL_IRREGULAR[last]
    elif last.endswith("y"):
        words[-1] = last[:-1] + "ieth"
    else:
        words[-1] = last + "th"
    return " ".join(words)


def _expand_time(m: re.Match[str]) -> str:
    hour = int(m.group(1))
    minute = int(m.group(2))
    ampm = (m.group(3) or "").replace(".", "").upper()
    if hour > 23 or minute > 59:
        return m.group(0)
    h_word = _int_to_words(hour)
    if minute == 0:
        base = f"{h_word} {ampm[0]} {ampm[1]}" if ampm else f"{h_word} o'clock"
    elif minute < 10:
        base = f"{h_word} oh {_ONES[minute]}" + (f" {ampm[0]} {ampm[1]}" if ampm else "")
    else:
        base = f"{h_word} {_int_to_words(minute)}" + (f" {ampm[0]} {ampm[1]}" if ampm else "")
    return base


def _expand_currency(m: re.Match[str]) -> str:
    sym = m.group(1)
    amount_str = m.group(2).replace(",", "")
    sing, plur, fsing, fplur = _CURRENCY_NAMES[sym]
    if "." in amount_str:
        whole_s, frac_s = amount_str.split(".", 1)
        whole = int(whole_s or "0")
        if len(frac_s) == 2 and frac_s.isdigit() and int(frac_s) > 0:
            cents = int(frac_s)
            w_unit = sing if whole == 1 else plur
            f_unit = fsing if cents == 1 else fplur
            return f"{_int_to_words(whole)} {w_unit} and {_int_to_words(cents)} {f_unit}"
        return f"{_decimal_to_words(amount_str)} {plur}"
    whole = int(amount_str)
    unit = sing if whole == 1 else plur
    return f"{_int_to_words(whole)} {unit}"


def normalize_english_text(text: str) -> str:
    """Strictly English normalization for clean pronunciation and cache keys."""
    if not text:
        return ""

    # Convert Devanagari digits to ASCII so numbers are ALWAYS spoken in English
    text = text.translate(_DEVANAGARI_DIGITS)
    text = text.replace("«", '"').replace("»", '"').replace("“", '"').replace("”", '"')
    text = text.replace("‘", "'").replace("’", "'")
    text = re.sub(r"[\u200b\u200c\u200d\ufeff]", "", text)
    text = re.sub(r"[–—]", ", ", text)

    # Emails & common abbreviations
    text = re.sub(r"\b([A-Za-z0-9._%+-]+)@([A-Za-z0-9.-]+)\.([A-Za-z]{2,})\b", r"\1 at \2 dot \3", text)
    text = re.sub(r"\be\.g\.\s*", "for example, ", text, flags=re.IGNORECASE)
    text = re.sub(r"\bi\.e\.\s*", "that is, ", text, flags=re.IGNORECASE)
    text = re.sub(r"\bDr\.\s*", "Doctor ", text)
    text = re.sub(r"\bMr\.\s*", "Mister ", text)
    text = re.sub(r"\bMrs\.\s*", "Missus ", text)
    text = re.sub(r"\bProf\.\s*", "Professor ", text)
    text = re.sub(r"\bvs\.?\s+", "versus ", text, flags=re.IGNORECASE)
    text = re.sub(r"\betc\.?\b", "et cetera", text, flags=re.IGNORECASE)

    # Versions like v1.3 or v2.0.1
    text = re.sub(
        r"\bv(\d+\.\d+(?:\.\d+)?)\b",
        lambda m: "version " + " point ".join(_int_to_words(int(p)) for p in m.group(1).split(".")),
        text,
        flags=re.IGNORECASE,
    )

    # Times: 9:30 AM, 14:05, 8:00
    text = re.sub(r"\b(\d{1,2}):(\d{2})\s*([AaPp]\.?[Mm]\.?)?\b", _expand_time, text)

    # Currencies: $1,250.50, ₹500, €20, £15
    text = re.sub(r"([$₹€£])\s*(\d[\d,]*(?:\.\d+)?)", _expand_currency, text)

    # Percentages
    text = re.sub(
        r"(\d[\d,]*(?:\.\d+)?)\s*%",
        lambda m: f"{_decimal_to_words(m.group(1))} percent",
        text,
    )

    # Degrees & common units
    text = re.sub(r"(\d+(?:\.\d+)?)\s*°\s*C\b", lambda m: f"{_decimal_to_words(m.group(1))} degrees Celsius", text)
    text = re.sub(r"(\d+(?:\.\d+)?)\s*°\s*F\b", lambda m: f"{_decimal_to_words(m.group(1))} degrees Fahrenheit", text)
    text = re.sub(r"(\d+(?:\.\d+)?)\s*°", lambda m: f"{_decimal_to_words(m.group(1))} degrees", text)
    unit_patterns = (
        (r"(\d+(?:\.\d+)?)\s*kHz\b", "kilohertz"),
        (r"(\d+(?:\.\d+)?)\s*Hz\b", "hertz"),
        (r"(\d+(?:\.\d+)?)\s*ms\b", "milliseconds"),
        (r"(\d+(?:\.\d+)?)\s*TB\b", "terabytes"),
        (r"(\d+(?:\.\d+)?)\s*GB\b", "gigabytes"),
        (r"(\d+(?:\.\d+)?)\s*MB\b", "megabytes"),
        (r"(\d+(?:\.\d+)?)\s*KB\b", "kilobytes"),
        (r"(\d+(?:\.\d+)?)\s*km\b", "kilometers"),
        (r"(\d+(?:\.\d+)?)\s*kg\b", "kilograms"),
        (r"(\d+(?:\.\d+)?)\s*cm\b", "centimeters"),
        (r"(\d+(?:\.\d+)?)\s*mm\b", "millimeters"),
        (r"(\d+(?:\.\d+)?)\s*MiB\b", "megabytes"),
        (r"(\d+(?:\.\d+)?)\s*KiB\b", "kilobytes"),
    )
    for pat, unit in unit_patterns:
        text = re.sub(pat, lambda m, u=unit: f"{_decimal_to_words(m.group(1))} {u}", text)

    # Ordinals: 1st, 2nd, 3rd, 21st
    text = re.sub(
        r"\b(\d+)(?:st|nd|rd|th)\b",
        lambda m: _to_ordinal(int(m.group(1))),
        text,
        flags=re.IGNORECASE,
    )

    # Strip commas inside numbers: 1,250,000 -> 1250000
    text = re.sub(r"(?<=\d),(?=\d)", "", text)

    # Expand 4-digit years (1900-2099)
    text = re.sub(
        r"\b(19\d{2}|20\d{2})\b",
        lambda m: _year_to_words(int(m.group(1))),
        text,
    )

    # Expand remaining decimals & integers in English
    text = re.sub(r"\b\d+\.\d+\b", lambda m: _decimal_to_words(m.group(0)), text)
    text = re.sub(r"\b\d+\b", lambda m: _decimal_to_words(m.group(0)), text)

    # Common symbols
    text = text.replace("&", " and ").replace("+", " plus ").replace("=", " equals ").replace("@", " at ")
    text = text.replace("_", " ").replace("/", " ")

    # Strictly English: drop non-ASCII script letters (e.g. Devanagari words) while keeping ASCII punctuation
    text = re.sub(r"[^\x20-\x7E]", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


# ---------------------------------------------------------------------------
# Audio helpers (steady RMS normalization, cosine fades, WAV/PCM encoding)
# ---------------------------------------------------------------------------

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


class ByteBoundedLRUCache:
    """Thread-safe LRU cache capped by total payload bytes (not just entry count)."""

    def __init__(self, max_bytes: int = 32 * 1024 * 1024, max_item_bytes: int = 2 * 1024 * 1024):
        self.max_bytes = max_bytes
        self.max_item_bytes = max_item_bytes
        self._data: OrderedDict[tuple[str, float], bytes] = OrderedDict()
        self._cur_bytes = 0
        self._lock = threading.Lock()
        self.hits = 0
        self.misses = 0

    def get(self, key: tuple[str, float]) -> bytes | None:
        with self._lock:
            val = self._data.get(key)
            if val is not None:
                self._data.move_to_end(key)
                self.hits += 1
                return val
            self.misses += 1
            return None

    def put(self, key: tuple[str, float], value: bytes) -> None:
        if self.max_bytes <= 0 or len(value) > self.max_item_bytes:
            return
        with self._lock:
            old = self._data.pop(key, None)
            if old is not None:
                self._cur_bytes -= len(old)
            self._data[key] = value
            self._cur_bytes += len(value)
            while self._cur_bytes > self.max_bytes and self._data:
                _, evicted = self._data.popitem(last=False)
                self._cur_bytes -= len(evicted)

    def stats(self) -> dict[str, int | float]:
        with self._lock:
            total = self.hits + self.misses
            return {
                "entries": len(self._data),
                "bytes": self._cur_bytes,
                "max_bytes": self.max_bytes,
                "hits": self.hits,
                "misses": self.misses,
                "hit_rate": round(self.hits / total, 4) if total else 0.0,
            }


# ---------------------------------------------------------------------------
# Strict English G2P (183k+ gold/silver lexicon + g2p.onnx <en-us> fallback)
# ---------------------------------------------------------------------------

_VOWEL_PHONEMES = frozenset("aeiouæɑɔəɛɪʊʌɜᵊᵻAEIOUWQYˈˌ"[:15])
_VOICELESS_END = frozenset("ptkfθ")
_SIBILANT_END = frozenset("szʃʒʧʤ")


class EnglishG2P:
    """Strictly English (en-us) G2P backed by gold/silver lexicon + g2p.onnx."""

    _MAX_WORD = 60

    def __init__(self, g2p_en_gz_path: pathlib.Path, g2p_onnx_path: pathlib.Path, threads: int = 1):
        with gzip.open(g2p_en_gz_path, "rt", encoding="utf-8") as f:
            data = json.load(f)

        self.ins: list[str] = data["vocab"]["in"]
        self.outs: list[str] = data["vocab"]["out"]
        self.index: dict[str, int] = {c: i for i, c in enumerate(self.ins)}
        self.lexicon: dict[str, str] = data["en"]
        self.lexicon_lower: dict[str, str] = {}
        for k, v in self.lexicon.items():
            lk = k.lower()
            if lk not in self.lexicon_lower or k == lk:
                self.lexicon_lower[lk] = v

        so = ort.SessionOptions()
        so.intra_op_num_threads = threads
        so.inter_op_num_threads = 1
        so.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
        so.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_BASIC
        self.session = ort.InferenceSession(str(g2p_onnx_path), so, providers=["CPUExecutionProvider"])

    def _lookup_exact(self, word: str) -> str | None:
        if word in _CUSTOM_PHONEMES:
            return _CUSTOM_PHONEMES[word]
        low = word.lower()
        if low in _CUSTOM_PHONEMES and not (word.isupper() and word in self.lexicon):
            return _CUSTOM_PHONEMES[low]
        if word in self.lexicon:
            return self.lexicon[word]
        if low in self.lexicon_lower:
            return self.lexicon_lower[low]
        return None

    def _plural_suffix(self, stem_ph: str) -> str:
        if not stem_ph:
            return "s"
        last = stem_ph[-1]
        if last in _SIBILANT_END:
            return stem_ph + "ᵻz"
        if last in _VOICELESS_END:
            return stem_ph + "s"
        return stem_ph + "z"

    def _ed_suffix(self, stem_ph: str) -> str:
        if not stem_ph:
            return "d"
        last = stem_ph[-1]
        if last in ("t", "d", "ɾ"):
            return stem_ph + "ᵻd"
        if last in _VOICELESS_END:
            return stem_ph + "t"
        return stem_ph + "d"

    def _lookup_with_rules(self, word: str) -> str | None:
        ph = self._lookup_exact(word)
        if ph is not None:
            return ph

        low = word.lower()

        # Possessive 's
        if low.endswith("'s") and len(low) > 2:
            stem = self._lookup_exact(word[:-2])
            if stem is not None:
                return self._plural_suffix(stem)

        # Short all-caps consonant acronyms (e.g., JWT, TLS, DNS, NPM)
        if word.isupper() and 2 <= len(word) <= 4 and word.isalpha() and not any(c in "AEIOU" for c in word):
            return " ".join(_LETTER_NAMES[c] for c in word if c in _LETTER_NAMES)

        # Inflection fallbacks before neural OOV model
        if len(low) > 3 and low.endswith("s"):
            stem = self._lookup_exact(low[:-1])
            if stem is not None:
                return self._plural_suffix(stem)
        if len(low) > 4 and low.endswith("es"):
            stem = self._lookup_exact(low[:-2])
            if stem is not None:
                return self._plural_suffix(stem)
        if len(low) > 4 and low.endswith("ed"):
            for cand in (low[:-2], low[:-1]):
                stem = self._lookup_exact(cand)
                if stem is not None:
                    return self._ed_suffix(stem)
        if len(low) > 5 and low.endswith("ing"):
            for cand in (low[:-3], low[:-3] + "e"):
                stem = self._lookup_exact(cand)
                if stem is not None:
                    return stem + "ɪŋ"
        if len(low) > 4 and low.endswith("ly"):
            stem = self._lookup_exact(low[:-2])
            if stem is not None:
                return stem + "li"

        return None

    def _model_batch(self, items: list[tuple[str, str, str]]) -> list[str]:
        """Run one batched CTC inference locked to <en-us> for OOV English words."""
        if not items:
            return []
        ix, unk = self.index, self.index["<unk>"]
        en_tok = ix["<en-us>"]
        rows = [
            [en_tok, ix.get(a, unk), ix["<s1>"]]
            + [ix.get(c, unk) for c in w.lower()[: self._MAX_WORD]]
            + [ix["<s2>"], ix.get(b, unk)]
            for a, w, b in items
        ]
        max_t = max(map(len, rows))
        chars = np.zeros((len(rows), max_t), dtype=np.int64)
        pad = np.ones((len(rows), max_t), dtype=bool)
        for i, r in enumerate(rows):
            chars[i, : len(r)] = r
            pad[i, : len(r)] = False

        best = self.session.run(None, {"chars": chars, "pad": pad})[0]
        res: list[str] = []
        for r, row in zip(best, rows):
            out, prev = [], 0
            for k in r[: 3 * len(row)]:
                if k != prev and k != 0:
                    out.append(self.outs[k])
                prev = k
            res.append("".join(out))
        return res

    @staticmethod
    def _starts_with_vowel_sound(ph: str | None) -> bool:
        if not ph:
            return False
        for ch in ph:
            if ch in ("ˈ", "ˌ", " "):
                continue
            return ch in _VOWEL_PHONEMES or ch in "AOI"
        return False

    def __call__(self, text: str) -> str:
        # Split into whitespace tokens, preserving leading/trailing punctuation
        raw_tokens = text.split()
        plan: list[tuple[str, list[tuple[str, int | str]] | None, str]] = []
        jobs: list[tuple[str, str, str]] = []
        out_ph: list[str | None] = []

        token_re = re.compile(r"^([^A-Za-z0-9']*)([A-Za-z0-9'’\-]+)([^A-Za-z0-9']*)$")

        for raw in raw_tokens:
            m = token_re.match(raw)
            if not m:
                plan.append((raw, None, ""))
                continue
            lead, core, trail = m.groups()
            subwords = [sw for sw in re.split(r"[-]+", core) if sw]
            ids: list[tuple[str, int | str]] = []
            for sw in subwords:
                sw_clean = sw.strip("'")
                if not sw_clean:
                    continue
                resolved = self._lookup_with_rules(sw_clean)
                if resolved is not None:
                    ids.append(("ph", resolved))
                else:
                    jobs.append(("#", sw_clean, "#"))
                    ids.append(("job", len(jobs) - 1))
            plan.append((lead, ids, trail))

        if jobs:
            out_ph = self._model_batch(jobs)

        # Resolve per-token phoneme strings for context-aware "the" / "a"
        resolved_tokens: list[tuple[str, list[tuple[str, str]], str]] = []
        for lead, ids, trail in plan:
            if ids is None:
                resolved_tokens.append((lead, [], ""))
                continue
            pair_list: list[tuple[str, str]] = []
            for kind, val in ids:
                if kind == "ph":
                    pair_list.append(("", str(val)))
                else:
                    pair_list.append(("", out_ph[int(val)]))
            resolved_tokens.append((lead, pair_list, trail))

        # Apply natural "the" reduction ("ðə" before consonant, "ði" before vowel)
        final_parts: list[str] = []
        for idx, (raw, (lead, pair_list, trail)) in enumerate(zip(raw_tokens, resolved_tokens)):
            if not pair_list:
                final_parts.append(lead)
                continue
            core_match = token_re.match(raw)
            word_low = core_match.group(2).lower() if core_match else ""
            if word_low == "the":
                next_ph = None
                if idx + 1 < len(resolved_tokens) and resolved_tokens[idx + 1][1]:
                    next_ph = resolved_tokens[idx + 1][1][0][1]
                the_ph = "ði" if self._starts_with_vowel_sound(next_ph) else "ðə"
                final_parts.append(f"{lead}{the_ph}{trail}")
            else:
                joined = " ".join(ph for _, ph in pair_list if ph)
                final_parts.append(f"{lead}{joined}{trail}")

        return re.sub(r"\s+", " ", " ".join(final_parts)).strip()


@dataclass
class _Token:
    text: str
    phonemes: str
    whitespace: bool = True


def _text_words(text: str) -> list[str]:
    def bare(w: str) -> str:
        while w and unicodedata.category(w[0])[0] == "P":
            w = w[1:]
        while w and unicodedata.category(w[-1])[0] == "P":
            w = w[:-1]
        return w

    return [b for b in map(bare, text.split()) if any(c.isalnum() for c in b)]


def _pair_tokens(text: str, phonemes: str) -> tuple[list[_Token], bool]:
    parts = phonemes.split(" ")
    spoken = [i for i, p in enumerate(parts) if any(c.isalpha() for c in p)]
    words = _text_words(text)
    tokens = [_Token("", p) for p in parts]
    paired = len(spoken) == len(words)
    if paired:
        for i, w in zip(spoken, words):
            tokens[i].text = w
    if tokens:
        tokens[-1].whitespace = False
    return tokens, paired


def _word_times(tokens: list[_Token], durations: np.ndarray) -> list[tuple[str, float, float]]:
    if len(durations) < 3:
        return []
    words = []
    left = right = 2 * max(0, int(durations[0]) - 3)
    i = 1
    for t in tokens:
        if i >= len(durations) - 1:
            break
        if not t.phonemes:
            if t.whitespace:
                i += 1
                left = right + int(durations[i])
                right = left + int(durations[i])
                i += 1
            continue
        j = i + len(t.phonemes)
        if j >= len(durations):
            break
        start = left / 80.0
        space = int(durations[j]) if t.whitespace else 0
        left = right + 2 * int(durations[i:j].sum()) + space
        right = left + space
        if any(c.isalnum() for c in t.text):
            words.append((t.text, start, left / 80.0))
        i = j + (1 if t.whitespace else 0)
    return words


def _spread(words: list[str], start: float, end: float) -> list[tuple[str, float, float]]:
    total = sum(len(w) for w in words) or 1
    out, t = [], start
    for w in words:
        d = (end - start) * len(w) / total
        out.append((w, t, t + d))
        t += d
    return out


class HFAlphaTTS:
    """Thread-safe singleton offline strictly-English TTS engine locked to hf_alpha."""

    def __init__(
        self,
        assets_dir: str | pathlib.Path,
        intra_op_threads: int = 1,
        cache_max_bytes: int = 32 * 1024 * 1024,
        enable_warmup: bool = True,
    ):
        assets = pathlib.Path(assets_dir)
        self.vocab: dict[str, int] = json.loads((assets / "vocab.json").read_text(encoding="utf-8"))
        self.g2p = EnglishG2P(assets / "g2p_en.json.gz", assets / "g2p.onnx", threads=1)

        so = ort.SessionOptions()
        so.intra_op_num_threads = intra_op_threads
        so.inter_op_num_threads = 1
        so.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
        so.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_BASIC

        self.session = ort.InferenceSession(
            str(assets / "paradee_hf_alpha_int8.onnx"),
            so,
            providers=["CPUExecutionProvider"],
        )
        self.has_timestamps = any(o.name == DURATIONS_OUTPUT for o in self.session.get_outputs())
        self.cache = ByteBoundedLRUCache(max_bytes=cache_max_bytes)

        if enable_warmup:
            self.warmup()

    def warmup(self) -> None:
        """Eliminate lazy ONNX memory-arena allocation delay on the first request."""
        _ = self._run_ids([0, 56, 44, 55, 62, 0], 1.0)

    @staticmethod
    def split_sentences(text: str) -> list[str]:
        return [s.strip() for s in re.split(r"(?<=[.!?…])\s+|\n+", text) if s.strip()]

    def _chunk_phonemes(self, sentence: str) -> Iterator[str]:
        ps = self.g2p(sentence)
        while len(ps) > MAX_PHONEMES:
            cut = ps.rfind(" ", 0, MAX_PHONEMES)
            cut = cut if cut > 0 else MAX_PHONEMES
            yield ps[:cut]
            ps = ps[cut:].lstrip()
        if ps:
            yield ps

    def _run_ids(self, ids: list[int], speed: float) -> tuple[np.ndarray, np.ndarray | None]:
        feed = {
            "input_ids": np.array([ids], dtype=np.int64),
            "speed": np.array([speed], dtype=np.float32),
        }
        outputs = self.session.run(None, feed)
        waveform = outputs[0][0]
        durations = np.rint(outputs[1].reshape(-1)).astype(np.int64) if self.has_timestamps else None
        return waveform, durations

    def synthesize_sentence_float32(self, sentence: str, speed: float = 1.0) -> np.ndarray:
        parts = []
        for ps in self._chunk_phonemes(sentence):
            ids = [0] + [self.vocab[c] for c in ps if c in self.vocab][:MAX_PHONEMES] + [0]
            if len(ids) <= 2:
                continue
            wav, _ = self._run_ids(ids, speed)
            parts.append(smooth_sentence_audio(wav))
        if not parts:
            return np.zeros(0, dtype=np.float32)
        if len(parts) == 1:
            return parts[0]
        pause = np.zeros(int(SAMPLE_RATE * 0.08), dtype=np.float32)
        joined: list[np.ndarray] = []
        for i, p in enumerate(parts):
            if i > 0:
                joined.append(pause)
            joined.append(p)
        return np.concatenate(joined)

    def synthesize_wav(self, text: str, speed: float = 1.0, use_cache: bool = True) -> tuple[bytes, bool]:
        """Return (wav_bytes, cache_hit) with steady loudness and clean sentence pauses."""
        norm = normalize_english_text(text)
        key = (norm, round(speed, 2))
        if use_cache:
            cached = self.cache.get(key)
            if cached is not None:
                return cached, True

        pause = np.zeros(int(SAMPLE_RATE * SENTENCE_PAUSE_MS / 1000.0), dtype=np.float32)
        segments = [self.synthesize_sentence_float32(s, speed) for s in self.split_sentences(norm)]
        segments = [seg for seg in segments if seg.size > 0]

        if not segments:
            audio = np.zeros(0, dtype=np.float32)
        else:
            joined: list[np.ndarray] = []
            for i, seg in enumerate(segments):
                if i > 0:
                    joined.append(pause)
                joined.append(seg)
            audio = np.concatenate(joined)

        wav_bytes = pcm16_to_wav_bytes(float32_to_pcm16_bytes(audio))
        if use_cache:
            self.cache.put(key, wav_bytes)
        return wav_bytes, False

    def prepare_sentences(self, text: str) -> list[str]:
        return self.split_sentences(normalize_english_text(text))

    def synthesize_sentence_pcm16(self, sentence: str, speed: float = 1.0) -> bytes:
        wav = self.synthesize_sentence_float32(sentence, speed)
        if wav.size == 0:
            return b""
        pause = np.zeros(int(SAMPLE_RATE * SENTENCE_PAUSE_MS / 1000.0), dtype=np.float32)
        return float32_to_pcm16_bytes(np.concatenate([wav, pause]))

    def synthesize_with_timestamps(
        self, text: str, speed: float = 1.0
    ) -> tuple[bytes, list[dict[str, float | str]]]:
        """Requires bundle built with --timestamps."""
        if not self.has_timestamps:
            raise RuntimeError(
                "This ONNX bundle does not expose /Clip_output_0. "
                "Rebuild with: python scripts/build_hf_alpha_bundle.py --timestamps"
            )
        norm = normalize_english_text(text)
        parts, words, offset = [], [], 0.0
        for sentence in self.split_sentences(norm):
            phonemes = self.g2p(sentence)
            tokens, paired = _pair_tokens(sentence, phonemes)
            for t in tokens:
                t.phonemes = "".join(c for c in t.phonemes if c in self.vocab)

            start = offset
            chunk: list[_Token] = []

            def flush(tok_chunk: list[_Token]) -> None:
                nonlocal offset, words
                ps = "".join(t.phonemes + (" " if t.whitespace else "") for t in tok_chunk).strip()
                ids = [0] + [self.vocab[c] for c in ps if c in self.vocab][:MAX_PHONEMES] + [0]
                wav, durs = self._run_ids(ids, speed)
                if paired and durs is not None:
                    for w, s, e in _word_times(tok_chunk, durs):
                        words.append({"word": w, "start": round(offset + s, 3), "end": round(offset + e, 3)})
                offset += len(wav) / SAMPLE_RATE
                parts.append(smooth_sentence_audio(wav))

            for t in tokens:
                cand = "".join(x.phonemes + (" " if x.whitespace else "") for x in chunk + [t]).strip()
                if chunk and len(cand) > MAX_PHONEMES:
                    flush(chunk)
                    chunk = []
                chunk.append(t)
            if chunk:
                flush(chunk)
            if not paired:
                for w, s, e in _spread(_text_words(sentence), start, offset):
                    words.append({"word": w, "start": round(s, 3), "end": round(e, 3)})

        audio = np.concatenate(parts) if parts else np.zeros(0, dtype=np.float32)
        return pcm16_to_wav_bytes(float32_to_pcm16_bytes(audio)), words
