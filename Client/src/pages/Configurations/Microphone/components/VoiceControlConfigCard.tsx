import { useState, useEffect, useMemo, useCallback, type FC } from "react";
import {
  Volume2,
  Keyboard,
  Loader2,
  Play,
  Square,
  Mic,
  Activity,
  ShieldCheck,
  Cpu,
  Radio,
  RefreshCw,
} from "lucide-react";
import type { VoiceConfig, VoiceConfigUpdateRequest } from "@/services";
import { useVoiceStore } from "@/store/useVoiceStore";
import { cn } from "@/lib/utils";
import {
  PARADEE_VOICE_ID,
  PARADEE_SAMPLE_RATE,
  PARADEE_MODEL_NAME,
  getTTSHealth,
  audioPlayer,
  type ParadeeTTSHealth,
} from "@/modules/voice";
import { voiceToTextService } from "@/modules/mic";
import { toast } from "@/components";

interface VoiceControlConfigCardProps {
  voiceConfig: VoiceConfig | null | undefined;
  onUpdateVoiceConfig: (updates: VoiceConfigUpdateRequest) => Promise<void>;
  isUpdating?: boolean;
}

const DEFAULT_SAMPLE_TEXT =
  "Hello! I am Mira, your local AI assistant. It is 2026, and everything runs 100% offline on your computer.";

