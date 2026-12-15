/**
 * Text-to-Speech (Paradee hf_alpha) Submodule Types
 */

export type ResponseState =
  | "queued"
  | "generating"
  | "playing"
  | "completed"
  | "cancelled"
  | "failed";

export type ChunkState =
  | "pending"
  | "generating"
  | "ready"
  | "playing"
  | "completed"
  | "failed"
  | "cancelled";

export interface TextChunk {
  id: string;
  responseId: string;
  orderIndex: number;
  text: string;
}

export interface QueuedChunk extends TextChunk {
  state: ChunkState;
  audioBlob?: Blob;
  audioUrl?: string;
  error?: string;
}

export interface QueuedVoiceResponse {
  id: string;
  originalText: string;
  cleanText: string;
  chunks: QueuedChunk[];
  state: ResponseState;
  currentChunkIndex: number;
  createdAt: number;
  startedAt?: number;
  finishedAt?: number;
  error?: string;
  hasNotifiedError?: boolean;
}

export interface VoiceQueueSnapshot {
  currentResponse: QueuedVoiceResponse | null;
  pendingResponses: QueuedVoiceResponse[];
  interResponseDelayMs: number;
  isPaused: boolean;
  totalInQueue: number;
}

export interface ParadeeTTSOptions {
  speed?: number;
  useCache?: boolean;
  signal?: AbortSignal;
}

export interface ParadeeCacheStats {
  entries: number;
  bytes: number;
  max_bytes: number;
  hits: number;
  misses: number;
  hit_rate: number;
}

export interface ParadeeTTSHealth {
  status: string;
  engine: string;
  voice: string;
  language?: string;
  sample_rate: number;
  timestamps_enabled: boolean;
  cache: ParadeeCacheStats;
}
