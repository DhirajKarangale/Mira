/**
 * MicListener: Continuous zero-gap PCM microphone capture for local Faster-Whisper STT.
 *
 * Replaces stop/restart MediaRecorder chunking with a continuous Web Audio stream
 * (AudioWorklet with automatic ScriptProcessor fallback) that:
 *   1. Keeps a rolling 500ms pre-roll buffer so opening syllables ("Mi-" in "Mira") are never clipped.
 *   2. Continuously calibrates an adaptive ambient noise floor with onset/sustain hysteresis.
 *   3. Streams real-time speech activity and silence signals to MicManager so commands never submit mid-sentence.
 *   4. Cuts segments on natural speech pauses (never hard-cutting every 3.5s mid-word) and only
 *      falls back to a low-energy boundary split after 18s of continuous speech.
 *   5. Downsamples cleanly to 16 kHz mono 16-bit PCM WAV (Whisper's native input format).
 */

import type {
  AudioCaptureChunk,
  MicError,
  MicListenerOptions,
} from "./types";

export type AudioChunkCallback = (chunk: AudioCaptureChunk) => void;
export type SilenceCallback = (silenceDurationMs: number) => void;
export type SpeechStartCallback = () => void;
export type SpeechActivityCallback = (energy: number) => void;
export type ErrorCallback = (error: MicError) => void;
export type StatusCallback = (isListening: boolean) => void;

const TARGET_SAMPLE_RATE = 16000;
const MIN_SPEECH_DURATION_MS = 220;
const TRAILING_PAD_MS = 320;
const SPLIT_SEARCH_WINDOW_MS = 1800;
const SPLIT_WINDOW_SAMPLES = 320; // 20ms at 16kHz
const CONSECUTIVE_ONSET_FRAMES = 2;
const ANALYSIS_CHUNK_SAMPLES = 1024; // ~64ms at 16kHz
const NOISE_FLOOR_MIN_RMS = 0.001;
const NOISE_FLOOR_MAX_RMS = 0.035;
const ONSET_MAX_RMS = 0.075;
const SUSTAIN_HYSTERESIS = 0.6;
const CALIBRATION_MS = 800;

const WORKLET_PROCESSOR_NAME = "mira-pcm-capture-processor";
const WORKLET_SOURCE = `
class MiraPCMCaptureProcessor extends AudioWorkletProcessor {
  constructor() {
    super();
    this._buffer = new Float32Array(2048);
    this._offset = 0;
  }

  process(inputs) {
    const input = inputs[0];
    if (!input || !input[0] || input[0].length === 0) {
      return true;
    }
    const channel = input[0];
    let readIdx = 0;
    while (readIdx < channel.length) {
      const copyCount = Math.min(channel.length - readIdx, this._buffer.length - this._offset);
      this._buffer.set(channel.subarray(readIdx, readIdx + copyCount), this._offset);
      this._offset += copyCount;
      readIdx += copyCount;
      if (this._offset >= this._buffer.length) {
        const copy = this._buffer.slice();
        this.port.postMessage(copy, [copy.buffer]);
        this._offset = 0;
      }
    }
    return true;
  }
}
registerProcessor("${WORKLET_PROCESSOR_NAME}", MiraPCMCaptureProcessor);
`;

function computeRms(samples: Float32Array): number {
  if (samples.length === 0) return 0;
  let sumSquares = 0;
  for (let i = 0; i < samples.length; i++) {
    const s = samples[i];
    sumSquares += s * s;
  }
  return Math.sqrt(sumSquares / samples.length);
}

/**
 * Removes DC offset and normalizes quiet/loud speech peaks to 0.85 (capped at 10x gain)
 * so Whisper gets clean, consistent amplitude without WebRTC AGC pumping.
 */
