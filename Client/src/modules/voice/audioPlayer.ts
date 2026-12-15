/**
 * Gapless Web Audio Player for Local Paradee TTS (hf_alpha)
 *
 * Uses direct AudioBufferSourceNode -> GainNode -> destination routing:
 * - NO DynamicsCompressorNode (eliminates volume pumping / up-and-down swings).
 * - Sample-accurate buffer scheduling (eliminates between-chunk breaks and clicks).
 * - Smooth linear gain ramping for volume changes and clean stop handling.
 */

export class AudioPlayer {
  private audioContext: AudioContext | null = null;
  private gainNode: GainNode | null = null;
  private activeSources: Set<AudioBufferSourceNode> = new Set();
  private activeAbortRejectors: Set<(reason?: unknown) => void> = new Set();
  private nextStartTime = 0;
  private lastPlaybackEndTime = 0;
  private volumeLevel = 1.0;
  private isMutedState = false;
  private isDuckedState = false;
  private preDuckVolume = 1.0;

  constructor() {
    if (typeof window !== "undefined") {
      const unlockAudio = () => {
        this.ensureAudioGraph();
        this.resumeAudioContext();
      };
      window.addEventListener("click", unlockAudio, { passive: true });
      window.addEventListener("keydown", unlockAudio, { passive: true });
      window.addEventListener("pointerdown", unlockAudio, { passive: true });
    }
  }

  private ensureAudioGraph(): AudioContext | null {
    if (typeof window === "undefined") return null;

    if (!this.audioContext || this.audioContext.state === "closed") {
      const AudioCtxClass =
        window.AudioContext ||
        (window as unknown as { webkitAudioContext: typeof AudioContext })
          .webkitAudioContext;
      if (!AudioCtxClass) return null;

      this.audioContext = new AudioCtxClass();
      this.gainNode = this.audioContext.createGain();
      const target = this.isMutedState ? 0 : Math.max(0, this.volumeLevel);
      this.gainNode.gain.setValueAtTime(target, this.audioContext.currentTime);
      this.gainNode.connect(this.audioContext.destination);
      this.nextStartTime = 0;
    }

    return this.audioContext;
  }

  private async resumeAudioContext(): Promise<void> {
    if (!this.audioContext) return;
    if (this.audioContext.state === "suspended") {
      try {
        await this.audioContext.resume();
      } catch {}
    }
  }

  get isPlaying(): boolean {
    return this.activeSources.size > 0;
  }

  get lastPlaybackEnd(): number {
    return this.lastPlaybackEndTime;
  }

  get isDucked(): boolean {
    return this.isDuckedState;
  }

  getVolume(): number {
    return this.volumeLevel;
  }

  setVolume(level: number): void {
    const raw = Number.isFinite(level) ? level : 1.0;
    const clamped = Math.max(0, Math.min(2.0, raw));
    this.volumeLevel = clamped;
    this.isMutedState = clamped === 0;
    if (!this.isDuckedState) {
      this.applyVolume(clamped);
    }
  }

  duckVolume(duckRatio = 0.25): void {
    if (this.isDuckedState || !this.isPlaying) return;
    this.preDuckVolume = this.volumeLevel;
    this.isDuckedState = true;
    const duckedLevel = Math.max(0.05, this.preDuckVolume * duckRatio);
    this.applyVolume(duckedLevel);
  }

  restoreVolume(): void {
    if (!this.isDuckedState) return;
    this.isDuckedState = false;
    this.applyVolume(this.preDuckVolume);
  }

  private applyVolume(clamped: number): void {
    if (!this.gainNode || !this.audioContext) return;
    const targetGain = this.isMutedState ? 0 : Math.max(0, clamped);
    try {
      const now = this.audioContext.currentTime;
      this.gainNode.gain.cancelScheduledValues(now);
      this.gainNode.gain.setTargetAtTime(targetGain, now, 0.02);
    } catch {
      try {
        this.gainNode.gain.value = targetGain;
      } catch {}
    }
  }

  maximizeVolume(): void {
    this.setVolume(1.0);
  }

  superBoostVolume(multiplier = 1.5): void {
    this.setVolume(multiplier);
  }

