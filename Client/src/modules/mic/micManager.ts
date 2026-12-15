/**
 * MicManager: Master orchestrator for the dedicated 100% Local Speech-to-Text module.
 * Coordinates:
 *   1. MicListener (Local microphone capture & RMS energy silence measurement)
 *   2. VoiceToTextService (100% local Faster-Whisper tiny.en on MIRA Engine)
 *   3. WakeWordDetector (Detects "Mira", ignores prior speech, isolates command)
 *   4. SentenceProcessor (Combines segments, silence timeout, greeting/fragment filters)
 *   5. ChatRouter (Screen detection, session management, and single query submission)
 *
 * Automatically tracks hardware mic state from useVoiceStore.
 * Optional TTS ducking/echo suppression is wired externally via PlaybackCoordinator.
 */

import { useVoiceStore } from "@/store/useVoiceStore";
import {
  NOOP_PLAYBACK_COORDINATOR,
  type PlaybackCoordinator,
} from "./playbackCoordinator";
import { micListener, MicListener } from "./listener";
import { wakeWordDetector, WakeWordDetector } from "./wakeWordDetector";
import { sentenceProcessor, SentenceProcessor, isVoiceStopCommand } from "./sentenceProcessor";
import { chatRouter, ChatRouter } from "./chatRouter";
import { voiceToTextService, type VoiceToTextResult } from "./voiceToTextService";
import type {
  MicState,
  MicError,
  AudioCaptureChunk,
} from "./types";
import { toast, MessageBarColor } from "@/components";

export type MicStateListener = (state: MicState) => void;

export class MicManager {
  private listener: MicListener;
  private wakeWord: WakeWordDetector;
  private processor: SentenceProcessor;
  private router: ChatRouter;
  private playback: PlaybackCoordinator = NOOP_PLAYBACK_COORDINATOR;

  private state: MicState = "disabled";
  private stateListeners: Set<MicStateListener> = new Set();
  private storeUnsubscribe: (() => void) | null = null;
  private isFinalizingCommand = false;
  private pendingSTTPromises = 0;
  private sttQueue: Promise<void> = Promise.resolve();
  private lastSpeechTime = 0;
  private lastTranscriptTime = 0;
  private silenceCheckTimer: ReturnType<typeof setInterval> | null = null;
  private lastStopToastTime = 0;
  private readonly maxPendingWaitMs = 8500; // Matches osNativeSTTProvider HTTP timeout (8000ms) + buffer
  private readonly postTranscriptGraceMs = 450;
  private readonly idleWakeTimeoutMs = 15000; // Disarm if user says "Mira" alone and never speaks a command

  constructor(
    listener = micListener,
    wakeWord = wakeWordDetector,
    processor = sentenceProcessor,
    router = chatRouter
  ) {
    this.listener = listener;
    this.wakeWord = wakeWord;
    this.processor = processor;
    this.router = router;

    this.start = this.start.bind(this);
    this.stop = this.stop.bind(this);
    this.toggle = this.toggle.bind(this);
    this.stopSilenceMonitoringLoop = this.stopSilenceMonitoringLoop.bind(this);

    this.bindListenerEvents();
    this.initStoreSubscription();

    // Subscribe to local Voice-to-Text provider events
    voiceToTextService.onText((result: VoiceToTextResult) => {
      this.handleSpeechInput(result);
    });
  }

  /**
   * Registers an optional playback coordinator (e.g., TTS engine) for echo
   * suppression, volume ducking, and voice stop commands.
   */
  public setPlaybackCoordinator(coordinator: PlaybackCoordinator | null): void {
    this.playback = coordinator ?? NOOP_PLAYBACK_COORDINATOR;
  }

  public getState(): MicState {
    return this.state;
  }

  public addStateListener(listener: MicStateListener): () => void {
    this.stateListeners.add(listener);
    listener(this.state);
    return () => {
      this.stateListeners.delete(listener);
    };
  }

