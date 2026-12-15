/**
 * Speech-to-Text Providers Module (100% Local On-Device)
 *
 * Built-in provider:
 * - OS Native STT: Local Faster-Whisper (tiny.en) on MIRA Engine.
 *
 * Zero cloud STT providers, zero external API keys, zero browser cloud speech APIs.
 */

export * from "./types";
export * from "./osNativeSTTProvider";

import { osNativeSTTProvider } from "./osNativeSTTProvider";
import type { IVoiceToTextProvider } from "./types";

/**
 * Default registry of local STT providers.
 */
export const DEFAULT_STT_PROVIDERS: IVoiceToTextProvider[] = [
  osNativeSTTProvider,
];