function normalizeUtterance(samples: Float32Array): { audio: Float32Array; gain: number } {
  if (samples.length === 0) return { audio: samples, gain: 1 };
  let sum = 0;
  for (let i = 0; i < samples.length; i++) sum += samples[i];
  const mean = sum / samples.length;

  let peak = 0;
  const out = new Float32Array(samples.length);
  for (let i = 0; i < samples.length; i++) {
    const centered = samples[i] - mean;
    out[i] = centered;
    const abs = Math.abs(centered);
    if (abs > peak) peak = abs;
  }

  let gain = 1;
  if (peak > 0.015 && peak < 0.78) {
    gain = Math.min(10, 0.85 / peak);
  } else if (peak > 1.0) {
    gain = 1 / peak;
  }

  if (gain !== 1) {
    for (let i = 0; i < out.length; i++) {
      const s = out[i] * gain;
      out[i] = s > 1 ? 1 : s < -1 ? -1 : s;
    }
  }
  return { audio: out, gain };
}

/**
 * Resamples mono float32 audio to 16 kHz and returns the unconsumed tail so
 * consecutive worklet blocks remain phase-continuous with zero dropped samples.
 */
function resampleTo16k(
  samples: Float32Array,
  sourceRate: number
): { resampled: Float32Array<ArrayBuffer>; remainder: Float32Array<ArrayBuffer> } {
  if (samples.length === 0 || sourceRate === TARGET_SAMPLE_RATE) {
    return { resampled: samples.slice(), remainder: new Float32Array(0) };
  }

  const ratio = sourceRate / TARGET_SAMPLE_RATE;

  if (ratio > 1) {
    const outputLength = Math.floor(samples.length / ratio);
    if (outputLength === 0) {
      return { resampled: new Float32Array(0), remainder: samples.slice() };
    }
    const result = new Float32Array(outputLength);
    for (let i = 0; i < outputLength; i++) {
      const start = Math.floor(i * ratio);
      const end = Math.min(samples.length, Math.max(start + 1, Math.floor((i + 1) * ratio)));
      let sum = 0;
      for (let j = start; j < end; j++) {
        sum += samples[j];
      }
      result[i] = sum / (end - start);
    }
    const consumed = Math.min(samples.length, Math.floor(outputLength * ratio));
    return {
      resampled: result,
      remainder: consumed < samples.length ? samples.slice(consumed) : new Float32Array(0),
    };
  }

  // Upsampling: keep the final sample for linear interpolation into the next chunk.
  if (samples.length < 2) {
    return { resampled: new Float32Array(0), remainder: samples.slice() };
  }
  const outputLength = Math.floor((samples.length - 1) / ratio);
  if (outputLength === 0) {
    return { resampled: new Float32Array(0), remainder: samples.slice() };
  }
  const result = new Float32Array(outputLength);
  for (let i = 0; i < outputLength; i++) {
    const pos = i * ratio;
    const idx = Math.floor(pos);
    const frac = pos - idx;
    const s0 = samples[idx] ?? 0;
    const s1 = samples[Math.min(idx + 1, samples.length - 1)] ?? s0;
    result[i] = s0 + (s1 - s0) * frac;
  }
  const consumed = Math.min(samples.length - 1, Math.floor(outputLength * ratio));
  return {
    resampled: result,
    remainder: samples.slice(consumed),
  };
}

function encodeWav16k(samples: Float32Array, sampleRate = TARGET_SAMPLE_RATE): Blob {
  const numSamples = samples.length;
  const bytesPerSample = 2;
  const dataByteLength = numSamples * bytesPerSample;
  const buffer = new ArrayBuffer(44 + dataByteLength);
  const view = new DataView(buffer);

  const writeString = (offset: number, value: string) => {
    for (let i = 0; i < value.length; i++) {
      view.setUint8(offset + i, value.charCodeAt(i));
    }
  };

  writeString(0, "RIFF");
  view.setUint32(4, 36 + dataByteLength, true);
  writeString(8, "WAVE");
  writeString(12, "fmt ");
  view.setUint32(16, 16, true); // PCM chunk size
  view.setUint16(20, 1, true); // PCM format
  view.setUint16(22, 1, true); // mono
  view.setUint32(24, sampleRate, true);
  view.setUint32(28, sampleRate * bytesPerSample, true);
  view.setUint16(32, bytesPerSample, true);
  view.setUint16(34, 16, true); // bits per sample
  writeString(36, "data");
  view.setUint32(40, dataByteLength, true);

  let offset = 44;
  for (let i = 0; i < numSamples; i++) {
    const clamped = Math.max(-1, Math.min(1, samples[i]));
    view.setInt16(offset, clamped < 0 ? clamped * 0x8000 : clamped * 0x7fff, true);
    offset += 2;
  }

  return new Blob([buffer], { type: "audio/wav" });
}

