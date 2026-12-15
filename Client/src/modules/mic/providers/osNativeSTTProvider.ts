/**
 * OS Native Speech-to-Text Provider (100% Local On-Device Neural STT)
 *
 * Runs strictly on the local host via MIRA Engine (Faster-Whisper tiny.en).
 * - Zero external API keys, zero cloud calls, complete privacy.
 * - Uses dynamic SERVICE_ENDPOINTS.engine resolution (no hardcoded ports).
 * - Strictly English language ("en").
 * - Connects to host OS microphone event stream (<engine>/voice/stt/events).
 */

import { SERVICE_ENDPOINTS } from "@/lib/api";
import type {
  IVoiceToTextProvider,
  VoiceToTextResult,
  VoiceToTextCallback,
  VoiceToTextErrorCallback,
} from "./types";

function getEngineHttpBase(): string {
  return (SERVICE_ENDPOINTS.engine || "http://127.0.0.1:9007").replace(/\/+$/, "");
}

function getEngineWsUrl(path: string): string {
  const base = getEngineHttpBase();
  try {
    const url = new URL(base);
    const protocol = url.protocol === "https:" ? "wss:" : "ws:";
    const host = url.hostname || "127.0.0.1";
    const port = url.port || (url.protocol === "https:" ? "443" : "9007");
    return `${protocol}//${host}:${port}${path}`;
  } catch {
    return `ws://127.0.0.1:9007${path}`;
  }
}

export class OSNativeSTTProvider implements IVoiceToTextProvider {
  public readonly id = "os_native_stt";
  public readonly name = "OS Native Neural STT (Faster-Whisper)";
  public readonly description =
    "100% local on-device neural transcription running on MIRA Engine (Faster-Whisper tiny.en) with zero cloud calls.";

  private isRunning = false;
  private ws: WebSocket | null = null;
  private onTextCallback: VoiceToTextCallback | null = null;
  private onErrorCallback: VoiceToTextErrorCallback | null = null;
  private reconnectTimer: ReturnType<typeof setTimeout> | null = null;

  public getTranscribeEndpoint(): string {
    return `${getEngineHttpBase()}/voice/stt/transcribe`;
  }

  public getStatusEndpoint(): string {
    return `${getEngineHttpBase()}/voice/stt/status`;
  }

  public getWebSocketEndpoint(): string {
    return getEngineWsUrl("/voice/stt/events");
  }

  public isSupported(): boolean {
    return true;
  }

  public getIsRunning(): boolean {
    return this.isRunning;
  }

  /**
   * Starts the OS Native STT provider.
   * Connects to the local Engine event WebSocket to receive native mic wake word & command detections.
   */
  public async start(
    onText: VoiceToTextCallback,
    onError?: VoiceToTextErrorCallback
  ): Promise<void> {
    if (this.isRunning) return;

    this.onTextCallback = onText;
    this.onErrorCallback = onError || null;
    this.isRunning = true;

    this.connectWebSocket();
    console.log(`[OSNativeSTTProvider] Started (local Engine: ${getEngineHttpBase()}).`);
  }

  /**
   * Stops the OS Native STT provider and releases WebSocket connections.
   */
  public stop(): void {
    this.isRunning = false;
    if (this.reconnectTimer) {
      clearTimeout(this.reconnectTimer);
      this.reconnectTimer = null;
    }
    if (this.ws) {
      try {
        this.ws.onclose = null;
        this.ws.onerror = null;
        this.ws.onmessage = null;
        this.ws.close();
      } catch {}
      this.ws = null;
    }
    this.onTextCallback = null;
    this.onErrorCallback = null;
    console.log(`[OSNativeSTTProvider] Stopped.`);
  }

  /**
   * Transcribes an audio Blob locally on-device using MIRA Engine (Faster-Whisper).
   * Returns the result without re-emitting to onTextCallback to prevent double-handling.
   */
  public async transcribeBlob(audioBlob: Blob): Promise<VoiceToTextResult> {
    if (!audioBlob || audioBlob.size === 0) {
      return {
        text: "",
        isFinal: true,
        provider: this.id,
        language: "en",
      };
    }

    const formData = new FormData();
    const ext = audioBlob.type.includes("webm")
      ? "webm"
      : audioBlob.type.includes("mp4")
      ? "mp4"
      : audioBlob.type.includes("ogg")
      ? "ogg"
      : "wav";
    formData.append("file", audioBlob, `audio.${ext}`);

    try {
      const res = await fetch(this.getTranscribeEndpoint(), {
        method: "POST",
        body: formData,
        signal: AbortSignal.timeout(8000),
      });

      if (!res.ok) {
        throw new Error(`Local STT HTTP error ${res.status}: ${res.statusText}`);
      }

      const data = await res.json();
      const text = (data.text || "")
        .replace(/\[.*?\]/g, "")
        .replace(/\s+/g, " ")
        .trim();

      return {
        text,
        isFinal: true,
        provider: this.id,
        language: "en",
        durationMs: data.duration_ms || 0,
        words: data.words || [],
      };
    } catch (err: unknown) {
      const error = err instanceof Error ? err : new Error(String(err));
      this.onErrorCallback?.(error);
      throw error;
    }
  }

  /**
   * Connects to the local host OS microphone event stream in MIRA Engine.
   */
  private connectWebSocket(): void {
    if (typeof window === "undefined" || !this.isRunning) return;

    try {
      this.ws = new WebSocket(this.getWebSocketEndpoint());

      this.ws.onmessage = (event) => {
        try {
          const data = JSON.parse(event.data);
          if (data.type === "command_submitted" && data.command) {
            this.onTextCallback?.({
              text: data.command,
              isFinal: true,
              provider: this.id,
              language: "en",
            });
          } else if (data.type === "wake_word_detected") {
            this.onTextCallback?.({
              text: "Mira",
              isFinal: true,
              provider: this.id,
              language: "en",
            });
          } else if (data.type === "stop_playback") {
            this.onTextCallback?.({
              text: "stop",
              isFinal: true,
              provider: this.id,
              language: "en",
            });
          }
        } catch (e) {
          console.debug("[OSNativeSTTProvider] Failed to parse WebSocket message:", e);
        }
      };

      this.ws.onclose = () => {
        this.ws = null;
        if (this.isRunning) {
          this.reconnectTimer = setTimeout(() => {
            this.connectWebSocket();
          }, 5000);
        }
      };

      this.ws.onerror = (e) => {
        console.debug("[OSNativeSTTProvider] WebSocket notice:", e);
        this.onErrorCallback?.(new Error("Local STT WebSocket error."));
        try {
          this.ws?.close();
        } catch {}
      };
    } catch (err: unknown) {
      console.debug("[OSNativeSTTProvider] Could not connect to WebSocket:", err);
    }
  }
}

export const osNativeSTTProvider = new OSNativeSTTProvider();