export const VoiceControlConfigCard: FC<VoiceControlConfigCardProps> = ({
  voiceConfig,
  onUpdateVoiceConfig,
  isUpdating = false,
}) => {
  const isMasterEnabled = Boolean(voiceConfig?.voice_enable_master);
  const isWhileTypingEnabled = isMasterEnabled && Boolean(voiceConfig?.voice_enable_while_typing);

  const isMicOn = useVoiceStore((s) => s.isMicOn);
  const micAutoStart = useVoiceStore((s) => s.micAutoStart);

  const [ttsHealth, setTtsHealth] = useState<ParadeeTTSHealth | null>(null);
  const [ttsHealthError, setTtsHealthError] = useState<string | null>(null);
  const [isCheckingHealth, setIsCheckingHealth] = useState(false);
  const [isTestingVoice, setIsTestingVoice] = useState(false);
  const [sampleText, setSampleText] = useState(DEFAULT_SAMPLE_TEXT);

  const activeSTTProvider = useMemo(() => {
    try {
      return voiceToTextService.getActiveProvider();
    } catch {
      return null;
    }
  }, []);

  const refreshTTSHealth = useCallback(async () => {
    setIsCheckingHealth(true);
    try {
      const data = await getTTSHealth();
      setTtsHealth(data);
      setTtsHealthError(null);
    } catch (err: unknown) {
      setTtsHealth(null);
      setTtsHealthError((err as Error)?.message || "Engine TTS endpoint unreachable");
    } finally {
      setIsCheckingHealth(false);
    }
  }, []);

  useEffect(() => {
    refreshTTSHealth();
  }, [refreshTTSHealth]);

  const handleTestVoice = async () => {
    if (isTestingVoice) {
      audioPlayer.stop();
      setIsTestingVoice(false);
      return;
    }
    const textToSpeak = sampleText.trim() || DEFAULT_SAMPLE_TEXT;
    setIsTestingVoice(true);
    try {
      const res = await audioPlayer.testVoice(textToSpeak, { speed: 1.0 });
      if (res.success) {
        toast.success("Playing local offline Paradee (hf_alpha) voice sample.", {
          title: "Paradee TTS Test",
        });
        refreshTTSHealth();
      } else {
        toast.error(res.error || "Local Paradee TTS synthesis failed.", {
          title: "Paradee TTS Error",
        });
      }
    } catch (err: unknown) {
      toast.error((err as Error)?.message || "Audio sample test failed", {
        title: "Playback Error",
      });
    } finally {
      setIsTestingVoice(false);
    }
  };

  const handleToggleMaster = async () => {
    if (isUpdating) return;
    const nextMaster = !isMasterEnabled;
    await onUpdateVoiceConfig({
      voice_enable_master: nextMaster,
      ...(!nextMaster ? { voice_enable_while_typing: false } : {}),
    });
  };

  const handleToggleWhileTyping = async () => {
    if (isUpdating || !isMasterEnabled) return;
    const nextWhileTyping = !isWhileTypingEnabled;
    await onUpdateVoiceConfig({
      voice_enable_while_typing: nextWhileTyping,
    });
  };

  const isTtsOnline = ttsHealth?.status === "ok";
  const cacheStats = ttsHealth?.cache;
  const cacheMb = cacheStats ? (cacheStats.bytes / (1024 * 1024)).toFixed(2) : "0.00";
  const cacheMaxMb = cacheStats ? (cacheStats.max_bytes / (1024 * 1024)).toFixed(0) : "32";

  return (
    <div
      id="voice-control-config-card"
      className="relative overflow-hidden rounded-2xl border border-white/[0.08] bg-zinc-900/50 backdrop-blur-xl shadow-xl transition-all space-y-0"
    >
      {/* Background ambient lighting */}
      <div className="absolute -top-20 -right-20 w-64 h-64 bg-cyan-500/10 rounded-full blur-3xl pointer-events-none" />
      <div className="absolute -bottom-20 -left-20 w-64 h-64 bg-indigo-500/10 rounded-full blur-3xl pointer-events-none" />

      {/* 1. Header */}
      <div className="relative p-5 sm:p-6 border-b border-white/[0.06] bg-zinc-950/40 flex flex-col sm:flex-row sm:items-center justify-between gap-4">
        <div className="flex items-center gap-3">
          <div className="flex items-center justify-center w-10 h-10 rounded-xl bg-cyan-500/10 border border-cyan-500/20 text-cyan-400 shrink-0 shadow-[0_0_15px_rgba(6,182,212,0.15)]">
            <Volume2 className="w-5 h-5" />
          </div>
          <div>
            <div className="flex items-center gap-2 flex-wrap">
              <h2 className="text-base sm:text-lg font-bold text-white tracking-tight">
                Voice Output & Speech Settings
              </h2>
              <span className="px-2 py-0.5 rounded-full text-[10px] font-mono font-medium border border-emerald-500/25 bg-emerald-500/10 text-emerald-300">
                Paradee ({PARADEE_VOICE_ID}) · Offline ONNX
              </span>
            </div>
            <p className="text-xs text-zinc-400 mt-0.5">
              100% local offline English speech synthesis powered by Paradee-8M-v1.3 ({PARADEE_VOICE_ID}, zero API keys, zero cloud calls)
            </p>
          </div>
        </div>

        {isUpdating && (
          <div className="inline-flex items-center gap-1.5 px-3 py-1 rounded-full text-xs font-mono text-cyan-300 bg-cyan-500/10 border border-cyan-500/20 self-start sm:self-auto">
            <Loader2 className="w-3.5 h-3.5 animate-spin text-cyan-400" />
            <span>Saving in Vault...</span>
          </div>
        )}
      </div>

      {/* 2. Master Toggle & While-Typing Switch Grid */}
      <div className="relative p-5 sm:p-6 grid grid-cols-1 md:grid-cols-2 gap-4 bg-zinc-950/20">
        <div
          id="setting-voice-enable-master"
          className={cn(
            "flex flex-col justify-between rounded-xl border p-4 transition-all duration-200",
            isMasterEnabled
              ? "border-cyan-500/30 bg-gradient-to-br from-cyan-950/25 via-zinc-950/60 to-zinc-950/40 shadow-[0_0_20px_rgba(6,182,212,0.06)]"
              : "border-white/[0.06] bg-zinc-950/40 hover:border-white/10"
          )}
        >
          <div className="space-y-2">
            <div className="flex items-start justify-between gap-3">
              <div className="flex items-center gap-2.5">
                <div
                  className={cn(
                    "flex items-center justify-center w-8 h-8 rounded-lg shrink-0",
                    isMasterEnabled
                      ? "bg-cyan-500/20 text-cyan-300 border border-cyan-500/30"
                      : "bg-zinc-800/60 text-zinc-500 border border-white/[0.06]"
                  )}
                >
                  <Volume2 className="w-4 h-4" />
                </div>
                <div>
                  <h3 className="text-sm font-semibold text-white tracking-tight">
                    Master Voice Output
                  </h3>
                  <span className="text-[10px] font-mono text-zinc-400">
                    Global Audio Speech Toggle
                  </span>
                </div>
              </div>

              <button
                type="button"
                role="switch"
                aria-checked={isMasterEnabled}
                onClick={handleToggleMaster}
                disabled={isUpdating}
                className={cn(
                  "relative inline-flex h-6 w-11 shrink-0 cursor-pointer rounded-full border-2 border-transparent transition-colors duration-200 ease-in-out focus:outline-none focus:ring-2 focus:ring-cyan-500/50 disabled:opacity-50",
                  isMasterEnabled ? "bg-cyan-500" : "bg-zinc-700"
                )}
              >
                <span
                  className={cn(
                    "pointer-events-none inline-block h-5 w-5 transform rounded-full bg-white shadow-lg ring-0 transition duration-200 ease-in-out",
                    isMasterEnabled ? "translate-x-5" : "translate-x-0"
                  )}
                />
              </button>
            </div>
            <p className="text-xs text-zinc-400 leading-relaxed">
              When enabled, MIRA speaks responses aloud using the local Paradee {PARADEE_VOICE_ID} voice engine.
            </p>
          </div>
        </div>

        <div
          id="setting-voice-while-typing"
          className={cn(
            "flex flex-col justify-between rounded-xl border p-4 transition-all duration-200",
            !isMasterEnabled
              ? "opacity-50 border-white/[0.04] bg-zinc-950/20 cursor-not-allowed"
              : isWhileTypingEnabled
              ? "border-sky-500/30 bg-gradient-to-br from-sky-950/25 via-zinc-950/60 to-zinc-950/40 shadow-[0_0_20px_rgba(14,165,233,0.06)]"
              : "border-white/[0.06] bg-zinc-950/40 hover:border-white/10"
          )}
        >
          <div className="space-y-2">
            <div className="flex items-start justify-between gap-3">
              <div className="flex items-center gap-2.5">
                <div
                  className={cn(
                    "flex items-center justify-center w-8 h-8 rounded-lg shrink-0",
                    isWhileTypingEnabled
                      ? "bg-sky-500/20 text-sky-300 border border-sky-500/30"
                      : "bg-zinc-800/60 text-zinc-500 border border-white/[0.06]"
                  )}
                >
                  <Keyboard className="w-4 h-4" />
                </div>
                <div>
                  <h3 className="text-sm font-semibold text-white tracking-tight">
                    Voice While Typing
                  </h3>
                  <span className="text-[10px] font-mono text-zinc-400">
                    Keyboard Chat Speech
                  </span>
                </div>
              </div>

              <button
                type="button"
                role="switch"
                aria-checked={isWhileTypingEnabled}
                onClick={handleToggleWhileTyping}
                disabled={isUpdating || !isMasterEnabled}
                className={cn(
                  "relative inline-flex h-6 w-11 shrink-0 cursor-pointer rounded-full border-2 border-transparent transition-colors duration-200 ease-in-out focus:outline-none focus:ring-2 focus:ring-sky-500/50 disabled:opacity-50",
                  isWhileTypingEnabled ? "bg-sky-500" : "bg-zinc-700"
                )}
              >
                <span
                  className={cn(
                    "pointer-events-none inline-block h-5 w-5 transform rounded-full bg-white shadow-lg ring-0 transition duration-200 ease-in-out",
                    isWhileTypingEnabled ? "translate-x-5" : "translate-x-0"
                  )}
                />
              </button>
            </div>
            <p className="text-xs text-zinc-400 leading-relaxed">
              When enabled, typed messages in the chat interface will also receive voice audio responses.
            </p>
          </div>
        </div>
      </div>

      {/* 3. Local Paradee hf_alpha Voice Card & Sample Tester */}
      <div className="p-5 sm:p-6 border-t border-white/[0.06] bg-zinc-950/30 space-y-4">
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <div className="flex items-center justify-center w-7 h-7 rounded-lg bg-emerald-500/10 border border-emerald-500/20 text-emerald-400">
              <Cpu className="w-3.5 h-3.5" />
            </div>
            <div>
              <h3 className="text-sm font-semibold text-white tracking-tight">
                Active Voice Engine: Paradee ({PARADEE_VOICE_ID})
              </h3>
              <p className="text-xs text-zinc-400">
                Single-voice ONNX bundle with strict English (en-US) G2P, steady loudness, and gapless playback
              </p>
            </div>
          </div>

          <div className="flex items-center gap-2 text-xs font-mono self-start sm:self-auto">
            <span className="px-2.5 py-0.5 rounded-full bg-emerald-500/15 text-emerald-300 border border-emerald-500/30 font-semibold flex items-center gap-1.5">
              <Radio className={cn("w-2.5 h-2.5", isTtsOnline ? "text-emerald-400 animate-pulse" : "text-zinc-500")} />
              {ttsHealth?.voice || PARADEE_VOICE_ID}
            </span>
            <button
              type="button"
              onClick={refreshTTSHealth}
              disabled={isCheckingHealth}
              title="Refresh local TTS health & cache stats"
              className="p-1.5 rounded-lg bg-white/[0.04] hover:bg-white/[0.08] border border-white/[0.08] text-zinc-400 hover:text-white transition-all cursor-pointer disabled:opacity-50"
            >
              <RefreshCw className={cn("w-3.5 h-3.5", isCheckingHealth && "animate-spin text-cyan-400")} />
            </button>
          </div>
        </div>

        <div className="p-4 rounded-xl border border-emerald-500/25 bg-emerald-950/15 space-y-3">
          <div className="flex flex-col sm:flex-row gap-2">
            <input
              type="text"
              id="input-paradee-sample-text"
              value={sampleText}
              onChange={(e) => setSampleText(e.target.value)}
              placeholder={DEFAULT_SAMPLE_TEXT}
              className="flex-1 px-3.5 py-2 rounded-lg text-xs bg-zinc-950/80 border border-white/[0.08] text-zinc-100 placeholder:text-zinc-600 focus:outline-none focus:border-emerald-500/50 focus:ring-1 focus:ring-emerald-500/30 transition-all"
            />
            <button
              type="button"
              id="btn-test-paradee-voice"
              onClick={handleTestVoice}
              className={cn(
                "px-4 py-2 rounded-lg text-xs font-semibold transition-all cursor-pointer border flex items-center justify-center gap-1.5 shrink-0",
                isTestingVoice
                  ? "bg-amber-500/20 text-amber-300 border-amber-500/40"
                  : "bg-emerald-500/20 hover:bg-emerald-500/30 text-emerald-200 border-emerald-500/40"
              )}
            >
              {isTestingVoice ? (
                <>
                  <Square className="w-3.5 h-3.5 text-amber-400 fill-amber-400" />
                  <span>Stop Sample</span>
                </>
              ) : (
                <>
                  <Play className="w-3.5 h-3.5 text-emerald-300 fill-emerald-300" />
                  <span>Test {PARADEE_VOICE_ID}</span>
                </>
              )}
            </button>
          </div>
          {ttsHealthError && (
            <p className="text-[11px] font-mono text-amber-300">
              Engine TTS status unavailable: {ttsHealthError}
            </p>
          )}
        </div>
      </div>

      {/* 4. Architecture Diagnostics Section */}
      <div className="p-5 sm:p-6 border-t border-white/[0.06] bg-zinc-950/60 space-y-4">
        <div className="flex items-center gap-2">
          <div className="flex items-center justify-center w-7 h-7 rounded-lg bg-emerald-500/10 border border-emerald-500/20 text-emerald-400">
            <Activity className="w-3.5 h-3.5" />
          </div>
          <div>
            <h3 className="text-sm font-semibold text-white tracking-tight">
              Active Voice & Speech Architecture Diagnostics
            </h3>
            <p className="text-xs text-zinc-400">
              Live inspection of independent Text-to-Speech (TTS) and Speech-to-Text (STT) modules
            </p>
          </div>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          {/* Diagnostic Card A: Voice Output (TTS) */}
          <div className="p-4 rounded-xl border border-white/[0.06] bg-zinc-900/40 space-y-3">
            <div className="flex items-center justify-between border-b border-white/[0.04] pb-2">
              <div className="flex items-center gap-2">
                <Volume2 className="w-4 h-4 text-cyan-400" />
                <span className="text-xs font-bold text-white uppercase tracking-wider">
                  Voice Output (Text-to-Speech)
                </span>
              </div>
              <span
                className={cn(
                  "text-[10px] font-mono px-2 py-0.5 rounded-full font-bold",
                  isTtsOnline
                    ? "bg-emerald-500/20 text-emerald-300 border border-emerald-500/30"
                    : "bg-amber-500/20 text-amber-300 border border-amber-500/30"
                )}
              >
                {isTtsOnline ? "Paradee Online" : "Offline / Unreachable"}
              </span>
            </div>

            <div className="space-y-2 text-xs font-mono">
              <div className="flex items-center justify-between text-zinc-400">
                <span>TTS Engine:</span>
                <span className="text-zinc-200 font-semibold">{PARADEE_MODEL_NAME}</span>
              </div>

              <div className="flex items-center justify-between text-zinc-400">
                <span>Active Voice:</span>
                <span className="text-emerald-300 font-bold">{PARADEE_VOICE_ID} (Strict English)</span>
              </div>

              <div className="flex items-center justify-between text-zinc-400">
                <span>G2P / Language:</span>
                <span className="text-sky-300">en-US (183k+ lexicon + ONNX)</span>
              </div>

              <div className="flex items-center justify-between text-zinc-400">
                <span>Sample Rate / Format:</span>
                <span className="text-cyan-300">{(ttsHealth?.sample_rate ?? PARADEE_SAMPLE_RATE) / 1000} kHz Mono PCM / WAV</span>
              </div>

              <div className="flex items-center justify-between text-zinc-400">
                <span>Word Timestamps:</span>
                <span className="text-zinc-300">
                  {ttsHealth?.timestamps_enabled ? "Enabled (/tts/timestamps)" : "Disabled (rebuild with --timestamps)"}
                </span>
              </div>

              <div className="flex items-center justify-between text-zinc-400">
                <span>LRU Audio Cache:</span>
                <span className="text-zinc-300">
                  {cacheStats
                    ? `${cacheStats.entries} entries · ${cacheMb}/${cacheMaxMb} MiB (${Math.round(cacheStats.hit_rate * 100)}% hit)`
                    : "—"}
                </span>
              </div>

              <div className="flex items-center justify-between text-zinc-400 pt-1 border-t border-white/[0.04]">
                <span>Privacy & Network:</span>
                <span className="text-emerald-400 flex items-center gap-1">
                  <ShieldCheck className="w-3.5 h-3.5" /> 100% Local Offline CPU
                </span>
              </div>
            </div>
          </div>

          {/* Diagnostic Card B: Voice Input (STT) */}
          <div className="p-4 rounded-xl border border-white/[0.06] bg-zinc-900/40 space-y-3">
            <div className="flex items-center justify-between border-b border-white/[0.04] pb-2">
              <div className="flex items-center gap-2">
                <Mic className="w-4 h-4 text-sky-400" />
                <span className="text-xs font-bold text-white uppercase tracking-wider">
                  Voice Input (Speech-to-Text)
                </span>
              </div>
              <span
                className={cn(
                  "text-[10px] font-mono px-2 py-0.5 rounded-full font-bold",
                  isMicOn
                    ? "bg-emerald-500/20 text-emerald-300 border border-emerald-500/30"
                    : "bg-zinc-800 text-zinc-400 border border-white/[0.06]"
                )}
              >
                {isMicOn ? "Microphone ON" : "Microphone Muted"}
              </span>
            </div>

            <div className="space-y-2 text-xs font-mono">
              <div className="flex items-center justify-between text-zinc-400">
                <span>Active STT Provider:</span>
                <span className="text-zinc-200 font-semibold">
                  {activeSTTProvider ? activeSTTProvider.name : "OS Native Neural STT (Faster-Whisper)"}
                </span>
              </div>

              <div className="flex items-center justify-between text-zinc-400">
                <span>Local Neural Model:</span>
                <span className="text-emerald-300">Faster-Whisper tiny.en (INT8 CPU)</span>
              </div>

              <div className="flex items-center justify-between text-zinc-400">
                <span>Transport:</span>
                <span className="text-sky-300">Local Engine HTTP + WebSocket</span>
              </div>

              <div className="flex items-center justify-between text-zinc-400">
                <span>Wake Word Detection:</span>
                <span className="text-cyan-300 font-semibold">&quot;Mira&quot; (Local Matcher)</span>
              </div>

              <div className="flex items-center justify-between text-zinc-400">
                <span>Input Language:</span>
                <span className="text-zinc-300">English (en / strictly English)</span>
              </div>

              <div className="flex items-center justify-between text-zinc-400">
                <span>Auto-Start on Boot:</span>
                <span className="text-zinc-300">{micAutoStart ? "Enabled" : "Disabled"}</span>
              </div>

              <div className="flex items-center justify-between text-zinc-400 pt-1 border-t border-white/[0.04]">
                <span>Privacy & Network:</span>
                <span className="text-emerald-400 flex items-center gap-1">
                  <ShieldCheck className="w-3.5 h-3.5" /> 100% Local Offline (No Cloud STT)
                </span>
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
};
