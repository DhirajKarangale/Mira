from __future__ import annotations

import io
import logging
import os
import re
import threading
import time
import wave
from typing import Any, Dict, List, Optional, Tuple, Union
import numpy as np

try:
    from faster_whisper import WhisperModel
    FASTER_WHISPER_AVAILABLE = True
except ImportError:
    FASTER_WHISPER_AVAILABLE = False
    WhisperModel = None

logger = logging.getLogger("mira.engine.voice_stt.service")

PREFERRED_MODEL_CANDIDATES: Tuple[str, ...] = ("small", "small.en", "base", "base.en", "tiny.en")
DEFAULT_INITIAL_PROMPT = (
    "Mira, hey Mira. What is the weather, forecast, temperature, time, date, or news today? "
    "Open, close, search, tell me, explain."
)
DEFAULT_HOTWORDS = "Mira"
_PROFILE_HINT_TTL_S = 60.0

# Common Whisper hallucinations emitted during silence or background noise.
# Only discarded when paired with elevated no_speech_prob so real user speech
# like "thank you" is preserved.
_SILENCE_HALLUCINATIONS = {
    "thank you",
    "thank you.",
    "thank you for watching",
    "thank you for watching.",
    "thanks for watching",
    "thanks for watching.",
    "thank you so much for watching",
    "thank you so much for watching.",
    "you",
    "you.",
    "bye",
    "bye.",
    "okay",
    "ok",
    "hmm",
    "uh",
    "um",
    "subtitle",
    "subtitles",
    "subtitles by the amara.org community",
}

_SOUND_CUE_PATTERN = re.compile(r"\[[^\]]*\]|\([^)]*\)|\*[^*]*\*|[♪♫]+")


def _clean_transcript_text(text: str) -> str:
    cleaned = _SOUND_CUE_PATTERN.sub(" ", text or "")
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned


def _normalize_audio_signal(samples: np.ndarray) -> np.ndarray:
    """
    Removes DC offset and gently normalizes quiet/loud speech peaks to 0.85
    (capped at 10x gain so near-silence is never boosted into loud noise).
    """
    if samples.size == 0:
        return samples
    audio = samples.astype(np.float32, copy=True)
    audio -= float(np.mean(audio))
    peak = float(np.max(np.abs(audio)))
    if 0.008 < peak < 0.78:
        gain = min(10.0, 0.85 / peak)
        audio *= gain
    elif peak > 1.0:
        audio /= peak
    return np.clip(audio, -1.0, 1.0)


def _decode_pcm_wav_bytes(data: bytes) -> Optional[np.ndarray]:
    """
    Fast path for standard uncompressed 16-bit PCM WAV bytes from the client.
    Returns mono float32 samples only if sample rate is already 16 kHz; otherwise None
    so PyAV/faster-whisper handles resampling cleanly.
    """
    if len(data) < 44 or data[:4] != b"RIFF" or data[8:12] != b"WAVE":
        return None
    try:
        with wave.open(io.BytesIO(data), "rb") as wf:
            if wf.getnchannels() != 1 or wf.getsampwidth() != 2 or wf.getframerate() != 16000:
                return None
            frames = wf.readframes(wf.getnframes())
            if not frames:
                return None
            return np.frombuffer(frames, dtype=np.int16).astype(np.float32) / 32768.0
    except Exception:
        return None


def _dedupe_terms(terms: List[str]) -> List[str]:
    seen = set()
    out: List[str] = []
    for raw in terms:
        term = re.sub(r"\s+", " ", (raw or "").strip())
        if not term:
            continue
        key = term.lower()
        if key in seen:
            continue
        seen.add(key)
        out.append(term)
    return out