function concatFloat32Arrays(chunks: Float32Array[]): Float32Array {
  let total = 0;
  for (const c of chunks) {
    total += c.length;
  }
  const merged = new Float32Array(total);
  let offset = 0;
  for (const c of chunks) {
    merged.set(c, offset);
    offset += c.length;
  }
  return merged;
}

export class MicListener {
  private stream: MediaStream | null = null;
  private audioContext: AudioContext | null = null;
  private sourceNode: MediaStreamAudioSourceNode | null = null;
  private highPassFilter: BiquadFilterNode | null = null;
  private workletNode: AudioWorkletNode | null = null;
  private scriptProcessor: ScriptProcessorNode | null = null;
  private silentGainNode: GainNode | null = null;
  private workletBlobUrl: string | null = null;

  private isListening = false;
  private options: Required<MicListenerOptions>;
  private sourceSampleRate = TARGET_SAMPLE_RATE;

  // Ring/pre-roll & utterance accumulation at 16 kHz
  private rawPending = new Float32Array(0);
  private preRollChunks: Float32Array[] = [];
  private preRollSamples = 0;
  private utteranceChunks: Float32Array[] = [];
  private utteranceSamples = 0;
  private activeSpeechSamples = 0;
  private trailingSilenceSamples = 0;
  private pending16k = new Float32Array(0);

  // Adaptive noise floor & VAD state
  private noiseFloorRms = 0.004;
  private calibrationSamples: number[] = [];
  private calibrationTotalSamples = 0;
  private isCalibrated = false;
  private consecutiveOnsetFrames = 0;
  private isInUtterance = false;
  private isSpeakingNow = false;
  private lastSpeechTime = 0;
  private lastSilenceEmitTime = 0;
  private peakEnergyInUtterance = 0;

  // Callbacks
  private onAudioChunkCb: AudioChunkCallback | null = null;
  private onSilenceCb: SilenceCallback | null = null;
  private onSpeechStartCb: SpeechStartCallback | null = null;
  private onSpeechActivityCb: SpeechActivityCallback | null = null;
  private onErrorCb: ErrorCallback | null = null;
  private onStatusChangeCb: StatusCallback | null = null;

  constructor(options?: MicListenerOptions) {
    this.options = {
      energyThreshold: options?.energyThreshold ?? 1.0,
      chunkIntervalMs: options?.chunkIntervalMs ?? 18000,
      silenceThresholdMs: options?.silenceThresholdMs ?? 1200,
      preRollMs: options?.preRollMs ?? 500,
    };
  }

  public setOnAudioChunk(cb: AudioChunkCallback): void {
    this.onAudioChunkCb = cb;
  }

  public setOnSilence(cb: SilenceCallback): void {
    this.onSilenceCb = cb;
  }

  public setOnSpeechStart(cb: SpeechStartCallback): void {
    this.onSpeechStartCb = cb;
  }

  public setOnSpeechActivity(cb: SpeechActivityCallback): void {
    this.onSpeechActivityCb = cb;
  }

  public setOnError(cb: ErrorCallback): void {
    this.onErrorCb = cb;
  }

  public setOnStatusChange(cb: StatusCallback): void {
    this.onStatusChangeCb = cb;
  }