  /**
   * Plays a WAV/audio Blob seamlessly via Web Audio API without stopping
   * or resetting previously scheduled chunks.
   */
  async playWavBlob(blob: Blob, signal?: AbortSignal): Promise<void> {
    if (signal?.aborted) {
      throw new Error("Playback aborted");
    }

    const ctx = this.ensureAudioGraph();
    if (!ctx || !this.gainNode) {
      throw new Error("Web Audio API is not available in this environment.");
    }
    await this.resumeAudioContext();

    const arrayBuffer = await blob.arrayBuffer();
    if (signal?.aborted) {
      throw new Error("Playback aborted");
    }

    const audioBuffer = await ctx.decodeAudioData(arrayBuffer.slice(0));
    if (signal?.aborted) {
      throw new Error("Playback aborted");
    }

    return new Promise<void>((resolve, reject) => {
      const source = ctx.createBufferSource();
      source.buffer = audioBuffer;
      source.connect(this.gainNode!);

      // Schedule sample-accurately right after the previous buffer ends
      const now = ctx.currentTime;
      const startAt = Math.max(this.nextStartTime, now + 0.015);
      this.nextStartTime = startAt + audioBuffer.duration;

      let settled = false;

      const onAbort = () => {
        if (settled) return;
        settled = true;
        this.activeSources.delete(source);
        this.activeAbortRejectors.delete(reject);
        try {
          source.onended = null;
          source.stop();
        } catch {}
        try {
          source.disconnect();
        } catch {}
        reject(new Error("Playback aborted"));
      };

      if (signal) {
        signal.addEventListener("abort", onAbort, { once: true });
      }

      source.onended = () => {
        if (settled) return;
        settled = true;
        if (signal) {
          signal.removeEventListener("abort", onAbort);
        }
        this.activeSources.delete(source);
        this.activeAbortRejectors.delete(reject);
        try {
          source.disconnect();
        } catch {}
        if (this.activeSources.size === 0) {
          this.nextStartTime = 0;
          this.lastPlaybackEndTime = Date.now();
        }
        resolve();
      };

      this.activeSources.add(source);
      this.activeAbortRejectors.add(reject);

      try {
        source.start(startAt);
      } catch (err) {
        settled = true;
        if (signal) {
          signal.removeEventListener("abort", onAbort);
        }
        this.activeSources.delete(source);
        this.activeAbortRejectors.delete(reject);
        try {
          source.disconnect();
        } catch {}
        reject(err);
      }
    });
  }

  /**
   * Fetches an audio URL and plays it through the same gapless Web Audio pipeline.
   */
  async playAudioUrl(url: string, signal?: AbortSignal): Promise<void> {
    const res = await fetch(url, { signal });
    if (!res.ok) {
      throw new Error(`Failed to load audio URL (HTTP ${res.status})`);
    }
    const blob = await res.blob();
    return await this.playWavBlob(blob, signal);
  }

  /**
   * Tests local Paradee (hf_alpha) English speech playback with a sample phrase.
   */
  async testVoice(
    sampleText = "Hello! I am Mira, your local AI assistant. It is 2026, and everything runs 100% offline on your computer.",
    options?: { speed?: number }
  ): Promise<{ success: boolean; provider: "paradee"; error?: string }> {
    this.stop();
    try {
      const { synthesizeWav } = await import("./ttsClient");
      const blob = await synthesizeWav(sampleText, {
        speed: options?.speed ?? 1.0,
        useCache: true,
      });
      await this.playWavBlob(blob);
      return { success: true, provider: "paradee" };
    } catch (err: unknown) {
      const errorMsg = (err as Error)?.message || "Local Paradee TTS generation failed";
      return { success: false, provider: "paradee", error: errorMsg };
    }
  }

  /**
   * Stops all active and scheduled Web Audio playback immediately.
   */
  stop(): void {
    this.isDuckedState = false;
    this.nextStartTime = 0;
    this.lastPlaybackEndTime = Date.now();

    const sources = Array.from(this.activeSources);
    this.activeSources.clear();
    for (const src of sources) {
      try {
        src.onended = null;
        src.stop();
      } catch {}
      try {
        src.disconnect();
      } catch {}
    }

    const rejectors = Array.from(this.activeAbortRejectors);
    this.activeAbortRejectors.clear();
    for (const reject of rejectors) {
      try {
        reject(new Error("Playback stopped"));
      } catch {}
    }
  }
}

export const audioPlayer = new AudioPlayer();
