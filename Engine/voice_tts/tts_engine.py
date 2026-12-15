"""Production-optimized, 100% offline Hindi TTS engine (Paradee hf_alpha only).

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


def normalize_hindi_text(text: str) -> str:
    """Light normalization before caching and synthesis."""
    text = re.sub(r"\s+", " ", text.strip())
    # Keep formatted numbers like 1,20,00,000 together as a single number token
    text = re.sub(r"(?<=\d),(?=\d)", "", text)
    return text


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


class HindiG2P:
    """Hindi-only grapheme-to-phoneme matching paradee.g2p.G2P(..., 'hi') identically."""

    _DEVANAGARI_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")
    _MAX_WORD = 60

    def __init__(self, g2p_json_gz_path: pathlib.Path, g2p_onnx_path: pathlib.Path, threads: int = 1):
        with gzip.open(g2p_json_gz_path, "rt", encoding="utf-8") as f:
            data = json.load(f)

        self.ins: list[str] = data["vocab"]["in"]
        self.outs: list[str] = data["vocab"]["out"]
        self.index: dict[str, int] = {c: i for i, c in enumerate(self.ins)}
        self.numbers: dict[str, str] = data["numbers"]["hi"]

        hi_lex = data["lexicon"]["hi"]
        self.word_lex: dict[str, str] = hi_lex["w"]
        self.ctx_lex: dict[tuple[str, str, str], str] = {
            tuple(k.split("\t")): v for k, v in hi_lex["c"].items()
        }

        so = ort.SessionOptions()
        so.intra_op_num_threads = threads
        so.inter_op_num_threads = 1
        so.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
        so.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_BASIC
        self.session = ort.InferenceSession(str(g2p_onnx_path), so, providers=["CPUExecutionProvider"])

    @staticmethod
    def _is_edge(c: str) -> bool:
        return unicodedata.category(c)[0] in "PSZ" or c in "\u200b\u200c\u200d\ufeff"

    @classmethod
    def _strip(cls, w: str) -> str:
        i, j = 0, len(w)
        while i < j and cls._is_edge(w[i]):
            i += 1
        while j > i and cls._is_edge(w[j - 1]):
            j -= 1
        return w[i:j]

    @classmethod
    def _split_words(cls, text: str):
        out = []
        for raw in text.split():
            core = cls._strip(raw)
            if not core or not any(c.isalnum() for c in core):
                out.append((None, True, True))
                continue
            i = raw.find(core)
            out.append((core, i > 0, i + len(core) < len(raw)))
        return out

    @staticmethod
    def _contexts(words):
        res = []
        for i, (w, lead, trail) in enumerate(words):
            if w is None:
                res.append(None)
                continue
            before = (
                "#"
                if (i == 0 or lead or words[i - 1][0] is None or words[i - 1][2])
                else words[i - 1][0][-1].lower()
            )
            after = (
                "#"
                if (i == len(words) - 1 or trail or words[i + 1][0] is None or words[i + 1][1])
                else words[i + 1][0][0].lower()
            )
            res.append((before, after))
        return res

    def _num_hi(self, n: int) -> list[str]:
        t = self.numbers
        if n < 100:
            return [t[str(n)]]
        out: list[str] = []
        for div, name in ((10**7, "crore"), (10**5, "lakh"), (1000, "thousand")):
            if n >= div:
                out += self._num_hi(n // div) + [t[name]]
                n %= div
        if n >= 100:
            out.append(t[str(n // 100 * 100)])
            n %= 100
        if n:
            out.append(t[str(n)])
        return out

    def _model_batch(self, items: list[tuple[str, str, str]]) -> list[str]:
        """Run one batched CTC inference for all OOV words in a sentence."""
        if not items:
            return []
        ix, unk = self.index, self.index["<unk>"]
        rows = [
            [ix["<hi>"], ix.get(a, unk), ix["<s1>"]]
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

    def __call__(self, text: str) -> str:
        text = text.translate(self._DEVANAGARI_DIGITS).replace("«", "\u201c").replace("»", "\u201d")
        text = re.sub("[\u200b\u200c\u200d\ufeff]", "", text)
        text = re.sub(r"([।॥])(?=\S)", r"\1 ", text)
        text = re.sub(r"(\d)\s?%", lambda m: m.group(1) + " प्रतिशत", text)

        words = self._split_words(text)
        jobs, plan = [], []
        for raw, (core, _, _), ctx in zip(text.split(), words, self._contexts(words)):
            if core is None:
                plan.append((raw, None, ""))
                continue
            i = raw.find(core)
            parts = []
            for piece in re.findall(r"\d+|[^\d]+", core):
                if piece.isdigit():
                    parts.append(("number", piece))
                else:
                    piece = piece.strip("-.,/:")
                    if any(c.isalnum() for c in piece):
                        parts.append(("word", piece))
            ids = []
            for kind, piece in parts:
                if kind == "number":
                    if len(piece) < 10:
                        ids.append(("text", " ".join(self._num_hi(int(piece)))))
                    else:
                        ids.append(("text", " ".join(self.numbers[d] for d in piece)))
                else:
                    first = piece == parts[0][1]
                    last = piece == parts[-1][1]
                    jobs.append((piece, ctx[0] if first else "#", ctx[1] if last else "#"))
                    ids.append(("job", len(jobs) - 1))
            plan.append((raw[:i], ids, raw[i + len(core) :]))

        out = [self.ctx_lex.get(it) or self.word_lex.get(it[0]) for it in jobs]
        todo = [i for i, p in enumerate(out) if p is None]
        for i, p in zip(todo, self._model_batch([(jobs[i][1], jobs[i][0], jobs[i][2]) for i in todo])):
            out[i] = p

        final = []
        for lead, ids, trail in plan:
            if ids is None:
                final.append(lead)
            else:
                final.append(
                    lead + " ".join(x if kind == "text" else out[x] for kind, x in ids) + trail
                )
        return " ".join(final).replace("-", "")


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
    """Thread-safe singleton offline Hindi TTS engine locked to hf_alpha."""

    def __init__(
        self,
        assets_dir: str | pathlib.Path,
        intra_op_threads: int = 1,
        cache_max_bytes: int = 32 * 1024 * 1024,
        enable_warmup: bool = True,
    ):
        assets = pathlib.Path(assets_dir)
        self.vocab: dict[str, int] = json.loads((assets / "vocab.json").read_text(encoding="utf-8"))
        # G2P is ~1.3% of runtime, so 1 thread is always plenty here
        self.g2p = HindiG2P(assets / "g2p_hi.json.gz", assets / "g2p.onnx", threads=1)

        so = ort.SessionOptions()
        so.intra_op_num_threads = intra_op_threads
        so.inter_op_num_threads = 1
        so.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
        # Measured on CPU: ORT_ENABLE_BASIC loads ~42 ms faster than ALL with identical speed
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
        return [s for s in re.split(r"(?<=[.!?…])\s+|(?<=[।॥])\s*|\n+", text) if s.strip()]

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
            wav, _ = self._run_ids(ids, speed)
            parts.append(wav)
        return np.concatenate(parts) if parts else np.zeros(0, dtype=np.float32)

    def synthesize_wav(self, text: str, speed: float = 1.0, use_cache: bool = True) -> tuple[bytes, bool]:
        """Return (wav_bytes, cache_hit)."""
        norm = normalize_hindi_text(text)
        key = (norm, round(speed, 2))
        if use_cache:
            cached = self.cache.get(key)
            if cached is not None:
                return cached, True

        parts = [self.synthesize_sentence_float32(s, speed) for s in self.split_sentences(norm)]
        audio = np.concatenate(parts) if parts else np.zeros(0, dtype=np.float32)
        wav_bytes = pcm16_to_wav_bytes(float32_to_pcm16_bytes(audio))
        if use_cache:
            self.cache.put(key, wav_bytes)
        return wav_bytes, False

    def prepare_sentences(self, text: str) -> list[str]:
        return self.split_sentences(normalize_hindi_text(text))

    def synthesize_sentence_pcm16(self, sentence: str, speed: float = 1.0) -> bytes:
        return float32_to_pcm16_bytes(self.synthesize_sentence_float32(sentence, speed))

    def synthesize_with_timestamps(
        self, text: str, speed: float = 1.0
    ) -> tuple[bytes, list[dict[str, float | str]]]:
        """Requires bundle built with --timestamps."""
        if not self.has_timestamps:
            raise RuntimeError(
                "This ONNX bundle does not expose /Clip_output_0. "
                "Rebuild with: python scripts/build_hf_alpha_bundle.py --timestamps"
            )
        norm = normalize_hindi_text(text)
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
                parts.append(wav)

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
