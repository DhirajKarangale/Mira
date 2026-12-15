/**
 * Local Offline Paradee TTS Client (voice: hf_alpha)
 *
 * Talks exclusively to MIRA Engine's local Paradee ONNX endpoints:
 *   - GET  /tts/health
 *   - POST /tts         (raw audio/wav bytes, LRU-cached)
 *   - POST /tts/stream  (raw s16le mono PCM @ 24 kHz, sentence-by-sentence)
 *
 * Zero API keys, zero cloud calls, zero browser SpeechSynthesis fallback.
 */

import { SERVICE_ENDPOINTS } from "@/lib/api";
import type { ParadeeTTSHealth, ParadeeTTSOptions } from "./types";

export const PARADEE_VOICE_ID = "hf_alpha";
export const PARADEE_LANGUAGE = "en-us";
export const PARADEE_SAMPLE_RATE = 24_000;
export const PARADEE_MODEL_NAME = "Paradee-8M-v1.3 (INT8, ONNX)";
export const DEFAULT_TTS_SPEED = 1.0;

function getEngineBaseUrl(): string {
  return (SERVICE_ENDPOINTS.engine || "http://127.0.0.1:9007").replace(/\/+$/, "");
}

function clampSpeed(speed?: number): number {
  if (typeof speed !== "number" || !Number.isFinite(speed)) {
    return DEFAULT_TTS_SPEED;
  }
  return Math.max(0.5, Math.min(2.0, speed));
}

/**
 * Checks local Paradee TTS health and LRU cache stats.
 */
export async function getTTSHealth(signal?: AbortSignal): Promise<ParadeeTTSHealth> {
  const response = await fetch(`${getEngineBaseUrl()}/tts/health`, {
    method: "GET",
    headers: { Accept: "application/json" },
    signal,
  });

  if (!response.ok) {
    throw new Error(`Paradee TTS health check failed (HTTP ${response.status}).`);
  }

  return (await response.json()) as ParadeeTTSHealth;
}

/**
 * Synthesizes text via local Paradee hf_alpha and returns a WAV Blob.
 */
export async function synthesizeWav(
  text: string,
  options: ParadeeTTSOptions = {}
): Promise<Blob> {
  const trimmed = (text || "").trim();
  if (!trimmed) {
    throw new Error("Cannot synthesize empty text.");
  }

  const response = await fetch(`${getEngineBaseUrl()}/tts`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      Accept: "audio/wav",
    },
    body: JSON.stringify({
      text: trimmed,
      speed: clampSpeed(options.speed),
      use_cache: options.useCache ?? true,
    }),
    signal: options.signal,
  });

  if (!response.ok) {
    const errText = await response.text().catch(() => "");
    throw new Error(
      `Paradee TTS failed (HTTP ${response.status}): ${errText || response.statusText}`
    );
  }

  return await response.blob();
}

/**
 * Opens a low-latency raw s16le mono PCM (24 kHz) stream from POST /tts/stream.
 */
export async function streamPcm(
  text: string,
  options: ParadeeTTSOptions = {}
): Promise<Response> {
  const trimmed = (text || "").trim();
  if (!trimmed) {
    throw new Error("Cannot synthesize empty text.");
  }

  const response = await fetch(`${getEngineBaseUrl()}/tts/stream`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
    },
    body: JSON.stringify({
      text: trimmed,
      speed: clampSpeed(options.speed),
      use_cache: false,
    }),
    signal: options.signal,
  });

  if (!response.ok) {
    const errText = await response.text().catch(() => "");
    throw new Error(
      `Paradee TTS stream failed (HTTP ${response.status}): ${errText || response.statusText}`
    );
  }

  return response;
}
