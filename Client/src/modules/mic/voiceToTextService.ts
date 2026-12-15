/**
 * VoiceToTextService: Central Local Speech-to-Text Manager
 *
 * Runs 100% locally on-device using OS Native STT (Faster-Whisper tiny.en on MIRA Engine).
 * Zero cloud fallback, zero browser SpeechRecognition cloud streaming, zero external API keys.
 */

import {
  IVoiceToTextProvider,
  VoiceToTextResult,
  VoiceToTextCallback,
  ProviderStatus,
  osNativeSTTProvider,
} from "./providers";

export class VoiceToTextService {
  private providers: Map<string, IVoiceToTextProvider> = new Map();
  private activeProviderId: string = osNativeSTTProvider.id;
  private onTextListeners: Set<VoiceToTextCallback> = new Set();
  private onSpeechActivityListeners: Set<() => void> = new Set();
  private isRunning = false;

  constructor() {
    this.registerProvider(osNativeSTTProvider);
  }

  public registerProvider(provider: IVoiceToTextProvider): void {
    this.providers.set(provider.id, provider);
    console.log(`[VoiceToTextService] Registered local STT provider: "${provider.name}" (${provider.id})`);
  }

  public unregisterProvider(providerId: string): void {
    if (this.activeProviderId === providerId && this.isRunning) {
      this.stop();
    }
    this.providers.delete(providerId);
    console.log(`[VoiceToTextService] Unregistered provider: ${providerId}`);
  }

  public getProvider(providerId: string): IVoiceToTextProvider | undefined {
    return this.providers.get(providerId);
  }

  public getAllProviders(): ProviderStatus[] {
    return Array.from(this.providers.values()).map((p) => ({
      id: p.id,
      name: p.name,
      isSupported: p.isSupported(),
      isRunning: p.getIsRunning ? p.getIsRunning() : false,
    }));
  }

  public getSupportedProviders(): IVoiceToTextProvider[] {
    return Array.from(this.providers.values()).filter((p) => p.isSupported());
  }

  public getActiveProvider(): IVoiceToTextProvider | null {
    return this.providers.get(this.activeProviderId) || null;
  }

  public getActiveProviderId(): string {
    return this.activeProviderId;
  }

  public setActiveProvider(providerId: string): void {
    if (!this.providers.has(providerId)) {
      console.warn(`[VoiceToTextService] Cannot activate unknown provider ID: "${providerId}"`);
      return;
    }
    const wasRunning = this.isRunning;
    if (wasRunning) {
      this.stop();
    }
    this.activeProviderId = providerId;
    if (wasRunning) {
      this.start().catch((err) => {
        console.error("[VoiceToTextService] Failed to start after switching provider:", err);
      });
    }
  }

  public onText(callback: VoiceToTextCallback): () => void {
    this.onTextListeners.add(callback);
    return () => {
      this.onTextListeners.delete(callback);
    };
  }

  public broadcastText(result: VoiceToTextResult): void {
    if (!result || !result.text) return;
    this.onTextListeners.forEach((fn) => {
      try {
        fn(result);
      } catch (err) {
        console.debug("[VoiceToTextService] Listener error:", err);
      }
    });
  }

  public onSpeechActivity(callback: () => void): () => void {
    this.onSpeechActivityListeners.add(callback);
    return () => {
      this.onSpeechActivityListeners.delete(callback);
    };
  }

  public broadcastSpeechActivity(): void {
    this.onSpeechActivityListeners.forEach((fn) => {
      try {
        fn();
      } catch (err) {
        console.debug("[VoiceToTextService] Speech activity listener error:", err);
      }
    });
  }

  public async start(): Promise<void> {
    if (this.isRunning) return;

    const provider = this.getActiveProvider() || this.getSupportedProviders()[0] || null;
    if (!provider) {
      throw new Error("No supported local Speech-to-Text provider is available.");
    }

    this.activeProviderId = provider.id;
    this.isRunning = true;
    console.log(`[VoiceToTextService] Starting local provider: "${provider.name}"`);

    const handleText = (result: VoiceToTextResult) => {
      this.broadcastText(result);
    };

    const handleError = (error: Error) => {
      console.warn(`[VoiceToTextService] Provider error (${provider.id}):`, error.message);
    };

    try {
      await provider.start(handleText, handleError);
    } catch (startErr) {
      this.isRunning = false;
      throw startErr;
    }
  }

  public stop(): void {
    this.isRunning = false;
    for (const provider of this.providers.values()) {
      try {
        provider.stop();
      } catch (e) {
        console.debug(`[VoiceToTextService] Error stopping provider ${provider.id}:`, e);
      }
    }
    console.log("[VoiceToTextService] All local STT providers stopped.");
  }

  /**
   * Transcribes an audio Blob strictly locally on-device via OS Native Neural STT (Faster-Whisper).
   */
  public async transcribeAudioBlob(audioBlob: Blob): Promise<VoiceToTextResult> {
    if (!audioBlob || audioBlob.size === 0) {
      return {
        text: "",
        isFinal: true,
        provider: "none",
        language: "en",
      };
    }

    return await osNativeSTTProvider.transcribeBlob(audioBlob);
  }

  public getIsRunning(): boolean {
    return this.isRunning;
  }
}

export const voiceToTextService = new VoiceToTextService();

export * from "./providers";
