from __future__ import annotations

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

