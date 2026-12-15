/**
 * Type definitions for the dedicated 100% Local Microphone & STT (mic) submodule.
 * Covers local listener, on-device Faster-Whisper speech-to-text, wake word detection,
 * sentence assembly/validation, chat routing, and orchestrator state.
 */

export type MicState =
  | "disabled"
  | "idle"
  | "listening"
  | "collecting_command"
  | "transcribing"
  | "submitting";

export type MicErrorType =
  | "permission_denied"
  | "device_not_found"
  | "not_supported"
  | "network_error"
  | "auth_error"
  | "quota_exhausted"
  | "transcription_error"
  | "engine_error"
  | "unknown";

export interface MicError {
  type: MicErrorType;
  message: string;
  originalError?: unknown;
  timestamp: number;
}

export interface AudioCaptureChunk {
  blob: Blob;
  durationMs: number;
  timestamp: number;
  hasAudioEnergy: boolean;
  peakRms: number;
}

export interface TranscriptionWord {
  text: string;
  start: number;
  end: number;
  speaker_id?: string;
  type?: string;
  logprob?: number;
}

export interface TranscriptionResult {
  text: string;
  languageCode?: string;
  words?: TranscriptionWord[];
  durationMs: number;
  timestamp: number;
}

export interface WakeWordDetectionResult {
  detected: boolean;
  isNewActivation: boolean;
  wakeWord?: string;
  commandPart?: string;
  rawText: string;
}

export interface SentenceValidationResult {
  isValid: boolean;
  command: string;
  rawText: string;
  wordCount: number;
  reason?:
    | "empty"
    | "standalone_greeting"
    | "incomplete_fragment"
    | "non_english"
    | "valid_command";
}

export interface CommandSubmissionResult {
  success: boolean;
  sessionId: string;
  jobId: string;
  isNewSession: boolean;
  command: string;
  error?: string;
}

export interface MicListenerOptions {
  /**
   * Minimum energy threshold (0-100 scale, where rms * 100 = energy) above which
   * audio can trigger speech onset in a quiet room. Automatically adapts upward
   * above the measured ambient noise floor.
   * Default: 1.0.
   */
  energyThreshold?: number;

  /**
   * Maximum duration of a single utterance segment in milliseconds before a
   * safe low-energy split occurs (prevents chopping mid-word every few seconds).
   * Default: 18000 (18 seconds).
   */
  chunkIntervalMs?: number;

  /**
   * End-of-utterance pause in milliseconds required to finalize and dispatch an
   * audio segment to local Whisper.
   * Default: 1200 (1.2 seconds).
   */
  silenceThresholdMs?: number;

  /**
   * Pre-roll buffer kept before speech onset in milliseconds so leading
   * consonants (e.g. "M-" in "Mira") are not clipped.
   * Default: 500.
   */
  preRollMs?: number;
}

export interface WakeWordOptions {
  /**
   * Supported wake words (case-insensitive).
   * Default: ["mira", "mirror", "myra", "meera", ...].
   */
  wakeWords?: string[];
}

export interface SentenceProcessorOptions {
  /**
   * Total acoustic silence duration in milliseconds indicating the user has
   * finished speaking their complete command.
   * Default: 2400 (2.4 seconds).
   */
  silenceThresholdMs?: number;

  /**
   * Maximum words to consider when screening for incomplete 2-3 word fragments.
   * Default: 3.
   */
  fragmentMaxWords?: number;
}

