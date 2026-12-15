from __future__ import annotations

import json
import pathlib
import re
from typing import Iterator

import numpy as np
import onnxruntime as ort

from .alignment import _Token, _pair_tokens, _spread, _text_words, _word_times
from .audio_utils import float32_to_pcm16_bytes, pcm16_to_wav_bytes, smooth_sentence_audio
from .cache import ByteBoundedLRUCache
from .constants import DURATIONS_OUTPUT, MAX_PHONEMES, SAMPLE_RATE, SENTENCE_PAUSE_MS
from .g2p import EnglishG2P
from .text_normalizer import normalize_english_text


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
