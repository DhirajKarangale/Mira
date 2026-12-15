from __future__ import annotations

from collections import deque
import logging
import re
import threading
import time
from typing import Any, Callable, Deque, Dict, List, Optional, Tuple
import numpy as np

try:
    import sounddevice as sd
    SOUNDDEVICE_AVAILABLE = True
except ImportError:
    SOUNDDEVICE_AVAILABLE = False
    sd = None

from .stt_service import stt_service

logger = logging.getLogger("mira.engine.voice_stt.native_mic")

DEFAULT_WAKE_WORDS = [
    "mira", "mirror", "myra", "meera", "mera", "mirra", "miira",
    "miera", "mirah", "meira", "mayra", "amira", "ameera",
    "neera", "nira", "mila", "mita", "mida", "mara", "mura",
    "marah", "mehra", "meer", "mir", "myrrh", "maria",
]

_SPLIT_WAKE_PATTERNS = [
    re.compile(r"\b(?:(?:hey|hi|hello|ok|okay)\s+)?(me\s+ra|me\s+raw|me\s+rah|mi\s+ra|mi\s+raw|mi\s+rah)\b", re.I),
]

_IDLE_STOP_PATTERNS = [
    re.compile(r"^(?:hey\s+|hi\s+|ok\s+|okay\s+)?(?:mira\s+)?(?:please\s+)?(?:stop|mute|quiet|quite|silence|shush|hush)$", re.I),
    re.compile(r"\b(?:stop\s+talking|stop\s+speaking|stop\s+reading|shut\s*up|be\s+quiet|mira\s+stop)\b", re.I),
]

_QUESTION_STARTERS = {"what", "whats", "where", "wheres", "how", "hows", "why", "who", "which"}


