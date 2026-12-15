/**
 * Dedicated Text-to-Speech (TTS) & Playback Module (voice)
 * Independent from the Speech-to-Text module (modules/mic).
 * Uses MIRA Engine's 100% local offline Paradee ONNX engine locked to voice `hf_alpha`
 * (zero cloud API calls, zero API keys, zero browser SpeechSynthesis fallback).
 */

import { voiceQueueManager } from "./voiceQueueManager";

/**
 * High-level function that accepts text of any reasonable length
 * and manages the complete local Paradee (hf_alpha) TTS pipeline.
 */
export async function speakText(
  text: string,
  customId?: string
): Promise<string | null> {
  return await voiceQueueManager.submitResponse(text, customId);
}

// Module exports
export { canPlayVoice, isChatsRoute } from "./eligibility";
export { cleanTextForSpeech, chunkText } from "./textProcessor";
export { audioStorage } from "./audioStorage";
export {
  synthesizeWav,
  streamPcm,
  getTTSHealth,
  PARADEE_VOICE_ID,
  PARADEE_LANGUAGE,
  PARADEE_SAMPLE_RATE,
  PARADEE_MODEL_NAME,
  DEFAULT_TTS_SPEED,
} from "./ttsClient";
export { audioPlayer, AudioPlayer } from "./audioPlayer";
export { voiceQueueManager } from "./voiceQueueManager";
export { chatVoiceBridge } from "./chatVoiceBridge";
export { useVoiceQueue } from "./useVoiceQueue";
export { VoicePlaybackOverlay } from "./VoicePlaybackOverlay";

// Store & service exports
export { voiceService, type VoiceSnapshot } from "@/services/voice.service";
export { useVoiceStore, type VoiceState } from "@/store/useVoiceStore";
export { useVoiceSync } from "@/hooks/useVoiceSync";

// Types
export type {
  ResponseState,
  ChunkState,
  TextChunk,
  QueuedChunk,
  QueuedVoiceResponse,
  VoiceQueueSnapshot,
  ParadeeTTSOptions,
  ParadeeCacheStats,
  ParadeeTTSHealth,
} from "./types";
export type {
  VoiceKeysResponse,
  VoiceCurrentKeyUpdateRequest,
  VoiceConfig,
  VoiceConfigUpdateRequest,
  VoiceModel,
  VoiceModelUpdateRequest,
} from "@/services/vault.service";