  public getIsListening(): boolean {
    return this.isListening;
  }

  public isCurrentlySpeaking(): boolean {
    return this.isSpeakingNow;
  }

  public hasBufferedSpeech(): boolean {
    return this.isInUtterance || this.utteranceSamples > 0;
  }

  public getLastSpeechTime(): number {
    return this.lastSpeechTime;
  }

  public getCurrentSilenceMs(): number {
    if (this.isSpeakingNow || this.lastSpeechTime === 0) {
      return 0;
    }
    return Math.max(0, Date.now() - this.lastSpeechTime);
  }

  private getMinOnsetRms(): number {
    return Math.max(0.005, Math.min(0.06, this.options.energyThreshold / 100));
  }

  private getOnsetThresholdRms(): number {
    const dynamic = this.noiseFloorRms * 2.8 + 0.004;
    return Math.max(this.getMinOnsetRms(), Math.min(ONSET_MAX_RMS, dynamic));
  }

  private getMaxPreRollSamples(): number {
    return Math.round((this.options.preRollMs / 1000) * TARGET_SAMPLE_RATE);
  }

  private getMaxUtteranceSamples(): number {
    return Math.round((this.options.chunkIntervalMs / 1000) * TARGET_SAMPLE_RATE);
  }

  /**
   * Requests microphone access and begins continuous zero-gap PCM audio capture.
   */
  public async start(): Promise<void> {
    if (this.isListening) {
      return;
    }

    if (
      typeof navigator === "undefined" ||
      !navigator.mediaDevices ||
      !navigator.mediaDevices.getUserMedia
    ) {
      this.emitError({
        type: "not_supported",
        message: "Microphone recording is not supported in this environment.",
        timestamp: Date.now(),
      });
      return;
    }

    try {
      // Keep echoCancellation to protect against speaker bleed, but disable browser
      // noiseSuppression & autoGainControl to avoid double-DSP distortion on laptop
      // mic arrays (Intel Smart Sound / Realtek already apply hardware beamforming).
      this.stream = await navigator.mediaDevices.getUserMedia({
        audio: {
          channelCount: 1,
          sampleRate: TARGET_SAMPLE_RATE,
          echoCancellation: true,
          noiseSuppression: false,
          autoGainControl: false,
        },
      });

      const AudioCtx =
        window.AudioContext ||
        (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext;
      this.audioContext = new AudioCtx();
      if (this.audioContext.state === "suspended") {
        await this.audioContext.resume();
      }
      this.sourceSampleRate = this.audioContext.sampleRate || TARGET_SAMPLE_RATE;

      this.sourceNode = this.audioContext.createMediaStreamSource(this.stream);
      this.highPassFilter = this.audioContext.createBiquadFilter();
      this.highPassFilter.type = "highpass";
      this.highPassFilter.frequency.value = 85;
      this.highPassFilter.Q.value = 0.707;
      this.sourceNode.connect(this.highPassFilter);

      this.silentGainNode = this.audioContext.createGain();
      this.silentGainNode.gain.value = 0;

      this.resetBuffers();
      this.isListening = true;
      this.lastSpeechTime = Date.now();
      this.lastSilenceEmitTime = Date.now();

      const workletReady = await this.setupAudioWorklet();
      if (!workletReady) {
        this.setupScriptProcessorFallback();
      }

      this.onStatusChangeCb?.(true);
      console.log(
        `[MicListener] Continuous PCM listening started (input=${this.sourceSampleRate}Hz -> ${TARGET_SAMPLE_RATE}Hz WAV, backend=${workletReady ? "AudioWorklet" : "ScriptProcessor"}).`
      );
    } catch (err: unknown) {
      this.cleanup();
      const domError = err as DOMException;
      let errorType: MicError["type"] = "unknown";
      let errorMsg = domError?.message || "Failed to access microphone.";

      if (domError?.name === "NotAllowedError" || domError?.name === "PermissionDeniedError") {
        errorType = "permission_denied";
        errorMsg = "Microphone access was denied. Please allow microphone permissions in system settings.";
      } else if (domError?.name === "NotFoundError" || domError?.name === "DevicesNotFoundError") {
        errorType = "device_not_found";
        errorMsg = "No audio input device detected. Please connect a microphone.";
      } else if (domError?.name === "NotReadableError") {
        errorType = "device_not_found";
        errorMsg = "Microphone is currently in use or blocked by another application.";
      }

      this.emitError({
        type: errorType,
        message: errorMsg,
        originalError: err,
        timestamp: Date.now(),
      });
    }
  }

  private async setupAudioWorklet(): Promise<boolean> {
    if (!this.audioContext || !this.sourceNode || !this.silentGainNode) {
      return false;
    }
    if (!this.audioContext.audioWorklet || typeof AudioWorkletNode === "undefined") {
      return false;
    }

    try {
      const blob = new Blob([WORKLET_SOURCE], { type: "application/javascript" });
      this.workletBlobUrl = URL.createObjectURL(blob);
      await this.audioContext.audioWorklet.addModule(this.workletBlobUrl);
      if (!this.isListening || !this.audioContext || !this.sourceNode || !this.silentGainNode) {
        return false;
      }

      this.workletNode = new AudioWorkletNode(this.audioContext, WORKLET_PROCESSOR_NAME, {
        numberOfInputs: 1,
        numberOfOutputs: 1,
        outputChannelCount: [1],
      });
      this.workletNode.port.onmessage = (event: MessageEvent<Float32Array>) => {
        if (!this.isListening) return;
        const raw = event.data;
        if (raw && raw.length > 0) {
          this.handleIncomingSamples(raw);
        }
      };

      (this.highPassFilter ?? this.sourceNode).connect(this.workletNode);
      this.workletNode.connect(this.silentGainNode);
      this.silentGainNode.connect(this.audioContext.destination);
      return true;
    } catch (err) {
      console.debug("[MicListener] AudioWorklet unavailable, using ScriptProcessor fallback:", err);
      if (this.workletBlobUrl) {
        try {
          URL.revokeObjectURL(this.workletBlobUrl);
        } catch {}
        this.workletBlobUrl = null;
      }
      return false;
    }
  }

  private setupScriptProcessorFallback(): void {
    if (!this.audioContext || !this.sourceNode || !this.silentGainNode) {
      return;
    }
    // Deprecated fallback kept strictly for WebViews that disallow blob AudioWorklet modules.
    const processor = this.audioContext.createScriptProcessor(2048, 1, 1);
    processor.onaudioprocess = (event: AudioProcessingEvent) => {
      if (!this.isListening) return;
      const input = event.inputBuffer.getChannelData(0);
      if (input && input.length > 0) {
        this.handleIncomingSamples(new Float32Array(input));
      }
    };
    this.scriptProcessor = processor;
    (this.highPassFilter ?? this.sourceNode).connect(processor);
    processor.connect(this.silentGainNode);
    this.silentGainNode.connect(this.audioContext.destination);
  }

  private handleIncomingSamples(rawSamples: Float32Array): void {
    const rawCombined =
      this.rawPending.length > 0
        ? concatFloat32Arrays([this.rawPending, rawSamples])
        : rawSamples;

    const { resampled, remainder } = resampleTo16k(rawCombined, this.sourceSampleRate);
    this.rawPending = remainder;
    if (resampled.length === 0) return;

    const combined =
      this.pending16k.length > 0
        ? concatFloat32Arrays([this.pending16k, resampled])
        : resampled;

    let offset = 0;
    while (offset + ANALYSIS_CHUNK_SAMPLES <= combined.length) {
      const frame = combined.slice(offset, offset + ANALYSIS_CHUNK_SAMPLES);
      this.processFrame(frame);
      offset += ANALYSIS_CHUNK_SAMPLES;
    }

    this.pending16k =
      offset < combined.length ? combined.slice(offset) : new Float32Array(0);
  }

  private pushPreRoll(frame: Float32Array): void {
    this.preRollChunks.push(frame);
    this.preRollSamples += frame.length;

    const maxSamples = this.getMaxPreRollSamples();
    while (this.preRollSamples > maxSamples && this.preRollChunks.length > 1) {
      const dropped = this.preRollChunks.shift();
      if (dropped) {
        this.preRollSamples -= dropped.length;
      }
    }
  }

  private updateNoiseFloor(rms: number): void {
    if (!this.isCalibrated) {
      this.calibrationSamples.push(rms);
      this.calibrationTotalSamples += ANALYSIS_CHUNK_SAMPLES;
      const calibrationTarget = Math.round((CALIBRATION_MS / 1000) * TARGET_SAMPLE_RATE);
      if (this.calibrationTotalSamples >= calibrationTarget) {
        const sorted = [...this.calibrationSamples].sort((a, b) => a - b);
        // 30th percentile avoids locking onto speech spoken right as mic turns on.
        const pctIdx = Math.max(0, Math.floor(sorted.length * 0.3));
        const baseline = sorted[pctIdx] ?? 0.004;
        this.noiseFloorRms = Math.max(NOISE_FLOOR_MIN_RMS, Math.min(NOISE_FLOOR_MAX_RMS, baseline));
        this.isCalibrated = true;
        this.calibrationSamples = [];
      }
      return;
    }

    if (rms < this.noiseFloorRms) {
      this.noiseFloorRms = this.noiseFloorRms * 0.88 + rms * 0.12;
    } else if (!this.isInUtterance && rms <= this.noiseFloorRms * 2.2) {
      this.noiseFloorRms = this.noiseFloorRms * 0.98 + rms * 0.02;
    }
    this.noiseFloorRms = Math.max(
      NOISE_FLOOR_MIN_RMS,
      Math.min(NOISE_FLOOR_MAX_RMS, this.noiseFloorRms)
    );
  }

  private processFrame(frame: Float32Array): void {
    const now = Date.now();
    const rms = computeRms(frame);
    const energy = Math.min(100, Math.round(rms * 1000) / 10);

    const onsetThreshold = this.getOnsetThresholdRms();
    const sustainThreshold = onsetThreshold * SUSTAIN_HYSTERESIS;
    const isFrameActive = this.isInUtterance
      ? rms >= sustainThreshold
      : rms >= onsetThreshold;

    if (!this.isInUtterance) {
      this.updateNoiseFloor(rms);

      if (isFrameActive) {
        this.consecutiveOnsetFrames++;
        const strongOnset = rms >= onsetThreshold * 1.8;
        if (this.consecutiveOnsetFrames >= CONSECUTIVE_ONSET_FRAMES || strongOnset) {
          this.isInUtterance = true;
          this.isSpeakingNow = true;
          this.lastSpeechTime = now;
          this.trailingSilenceSamples = 0;
          this.activeSpeechSamples = frame.length;
          this.peakEnergyInUtterance = energy;
          this.consecutiveOnsetFrames = 0;

          // Prepend rolling pre-roll so the opening syllable is preserved intact.
          this.utteranceChunks = [...this.preRollChunks, frame];
          this.utteranceSamples = this.preRollSamples + frame.length;
          this.preRollChunks = [];
          this.preRollSamples = 0;

          this.onSpeechStartCb?.();
          this.onSpeechActivityCb?.(energy);
          return;
        }
      } else {
        this.consecutiveOnsetFrames = 0;
      }

      this.pushPreRoll(frame);

      if (now - this.lastSilenceEmitTime >= 100) {
        this.lastSilenceEmitTime = now;
        this.onSilenceCb?.(this.getCurrentSilenceMs());
      }
      return;
    }

    // Currently accumulating an utterance
    this.utteranceChunks.push(frame);
    this.utteranceSamples += frame.length;
    if (energy > this.peakEnergyInUtterance) {
      this.peakEnergyInUtterance = energy;
    }

    if (isFrameActive) {
      this.isSpeakingNow = true;
      this.lastSpeechTime = now;
      this.trailingSilenceSamples = 0;
      this.activeSpeechSamples += frame.length;
      this.onSpeechActivityCb?.(energy);

      if (this.utteranceSamples >= this.getMaxUtteranceSamples()) {
        this.splitAtLowEnergyBoundary();
      }
      return;
    }

    // Silent frame inside an active utterance
    this.isSpeakingNow = false;
    this.trailingSilenceSamples += frame.length;
    const silenceDurationMs = Math.round((this.trailingSilenceSamples / TARGET_SAMPLE_RATE) * 1000);

    if (now - this.lastSilenceEmitTime >= 100) {
      this.lastSilenceEmitTime = now;
      this.onSilenceCb?.(silenceDurationMs);
    }

    if (silenceDurationMs >= this.options.silenceThresholdMs) {
      this.finalizeUtterance();
    } else if (this.utteranceSamples >= this.getMaxUtteranceSamples()) {
      this.splitAtLowEnergyBoundary();
    }
  }

  /**
   * Safety split only after max duration of unbroken speech (default 18s).
   * Chooses the quietest 20ms window in the last 1.8s and carries the tail forward
   * so no word is lost across segments.
   */
  private splitAtLowEnergyBoundary(): void {
    if (this.utteranceChunks.length === 0) return;
    const merged = concatFloat32Arrays(this.utteranceChunks);
    const searchLen = Math.round((SPLIT_SEARCH_WINDOW_MS / 1000) * TARGET_SAMPLE_RATE);
    const searchStart = Math.max(TARGET_SAMPLE_RATE, merged.length - searchLen);

    let bestIndex = merged.length;
    let bestRms = Number.POSITIVE_INFINITY;
    for (let i = searchStart; i + SPLIT_WINDOW_SAMPLES <= merged.length; i += SPLIT_WINDOW_SAMPLES) {
      const rms = computeRms(merged.subarray(i, i + SPLIT_WINDOW_SAMPLES));
      if (rms < bestRms) {
        bestRms = rms;
        bestIndex = i + Math.floor(SPLIT_WINDOW_SAMPLES / 2);
      }
    }

    const head = merged.slice(0, bestIndex);
    const tail = merged.slice(bestIndex);
    const activeMs = Math.round((this.activeSpeechSamples / TARGET_SAMPLE_RATE) * 1000);
    const peak = this.peakEnergyInUtterance;

    this.utteranceChunks = tail.length > 0 ? [tail] : [];
    this.utteranceSamples = tail.length;
    this.activeSpeechSamples = tail.length;
    this.trailingSilenceSamples = 0;

    if (head.length > 0 && activeMs >= MIN_SPEECH_DURATION_MS) {
      this.emitWavChunk(head, peak);
    }
  }

  private finalizeUtterance(): void {
    const activeMs = Math.round((this.activeSpeechSamples / TARGET_SAMPLE_RATE) * 1000);
    const peak = this.peakEnergyInUtterance;
    const merged = concatFloat32Arrays(this.utteranceChunks);

    // Trim long dead tail while keeping a comfortable trailing pad for consonants.
    const keepPadSamples = Math.round((TRAILING_PAD_MS / 1000) * TARGET_SAMPLE_RATE);
    const excessTail = Math.max(0, this.trailingSilenceSamples - keepPadSamples);
    const endIdx = Math.max(0, merged.length - excessTail);
    const trimmed = merged.slice(0, endIdx);

    if (merged.length > 0) {
      const maxPre = this.getMaxPreRollSamples();
      const tailStart = Math.max(0, merged.length - maxPre);
      this.preRollChunks = [merged.slice(tailStart)];
      this.preRollSamples = merged.length - tailStart;
    }

    this.utteranceChunks = [];
    this.utteranceSamples = 0;
    this.activeSpeechSamples = 0;
    this.trailingSilenceSamples = 0;
    this.isInUtterance = false;
    this.isSpeakingNow = false;
    this.peakEnergyInUtterance = 0;

    if (trimmed.length === 0 || activeMs < MIN_SPEECH_DURATION_MS) {
      return;
    }

    this.emitWavChunk(trimmed, peak);
  }

  private emitWavChunk(samples: Float32Array, peakEnergy: number): void {
    const { audio, gain } = normalizeUtterance(samples);
    const blob = encodeWav16k(audio, TARGET_SAMPLE_RATE);
    const durationMs = Math.round((audio.length / TARGET_SAMPLE_RATE) * 1000);
    console.debug(
      `[MicListener] Emitting utterance (${durationMs}ms, peakEnergy=${peakEnergy}, noiseFloor=${(this.noiseFloorRms * 100).toFixed(2)}, normGain=${gain.toFixed(2)}x)`
    );
    this.onAudioChunkCb?.({
      blob,
      durationMs,
      timestamp: Date.now(),
      hasAudioEnergy: true,
      peakRms: peakEnergy,
    });
  }

  /**
   * Flushes any buffered speech utterance immediately.
   */
  public flushCurrentSegment(): void {
    if (this.isInUtterance && this.utteranceChunks.length > 0) {
      this.finalizeUtterance();
    }
  }

  /**
   * Halts listening and releases all hardware resources immediately.
   */
  public stop(): void {
    this.cleanup();
  }

  private resetBuffers(): void {
    this.rawPending = new Float32Array(0);
    this.preRollChunks = [];
    this.preRollSamples = 0;
    this.utteranceChunks = [];
    this.utteranceSamples = 0;
    this.activeSpeechSamples = 0;
    this.trailingSilenceSamples = 0;
    this.pending16k = new Float32Array(0);
    this.noiseFloorRms = 0.004;
    this.calibrationSamples = [];
    this.calibrationTotalSamples = 0;
    this.isCalibrated = false;
    this.consecutiveOnsetFrames = 0;
    this.isInUtterance = false;
    this.isSpeakingNow = false;
    this.peakEnergyInUtterance = 0;
  }

  private cleanup(): void {
    this.isListening = false;
    this.resetBuffers();
    this.onStatusChangeCb?.(false);

    if (this.workletNode) {
      try {
        this.workletNode.port.onmessage = null;
        this.workletNode.disconnect();
      } catch {}
      this.workletNode = null;
    }

    if (this.workletBlobUrl) {
      try {
        URL.revokeObjectURL(this.workletBlobUrl);
      } catch {}
      this.workletBlobUrl = null;
    }

    if (this.scriptProcessor) {
      try {
        this.scriptProcessor.onaudioprocess = null;
        this.scriptProcessor.disconnect();
      } catch {}
      this.scriptProcessor = null;
    }

    if (this.silentGainNode) {
      try {
        this.silentGainNode.disconnect();
      } catch {}
      this.silentGainNode = null;
    }

    if (this.highPassFilter) {
      try {
        this.highPassFilter.disconnect();
      } catch {}
      this.highPassFilter = null;
    }

    if (this.sourceNode) {
      try {
        this.sourceNode.disconnect();
      } catch {}
      this.sourceNode = null;
    }

    if (this.audioContext && this.audioContext.state !== "closed") {
      try {
        this.audioContext.close();
      } catch {}
      this.audioContext = null;
    }

    if (this.stream) {
      try {
        this.stream.getTracks().forEach((track) => {
          track.stop();
        });
      } catch {}
      this.stream = null;
    }

    console.log("[MicListener] Microphone resources released completely.");
  }

  private emitError(error: MicError): void {
    console.warn(`[MicListener] Error [${error.type}]: ${error.message}`);
    this.onErrorCb?.(error);
  }
}

export const micListener = new MicListener();