class NativeMicWorker:
    _instance: Optional[NativeMicWorker] = None

    def __init__(
        self,
        sample_rate: int = 16000,
        energy_threshold: float = 0.012,
        silence_threshold_s: float = 1.2,
        command_finalize_silence_s: float = 2.4,
        max_segment_s: float = 18.0,
        pre_roll_blocks: int = 4,
    ):
        self.sample_rate = sample_rate
        self.energy_threshold = energy_threshold
        self.silence_threshold_s = silence_threshold_s
        self.command_finalize_silence_s = command_finalize_silence_s
        self.max_segment_s = max_segment_s
        self.pre_roll_blocks = pre_roll_blocks

        self.stream: Optional[Any] = None
        self.is_running = False
        self._thread: Optional[threading.Thread] = None
        self._stop_event = threading.Event()
        self._state_lock = threading.Lock()

        # Audio accumulation state
        self._pre_roll: Deque[np.ndarray] = deque(maxlen=pre_roll_blocks)
        self._audio_buffer: List[np.ndarray] = []
        self._noise_floor = 0.004
        self._is_speaking = False
        self._last_speech_time = 0.0
        self._speech_start_time = 0.0
        self._active_speech_blocks = 0

        # Command collection state
        self.is_collecting_command = False
        self.collected_segments: List[str] = []
        self._wake_detected_at = 0.0
        self._idle_wake_timeout_s = 15.0

        # Event callbacks
        self._event_callbacks: List[Callable[[Dict[str, Any]], None]] = []

    @classmethod
    def get_instance(cls) -> NativeMicWorker:
        if cls._instance is None:
            cls._instance = NativeMicWorker()
        return cls._instance

    def add_event_listener(self, callback: Callable[[Dict[str, Any]], None]) -> Callable[[], None]:
        self._event_callbacks.append(callback)

        def remove():
            if callback in self._event_callbacks:
                self._event_callbacks.remove(callback)

        return remove

    def _broadcast_event(self, event_data: Dict[str, Any]) -> None:
        for cb in list(self._event_callbacks):
            try:
                cb(event_data)
            except Exception as e:
                logger.debug(f"[NativeMic] Error in event listener: {e}")

    def is_active(self) -> bool:
        return self.is_running and self.stream is not None

    def get_device_info(self) -> Dict[str, Any]:
        if not SOUNDDEVICE_AVAILABLE or sd is None:
            return {"available": False, "error": "sounddevice not installed"}
        try:
            default_in = sd.default.device[0]
            devices = sd.query_devices()
            device_name = devices[default_in]["name"] if 0 <= default_in < len(devices) else "Default"
            return {
                "available": True,
                "default_device_index": default_in,
                "device_name": device_name,
                "sample_rate": self.sample_rate,
                "is_running": self.is_running,
            }
        except Exception as e:
            return {"available": False, "error": str(e)}

    def start(self) -> bool:
        if self.is_running:
            return True
        if not SOUNDDEVICE_AVAILABLE or sd is None:
            logger.error("[NativeMic] Cannot start native mic: sounddevice is not installed.")
            return False

        if not stt_service.is_ready():
            stt_service.initialize()

        self._stop_event.clear()
        self.is_running = True
        with self._state_lock:
            self.is_collecting_command = False
            self.collected_segments.clear()
            self._pre_roll.clear()
            self._audio_buffer.clear()
            self._is_speaking = False
            self._active_speech_blocks = 0
            self._last_speech_time = time.time()
            self._wake_detected_at = 0.0

        self._thread = threading.Thread(target=self._run_mic_loop, daemon=True, name="NativeMicThread")
        self._thread.start()
        logger.info("[NativeMic] Native OS microphone recording thread started.")
        self._broadcast_event({"type": "mic_state", "state": "listening"})
        return True

    def stop(self) -> bool:
        if not self.is_running:
            return True
        self.is_running = False
        self._stop_event.set()

        if self.stream is not None:
            try:
                self.stream.stop()
                self.stream.close()
            except Exception as e:
                logger.debug(f"[NativeMic] Stream close error: {e}")
            self.stream = None

        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=1.5)
        self._thread = None

        with self._state_lock:
            self.is_collecting_command = False
            self.collected_segments.clear()
            self._pre_roll.clear()
            self._audio_buffer.clear()
            self._is_speaking = False
            self._active_speech_blocks = 0

        logger.info("[NativeMic] Native OS microphone recording stopped.")
        self._broadcast_event({"type": "mic_state", "state": "disabled"})
        return True

    def _run_mic_loop(self) -> None:
        block_size = 2048  # ~128ms per block at 16kHz
        try:
            self.stream = sd.InputStream(
                samplerate=self.sample_rate,
                channels=1,
                dtype="float32",
                blocksize=block_size,
            )
            self.stream.start()

            while not self._stop_event.is_set():
                audio_block, overflowed = self.stream.read(block_size)
                if overflowed:
                    logger.debug("[NativeMic] Audio buffer overflowed.")

                self._process_audio_block(audio_block.flatten())

        except Exception as e:
            logger.error(f"[NativeMic] Exception in native mic loop: {e}", exc_info=True)
        finally:
            if self.stream:
                try:
                    self.stream.stop()
                    self.stream.close()
                except Exception:
                    pass
                self.stream = None
            self.is_running = False

    def _current_thresholds(self) -> Tuple[float, float]:
        onset = max(self.energy_threshold, min(0.075, self._noise_floor * 2.8 + 0.004))
        sustain = onset * 0.6
        return onset, sustain

    def _process_audio_block(self, block: np.ndarray) -> None:
        rms = float(np.sqrt(np.mean(block ** 2)))
        now = time.time()
        onset_thresh, sustain_thresh = self._current_thresholds()
        active = rms >= (sustain_thresh if self._is_speaking else onset_thresh)

        if active:
            if not self._is_speaking:
                self._is_speaking = True
                self._speech_start_time = now
                self._active_speech_blocks = 0
                self._audio_buffer.extend(self._pre_roll)
                self._pre_roll.clear()
                logger.debug(f"[NativeMic] Speech detected (RMS: {rms:.4f}, onset: {onset_thresh:.4f})")
            self._last_speech_time = now
            self._active_speech_blocks += 1
            self._audio_buffer.append(block)

            if (now - self._speech_start_time) >= self.max_segment_s:
                self._handle_speech_segment()
                self._audio_buffer.clear()
                self._active_speech_blocks = 0
                self._speech_start_time = now
            return

        # Silence frame
        if self._is_speaking:
            self._audio_buffer.append(block)
            silence_duration = now - self._last_speech_time
            if silence_duration >= self.silence_threshold_s:
                self._is_speaking = False
                self._handle_speech_segment()
                self._audio_buffer.clear()
                self._active_speech_blocks = 0
        else:
            if rms < self._noise_floor:
                self._noise_floor = self._noise_floor * 0.88 + rms * 0.12
            elif rms <= self._noise_floor * 2.2:
                self._noise_floor = self._noise_floor * 0.98 + rms * 0.02
            self._noise_floor = max(0.001, min(0.035, self._noise_floor))
            self._pre_roll.append(block)
            self._check_command_finalization(now)

    def _check_command_finalization(self, now: float) -> None:
        with self._state_lock:
            if not self.is_collecting_command or self._is_speaking or self._audio_buffer:
                return
            silence_s = now - self._last_speech_time
            if self.collected_segments and silence_s >= self.command_finalize_silence_s:
                self._evaluate_command_submission()
            elif (
                not self.collected_segments
                and self._wake_detected_at > 0
                and (now - self._wake_detected_at) >= self._idle_wake_timeout_s
                and silence_s >= self._idle_wake_timeout_s
            ):
                logger.info("[NativeMic] Wake word armed timeout elapsed with no command. Resetting.")
                self.is_collecting_command = False
                self.collected_segments.clear()
                self._wake_detected_at = 0.0

    def _handle_speech_segment(self) -> None:
        if not self._audio_buffer or self._active_speech_blocks < 2:
            return

        full_audio = np.concatenate(self._audio_buffer)
        duration_s = len(full_audio) / self.sample_rate
        if duration_s < 0.3:
            return

        try:
            result = stt_service.transcribe_audio(full_audio, language="en")
            raw_text = result.get("text", "").strip()
            if not raw_text:
                return

            logger.info(f"[NativeMic] Heard: \"{raw_text}\"")
            self._process_transcription(raw_text)
        except Exception as e:
            logger.error(f"[NativeMic] Transcription error: {e}", exc_info=True)

    def _is_stop_command(self, text: str) -> bool:
        cleaned = re.sub(r"[^a-z0-9\s]", " ", text.lower())
        cleaned = re.sub(r"\s+", " ", cleaned).strip()
        if not cleaned:
            return False
        words = cleaned.split()
        if len(words) > 5 or words[0] in _QUESTION_STARTERS:
            return False
        return any(p.search(cleaned) for p in _IDLE_STOP_PATTERNS)

    def _process_transcription(self, text: str) -> None:
        clean = text.strip()
        if self._is_stop_command(clean):
            logger.info(f"[NativeMic] Voice stop command detected: \"{clean}\"")
            with self._state_lock:
                self.is_collecting_command = False
                self.collected_segments.clear()
                self._wake_detected_at = 0.0
            self._broadcast_event({"type": "stop_playback", "command": clean})
            return

        wake_detected, command_part = self._detect_wake_word(clean)

        with self._state_lock:
            if wake_detected and not self.is_collecting_command:
                self.is_collecting_command = True
                self._wake_detected_at = time.time()
                self._broadcast_event({
                    "type": "wake_word_detected",
                    "wake_word": "Mira",
                    "command_part": command_part,
                })
                if command_part:
                    self.collected_segments.append(command_part)
            elif self.is_collecting_command:
                segment = command_part if wake_detected else clean
                if segment:
                    self.collected_segments.append(segment)
                else:
                    logger.debug(f"[NativeMic] Ignored repeated wake word without command: \"{clean}\"")
            else:
                logger.debug(f"[NativeMic] Ignored speech prior to wake word: \"{clean}\"")

    def _strip_leading_wake_and_punct(self, text: str) -> str:
        result = text.strip()
        changed = True
        while changed:
            changed = False
            stripped = re.sub(r"^(?:['\u2019]s\b\s*|[,.:;!?]+\s*|[\-\u2013\u2014]+(?:\s+|$))", "", result, flags=re.I).strip()
            if stripped != result:
                result = stripped
                changed = True
            stripped = re.sub(r"^(?:hey|hi|hello|ok|okay)\s+", "", result, flags=re.I).strip()
            if stripped != result:
                result = stripped
                changed = True
            for w in DEFAULT_WAKE_WORDS:
                next_val = re.sub(rf"^{re.escape(w)}\b", "", result, flags=re.I).strip()
                if next_val != result:
                    result = next_val
                    changed = True
            for sp in _SPLIT_WAKE_PATTERNS:
                leading = re.compile(rf"^{sp.pattern}", re.I)
                next_val = leading.sub("", result).strip()
                if next_val != result:
                    result = next_val
                    changed = True
        return result

    def _detect_wake_word(self, text: str) -> Tuple[bool, str]:
        lower = text.lower()
        for w in DEFAULT_WAKE_WORDS:
            pattern = rf"\b(?:hey\s+|hi\s+|hello\s+|ok\s+|okay\s+)?{re.escape(w)}\b"
            match = re.search(pattern, lower)
            if match:
                command_part = self._strip_leading_wake_and_punct(text[match.end():])
                return True, command_part
        for sp in _SPLIT_WAKE_PATTERNS:
            match = sp.search(text)
            if match:
                command_part = self._strip_leading_wake_and_punct(text[match.end():])
                return True, command_part
        return False, ""

    def _evaluate_command_submission(self) -> None:
        full_command = " ".join(self.collected_segments).strip()
        self.is_collecting_command = False
        self.collected_segments.clear()
        self._wake_detected_at = 0.0

        if not full_command:
            return

        lower = full_command.lower().rstrip(".!?")
        if lower in ["hi", "hello", "hey", "good morning", "good evening", "howdy", "yo"]:
            logger.info(f"[NativeMic] Ignored standalone greeting: \"{full_command}\"")
            return

        logger.info(f"[NativeMic] Confirmed valid command from native OS mic: \"{full_command}\"")

        self._broadcast_event({
            "type": "command_submitted",
            "command": full_command,
            "timestamp": time.time(),
        })


native_mic = NativeMicWorker.get_instance()