  private setState(next: MicState): void {
    if (this.state !== next) {
      this.state = next;
      this.stateListeners.forEach((fn) => {
        try {
          fn(next);
        } catch (e) {
          console.debug("[MicManager] Error in state listener:", e);
        }
      });

      if (typeof window !== "undefined") {
        window.dispatchEvent(
          new CustomEvent("mira:mic_state_change", {
            detail: {
              state: next,
              isListening: next === "listening" || next === "collecting_command",
              isCollecting: next === "collecting_command",
            },
          })
        );
      }
    }
  }

  /**
   * Plays a subtle two-tone activation chime via Web Audio API when "Mira" is detected.
   */
  private playActivationChime(): void {
    if (typeof window === "undefined") return;
    try {
      const AudioCtx =
        window.AudioContext ||
        (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext;
      const ctx = new AudioCtx();
      const osc = ctx.createOscillator();
      const gain = ctx.createGain();

      osc.type = "sine";
      osc.connect(gain);
      gain.connect(ctx.destination);

      const now = ctx.currentTime;
      osc.frequency.setValueAtTime(587.33, now); // D5
      osc.frequency.exponentialRampToValueAtTime(880, now + 0.1); // A5

      gain.gain.setValueAtTime(0.12, now);
      gain.gain.exponentialRampToValueAtTime(0.001, now + 0.22);

      osc.start(now);
      osc.stop(now + 0.22);
      setTimeout(() => {
        try {
          ctx.close();
        } catch {}
      }, 300);
    } catch (e) {
      console.debug("[MicManager] Chime error:", e);
    }
  }

  private bindListenerEvents(): void {
    this.listener.setOnAudioChunk((chunk: AudioCaptureChunk) => {
      this.handleAudioChunk(chunk);
    });

    this.listener.setOnSilence((silenceDurationMs: number) => {
      if (this.playback.isDucked() && silenceDurationMs >= 1800) {
        this.playback.restoreVolume();
      }
      this.handleSilence(silenceDurationMs);
    });

    this.listener.setOnSpeechStart(() => {
      this.lastSpeechTime = Date.now();
      if (this.state === "listening") {
        console.log("[MicManager] Voice activity detected. Recording utterance...");
      }
    });

    this.listener.setOnSpeechActivity(() => {
      this.lastSpeechTime = Date.now();
    });

    this.listener.setOnError((error: MicError) => {
      this.handleMicError(error);
    });

    this.listener.setOnStatusChange((isListening: boolean) => {
      if (!isListening) {
        if (this.playback.isDucked()) {
          this.playback.restoreVolume();
        }
        if (this.state !== "disabled") {
          this.setState("idle");
        }
      }
    });
  }

  private initStoreSubscription(): void {
    if (this.storeUnsubscribe) return;

    this.storeUnsubscribe = useVoiceStore.subscribe((state, prevState) => {
      if (!prevState.isMicOn && state.isMicOn) {
        this.start().catch((err) => {
          console.error("[MicManager] Auto-start on mic toggle failed:", err);
        });
      } else if (prevState.isMicOn && !state.isMicOn) {
        this.stop();
      }
    });

    if (useVoiceStore.getState().isMicOn) {
      this.start().catch(() => {});
    }
  }

  /**
   * Starts local microphone capture and connects to the local Engine STT event stream.
   */
  public async start(): Promise<void> {
    if (this.state === "listening" || this.state === "collecting_command") {
      return;
    }

    this.wakeWord.reset();
    this.processor.clear();
    this.isFinalizingCommand = false;
    this.lastSpeechTime = Date.now();
    this.lastTranscriptTime = 0;
    this.setState("listening");

    try {
      await voiceToTextService.start();
      console.log("[MicManager] Local VoiceToTextService active (Faster-Whisper).");
    } catch (err) {
      console.warn("[MicManager] Local VoiceToTextService start notice:", err);
    }

    try {
      await this.listener.start();
      console.log("[MicManager] Audio listener active.");
    } catch (listenerErr) {
      console.warn("[MicManager] Audio listener start notice:", listenerErr);
    }

    this.startSilenceMonitoringLoop();
  }

  public stop(): void {
    try {
      voiceToTextService.stop();
    } catch {}
    try {
      this.listener?.stop();
    } catch {}
    try {
      this.stopSilenceMonitoringLoop();
    } catch {}
    this.wakeWord.reset();
    this.processor.clear();
    this.isFinalizingCommand = false;
    this.playback.restoreVolume();
    this.setState("disabled");
  }

  public async toggle(): Promise<boolean> {
    const isCurrentlyOn = useVoiceStore.getState().isMicOn;
    const nextState = isCurrentlyOn ? "off" : "on";
    await useVoiceStore.getState().setMicrophoneState(nextState);
    return nextState === "on";
  }

  /**
   * Serializes audio chunk transcription strictly through local Faster-Whisper so
   * chunks are always processed in chronological order.
   */
  private handleAudioChunk(chunk: AudioCaptureChunk): void {
    if (!chunk.hasAudioEnergy) {
      return;
    }

    const isCollecting = this.wakeWord.getIsCollecting();
    this.pendingSTTPromises++;
    if (this.state === "listening" && isCollecting) {
      this.setState("collecting_command");
    }

    this.sttQueue = this.sttQueue
      .then(async () => {
        try {
          const result: VoiceToTextResult = await voiceToTextService.transcribeAudioBlob(chunk.blob);
          const text = (result.text || "").trim();
          console.log(
            `[MicManager] STT (${result.durationMs ?? 0}ms, ${result.provider}): "${text}"`
          );
          if (text) {
            this.handleSpeechInput({
              ...result,
              text,
              isFinal: true,
            });
          }
        } catch (err: unknown) {
          const errorMsg = (err as Error)?.message || "Local Faster-Whisper transcription failed.";
          console.warn(`[MicManager] Local STT error: ${errorMsg}`);
        } finally {
          this.pendingSTTPromises = Math.max(0, this.pendingSTTPromises - 1);
        }
      })
      .catch(() => {
        this.pendingSTTPromises = Math.max(0, this.pendingSTTPromises - 1);
      });
  }

  private getEffectiveSilenceMs(): number {
    const now = Date.now();
    const managerSilence = this.lastSpeechTime > 0 ? Math.max(0, now - this.lastSpeechTime) : 0;
    if (this.listener.getIsListening()) {
      if (this.listener.isCurrentlySpeaking() || this.listener.hasBufferedSpeech()) {
        return 0;
      }
      return Math.min(managerSilence, this.listener.getCurrentSilenceMs());
    }
    return managerSilence;
  }

  /**
   * Universal speech input handler fed strictly by local STT results.
   */
  public handleSpeechInput(result: VoiceToTextResult): void {
    const clean = (result.text || "").trim();
    if (!clean) return;

    const candidates =
      result.alternatives && result.alternatives.length > 0
        ? result.alternatives
        : [clean];

    // 1. Voice Playback Interrupt Check (Immediate Stop)
    // Note: Do NOT auto-duck volume on speech/noise while playing — speaker echo
    // causes repeated up/down volume pumping. Explicit "stop" commands still halt playback.
    const isVoicePlaying = this.playback.isPlaying();

    const stopMatch =
      candidates.find((t) => isVoiceStopCommand(t, isVoicePlaying)) ||
      (isVoiceStopCommand(clean, isVoicePlaying) ? clean : null);

    if (stopMatch) {
      console.log(`[MicManager] Voice stop command detected ("${stopMatch}"). Stopping playback immediately.`);
      this.playback.stopAll();
      this.playback.restoreVolume();

      this.wakeWord.reset();
      this.processor.clear();
      this.lastTranscriptTime = 0;
      this.setState("listening");

      const now = Date.now();
      if (now - this.lastStopToastTime >= 2000) {
        this.lastStopToastTime = now;
        toast.info("Voice playback stopped", {
          title: "Voice Stopped",
          color: MessageBarColor.Gray,
          duration: 3000,
        });
      }
      return;
    }

    // 2. Acoustic Echo & System Audio Suppression Gate
    const timeSincePlayback = Date.now() - this.playback.getLastPlaybackEnd();
    const isInEchoHangover = timeSincePlayback < 1200;
    const isEcho = this.playback.isEcho(clean);

    if (isVoicePlaying || isInEchoHangover || isEcho) {
      console.log(
        `[MicManager] Discarding speech (echo suppression: playing=${isVoicePlaying}, hangover=${isInEchoHangover}, isEcho=${isEcho}): "${clean}"`
      );
      return;
    }

    const now = Date.now();
    this.lastTranscriptTime = now;
    // Refresh lastSpeechTime only when live listener is not actively measuring speech
    // (or when it was never set), so delayed HTTP responses don't distort acoustic silence.
    if (!this.listener.getIsListening() || this.lastSpeechTime === 0) {
      this.lastSpeechTime = now;
    }

    // 3. Wake Word Detection ("Mira")
    if (!this.wakeWord.getIsCollecting()) {
      let detectedWake = false;
      for (const candidate of candidates) {
        const wakeCheck = this.wakeWord.processTranscription(candidate);
        if (wakeCheck.detected) {
          detectedWake = true;
          this.setState("collecting_command");
          this.playActivationChime();
          toast.info(
            wakeCheck.commandPart
              ? `Wake word detected! Command: "${wakeCheck.commandPart}"`
              : "Wake word detected! Listening for your command...",
            {
              title: "Mira Activated",
              color: MessageBarColor.Cyan,
              duration: 4000,
            }
          );
          if (wakeCheck.commandPart && result.isFinal) {
            this.processor.addSegment(wakeCheck.commandPart);
          }
          break;
        }
      }

      if (!detectedWake) {
        console.log(`[MicManager] Speech ignored (waiting for "Mira"): "${clean}"`);
      }
    } else if (result.isFinal) {
      const processed = this.wakeWord.processTranscription(clean);
      const segmentToAdd = processed.commandPart ?? "";
      if (segmentToAdd) {
        this.processor.addSegment(segmentToAdd);
        console.log(
          `[MicManager] Collected final segment: "${segmentToAdd}". Current command: "${this.processor.getRawText()}"`
        );
      } else {
        console.log(`[MicManager] Ignored repeated wake word without command: "${clean}"`);
      }
    }
  }

  public startSilenceMonitoringLoop(): void {
    if (this.silenceCheckTimer) {
      clearInterval(this.silenceCheckTimer);
    }
    this.silenceCheckTimer = setInterval(() => {
      if (this.state !== "listening" && this.state !== "collecting_command") {
        return;
      }
      const silenceDurationMs = this.getEffectiveSilenceMs();

      if (this.playback.isDucked() && silenceDurationMs >= 1800) {
        this.playback.restoreVolume();
      }

      if (this.wakeWord.getIsCollecting() && !this.isFinalizingCommand) {
        if (this.listener.isCurrentlySpeaking() || this.listener.hasBufferedSpeech()) {
          return;
        }
        if (this.pendingSTTPromises > 0) {
          return;
        }

        if (this.processor.hasContent()) {
          const transcriptAgeMs =
            this.lastTranscriptTime > 0 ? Date.now() - this.lastTranscriptTime : silenceDurationMs;
          if (
            this.processor.isSilenceTriggered(silenceDurationMs) &&
            transcriptAgeMs >= this.postTranscriptGraceMs
          ) {
            this.handleSilence(silenceDurationMs);
          }
        } else if (
          this.wakeWord.getLastDetectedAt() > 0 &&
          Date.now() - this.wakeWord.getLastDetectedAt() >= this.idleWakeTimeoutMs &&
          silenceDurationMs >= this.idleWakeTimeoutMs
        ) {
          console.log("[MicManager] Wake word armed timeout elapsed with no command. Resetting.");
          this.wakeWord.reset();
          this.processor.clear();
          this.setState("listening");
        }
      }
    }, 250);
  }

  public stopSilenceMonitoringLoop(): void {
    if (this.silenceCheckTimer) {
      clearInterval(this.silenceCheckTimer);
      this.silenceCheckTimer = null;
    }
  }

  private async handleSilence(silenceDurationMs: number): Promise<void> {
    if (!this.wakeWord.getIsCollecting() || this.isFinalizingCommand) {
      return;
    }
    if (this.listener.isCurrentlySpeaking() || this.listener.hasBufferedSpeech()) {
      return;
    }

    const effectiveSilence = Math.min(silenceDurationMs, this.getEffectiveSilenceMs());
    if (!this.processor.isSilenceTriggered(effectiveSilence)) {
      return;
    }

    this.isFinalizingCommand = true;
    try {
      if (this.pendingSTTPromises > 0) {
        const deadline = Date.now() + this.maxPendingWaitMs;
        while (this.pendingSTTPromises > 0 && Date.now() < deadline) {
          await new Promise((r) => setTimeout(r, 100));
        }
      }

      // If the user resumed speaking while waiting for STT, abort submission and keep collecting.
      if (
        this.listener.isCurrentlySpeaking() ||
        this.listener.hasBufferedSpeech() ||
        !this.processor.isSilenceTriggered(this.getEffectiveSilenceMs())
      ) {
        return;
      }

      await this.finalizeAndSubmitCommand();
    } finally {
      this.isFinalizingCommand = false;
    }
  }

  private async finalizeAndSubmitCommand(): Promise<void> {
    const validation = this.processor.validateAndFormatCommand();

    if (!validation.isValid) {
      this.playback.restoreVolume();
      console.log(
        `[MicManager] Command rejected (reason: ${validation.reason}, raw: "${validation.rawText}")`
      );

      if (validation.reason === "standalone_greeting") {
        toast.warning(
          `Ignored greeting "${validation.rawText}". Speak "Mira" followed by a command.`,
          {
            title: "Greeting Ignored",
            color: MessageBarColor.Yellow,
            duration: 4000,
          }
        );
      } else if (validation.reason === "incomplete_fragment") {
        toast.info(`Ignored fragment: "${validation.rawText}"`, {
          title: "Speech Fragment Ignored",
          color: MessageBarColor.Gray,
          duration: 3000,
        });
      } else if (validation.reason === "non_english") {
        toast.warning("Only English voice commands are supported.", {
          title: "English Only",
          color: MessageBarColor.Yellow,
          duration: 3500,
        });
      }

      this.wakeWord.reset();
      this.processor.clear();
      this.setState("listening");
      return;
    }

    console.log(
      `[MicManager] Valid voice command confirmed (${validation.wordCount} words): "${validation.command}"`
    );

    this.playback.restoreVolume();
    this.setState("submitting");

    try {
      await this.router.submitCommand(validation.command);
    } catch (err) {
      console.error("[MicManager] Failed to submit command to chat:", err);
    } finally {
      this.wakeWord.reset();
      this.processor.clear();
      this.lastSpeechTime = Date.now();
      if (voiceToTextService.getActiveProvider()?.getIsRunning?.() || this.listener.getIsListening()) {
        this.setState("listening");
      } else {
        this.setState("idle");
      }
    }
  }

  private handleMicError(error: MicError): void {
    if (error.type === "permission_denied") {
      toast.error(error.message, {
        title: "Microphone Access Denied",
        color: MessageBarColor.Red,
        duration: 6000,
      });
    } else if (error.type === "device_not_found") {
      toast.error(error.message, {
        title: "No Microphone Found",
        color: MessageBarColor.Red,
        duration: 6000,
      });
    }
    this.setState("idle");
  }

  public dispose(): void {
    this.stop();
    if (this.storeUnsubscribe) {
      this.storeUnsubscribe();
      this.storeUnsubscribe = null;
    }
    this.stateListeners.clear();
  }
}

export const micManager = new MicManager();