class LocalSTTService:
    _instance: Optional[LocalSTTService] = None

    def __init__(
        self,
        model_size: Optional[str] = None,
        device: Optional[str] = None,
        compute_type: Optional[str] = None,
    ):
        env_model = (os.getenv("MIRA_STT_MODEL") or "").strip()
        self.requested_model_size = (model_size or env_model or "").strip() or None
        self.model_size = self.requested_model_size or "tiny.en"
        self.device = (device or os.getenv("MIRA_STT_DEVICE") or "cpu").strip()
        self.compute_type = (compute_type or os.getenv("MIRA_STT_COMPUTE_TYPE") or "int8").strip()
        self.cpu_threads = int(
            os.getenv("MIRA_STT_CPU_THREADS") or min(6, max(2, (os.cpu_count() or 4) // 2))
        )
        self.initial_prompt = (
            os.getenv("MIRA_STT_INITIAL_PROMPT") or DEFAULT_INITIAL_PROMPT
        ).strip() or None
        self.hotwords = (os.getenv("MIRA_STT_HOTWORDS") or DEFAULT_HOTWORDS).strip() or None
        self.extra_hotwords = [
            w.strip()
            for w in (os.getenv("MIRA_STT_EXTRA_HOTWORDS") or "").split(",")
            if w.strip()
        ]
        self.default_beam_size = max(1, int(os.getenv("MIRA_STT_BEAM_SIZE") or "5"))
        self.model: Optional[WhisperModel] = None
        self._is_loading = False
        self._transcribe_lock = threading.Lock()
        self._cached_profile_hints: Tuple[Optional[str], Optional[str]] = (self.initial_prompt, self.hotwords)
        self._profile_hints_ts = 0.0

    @classmethod
    def get_instance(cls) -> LocalSTTService:
        if cls._instance is None:
            cls._instance = LocalSTTService()
        return cls._instance

    def _get_context_hints(self) -> Tuple[Optional[str], Optional[str]]:
        """
        Builds initial_prompt and hotwords enriched with the user's configured Vault
        location (city/state/country) and name so small local models like tiny.en
        accurately recognize local proper nouns without hardcoding them.
        """
        now = time.time()
        if self._profile_hints_ts > 0 and (now - self._profile_hints_ts) < _PROFILE_HINT_TTL_S:
            return self._cached_profile_hints

        profile: Dict[str, Any] = {}
        try:
            import config as engine_config  # type: ignore
            if hasattr(engine_config, "CONFIG"):
                profile = engine_config.CONFIG.get_user_profile() or {}
        except Exception as err:
            logger.debug(f"[LocalSTT] Could not load user profile hints: {err}")

        city = str(profile.get("city") or "").strip()
        state = str(profile.get("state") or "").strip()
        country = str(profile.get("country") or "").strip()
        user_name = str(profile.get("user_name") or "").strip()

        base_hotwords = [
            w.strip() for w in (self.hotwords or "").split(",") if w.strip()
        ]
        hotword_terms = _dedupe_terms(
            base_hotwords + [city, state, country, user_name] + self.extra_hotwords
        )
        effective_hotwords = ", ".join(hotword_terms) if hotword_terms else None

        prompt_parts: List[str] = []
        if self.initial_prompt:
            prompt_parts.append(self.initial_prompt)
        location_terms = _dedupe_terms([city, state, country])
        if location_terms:
            prompt_parts.append(f"Location: {', '.join(location_terms)}.")
        if user_name:
            prompt_parts.append(f"User: {user_name}.")
        if self.extra_hotwords:
            prompt_parts.append(f"Terms: {', '.join(_dedupe_terms(self.extra_hotwords))}.")
        effective_prompt = " ".join(prompt_parts).strip() or None

        self._cached_profile_hints = (effective_prompt, effective_hotwords)
        self._profile_hints_ts = now
        if location_terms or user_name:
            logger.info(
                f"[LocalSTT] Updated context hints from user profile (hotwords={effective_hotwords!r})."
            )
        return self._cached_profile_hints

    def _candidate_models(self) -> List[str]:
        if self.requested_model_size:
            candidates = [self.requested_model_size]
            for fallback in PREFERRED_MODEL_CANDIDATES:
                if fallback not in candidates:
                    candidates.append(fallback)
            return candidates
        return list(PREFERRED_MODEL_CANDIDATES)

    def _try_load_model(self, size: str, local_files_only: bool) -> WhisperModel:
        return WhisperModel(
            size,
            device=self.device,
            compute_type=self.compute_type,
            cpu_threads=self.cpu_threads,
            local_files_only=local_files_only,
        )

    def initialize(self) -> bool:
        if self.model is not None:
            return True
        if not FASTER_WHISPER_AVAILABLE:
            logger.error("[LocalSTT] faster-whisper is not installed.")
            return False

        if self._is_loading:
            return False

        try:
            self._is_loading = True
            start_t = time.time()
            candidates = self._candidate_models()
            last_err: Optional[Exception] = None

            # 1. Strictly offline first: pick the best locally cached model.
            for candidate in candidates:
                try:
                    logger.info(
                        f"[LocalSTT] Checking local faster-whisper cache for '{candidate}' "
                        f"on {self.device} ({self.compute_type}, threads={self.cpu_threads})..."
                    )
                    self.model = self._try_load_model(candidate, local_files_only=True)
                    self.model_size = candidate
                    elapsed = time.time() - start_t
                    logger.info(
                        f"[LocalSTT] Model '{self.model_size}' loaded offline in {elapsed:.2f}s."
                    )
                    return True
                except Exception as local_err:
                    last_err = local_err
                    logger.debug(f"[LocalSTT] Model '{candidate}' not in local cache: {local_err}")

            # 2. Optional one-time download only when explicitly allowed.
            if os.getenv("ALLOW_STT_DOWNLOAD", "0") == "1":
                target = self.requested_model_size or "base.en"
                logger.warning(
                    f"[LocalSTT] No cached model found; ALLOW_STT_DOWNLOAD=1 set, "
                    f"downloading '{target}' once..."
                )
                self.model = self._try_load_model(target, local_files_only=False)
                self.model_size = target
                elapsed = time.time() - start_t
                logger.info(f"[LocalSTT] Model '{self.model_size}' downloaded and loaded in {elapsed:.2f}s.")
                return True

            raise RuntimeError(
                f"No faster-whisper model from {candidates} is cached locally. "
                "Cache one once (or set ALLOW_STT_DOWNLOAD=1) for offline operation."
            ) from last_err
        except Exception as e:
            logger.error(f"[LocalSTT] Failed to load faster-whisper model: {e}", exc_info=True)
            return False
        finally:
            self._is_loading = False

    def is_ready(self) -> bool:
        return self.model is not None

    def _should_skip_segment(self, segment: Any, cleaned_text: str) -> bool:
        if not cleaned_text:
            return True

        no_speech_prob = float(getattr(segment, "no_speech_prob", 0.0) or 0.0)
        avg_logprob = float(getattr(segment, "avg_logprob", 0.0) or 0.0)
        compression_ratio = float(getattr(segment, "compression_ratio", 1.0) or 1.0)

        if compression_ratio > 2.4:
            logger.info(
                f"[LocalSTT] Dropped repetitive segment (compression={compression_ratio:.2f}): \"{cleaned_text}\""
            )
            return True

        if no_speech_prob > 0.85 and avg_logprob < -0.9:
            logger.info(
                f"[LocalSTT] Dropped low-speech segment (no_speech={no_speech_prob:.2f}, logprob={avg_logprob:.2f}): \"{cleaned_text}\""
            )
            return True

        if avg_logprob < -1.65:
            logger.info(
                f"[LocalSTT] Dropped low-confidence segment (logprob={avg_logprob:.2f}): \"{cleaned_text}\""
            )
            return True

        lower = cleaned_text.lower().strip()
        if no_speech_prob > 0.45 and lower in _SILENCE_HALLUCINATIONS:
            logger.info(
                f"[LocalSTT] Dropped likely silence hallucination (no_speech={no_speech_prob:.2f}): \"{cleaned_text}\""
            )
            return True

        return False

    def transcribe_audio(
        self,
        audio_input: Union[bytes, io.BytesIO, np.ndarray, str],
        language: str = "en",
        beam_size: Optional[int] = None,
        vad_filter: bool = True,
        initial_prompt: Optional[str] = None,
        hotwords: Optional[str] = None,
        word_timestamps: bool = False,
    ) -> Dict[str, Any]:
        """
        Transcribes audio 100% locally from bytes, numpy float32 array, or file path.
        Returns dict with text, language, words, and duration_ms.
        """
        if not self.is_ready():
            success = self.initialize()
            if not success or self.model is None:
                raise RuntimeError("Local STT model is not loaded or faster-whisper unavailable.")

        t_start = time.time()
        audio_source: Union[bytes, io.BytesIO, np.ndarray, str]
        if isinstance(audio_input, np.ndarray):
            audio_source = _normalize_audio_signal(audio_input)
        elif isinstance(audio_input, bytes):
            decoded_pcm = _decode_pcm_wav_bytes(audio_input)
            audio_source = _normalize_audio_signal(decoded_pcm) if decoded_pcm is not None else io.BytesIO(audio_input)
        else:
            audio_source = audio_input

        effective_beam = beam_size if beam_size is not None else self.default_beam_size
        ctx_prompt, ctx_hotwords = self._get_context_hints()
        effective_prompt = ctx_prompt if initial_prompt is None else initial_prompt
        effective_hotwords = ctx_hotwords if hotwords is None else hotwords

        vad_params = dict(
            threshold=0.28,
            min_speech_duration_ms=80,
            min_silence_duration_ms=700,
            speech_pad_ms=450,
        )

        try:
            with self._transcribe_lock:
                transcribe_kwargs: Dict[str, Any] = dict(
                    beam_size=effective_beam,
                    best_of=max(effective_beam, 5),
                    language=language,
                    vad_filter=vad_filter,
                    vad_parameters=vad_params,
                    condition_on_previous_text=False,
                    temperature=(0.0, 0.2),
                    no_speech_threshold=0.75,
                    log_prob_threshold=-1.4,
                    compression_ratio_threshold=2.4,
                    word_timestamps=word_timestamps,
                )
                if effective_prompt:
                    transcribe_kwargs["initial_prompt"] = effective_prompt
                if effective_hotwords:
                    transcribe_kwargs["hotwords"] = effective_hotwords

                segments, info = self.model.transcribe(audio_source, **transcribe_kwargs)

                text_segments: List[str] = []
                words_list: List[Dict[str, Any]] = []
                seg_meta: List[str] = []
                for segment in segments:
                    cleaned_seg = _clean_transcript_text(segment.text)
                    seg_meta.append(
                        f"ns={float(getattr(segment, 'no_speech_prob', 0.0) or 0.0):.2f},"
                        f"lp={float(getattr(segment, 'avg_logprob', 0.0) or 0.0):.2f}"
                    )
                    if self._should_skip_segment(segment, cleaned_seg):
                        continue
                    text_segments.append(cleaned_seg)
                    if word_timestamps and hasattr(segment, "words") and segment.words:
                        for w in segment.words:
                            words_list.append({
                                "word": w.word,
                                "start": w.start,
                                "end": w.end,
                                "probability": getattr(w, "probability", 1.0),
                            })

            full_text = _clean_transcript_text(" ".join(text_segments))

            duration_ms = int((time.time() - t_start) * 1000)
            meta_str = f" [{'; '.join(seg_meta)}]" if seg_meta else ""
            logger.info(
                f"[LocalSTT] Transcribed ({duration_ms}ms, model={self.model_size}, lang={info.language}){meta_str}: \"{full_text}\""
            )

            return {
                "text": full_text,
                "language": info.language or language,
                "duration_ms": duration_ms,
                "words": words_list,
                "model": f"faster-whisper-{self.model_size}",
            }
        except Exception as e:
            logger.error(f"[LocalSTT] Transcription failed: {e}", exc_info=True)
            raise


stt_service = LocalSTTService.get_instance()
