/**
 * Dedicated Speech-to-Text (STT) & Microphone Module (mic)
 * Independent from the Text-to-Speech module (modules/voice).
 * Captures microphone audio, orchestrates pluggable STT providers (Browser Web Speech,
 * local Faster-Whisper, ElevenLabs Scribe), detects wake words ("Mira"),
 * filters greetings/fragments, and routes recognized commands to MIRA's chat system.
 */

// Core classes and singletons
export { MicListener, micListener } from "./listener";
export { ElevenLabsSTT, elevenLabsSTT } from "./speechToText";
// Dedicated Speech-to-Text Providers
export * from "./providers";
export { voiceToTextService, VoiceToTextService } from "./voiceToTextService";
export { WakeWordDetector, wakeWordDetector, DEFAULT_WAKE_WORDS } from "./wakeWordDetector";
export { SentenceProcessor, sentenceProcessor, DEFAULT_SILENCE_THRESHOLD_MS } from "./sentenceProcessor";
export { ChatRouter, chatRouter } from "./chatRouter";
export { MicManager, micManager } from "./micManager";
export {
  NOOP_PLAYBACK_COORDINATOR,
  type PlaybackCoordinator,
} from "./playbackCoordinator";

// React Hook
export { useMicSync } from "./useMicSync";

// Types
export type {
  MicState,
  MicErrorType,
  MicError,
  AudioCaptureChunk,
  TranscriptionWord,
  TranscriptionResult,
  WakeWordDetectionResult,
  SentenceValidationResult,
  CommandSubmissionResult,
  MicListenerOptions,
  WakeWordOptions,
  SentenceProcessorOptions,
} from "./types";

