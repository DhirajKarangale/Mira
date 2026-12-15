import { useMemo, type FC } from "react";
import { Mic, RefreshCw } from "lucide-react";
import {
  useMicrophoneStatusQuery,
  useToggleMicrophoneMutation,
  useUpdateMicrophoneAutoStartMutation,
  useVoiceConfigQuery,
  useUpdateVoiceConfigMutation,
} from "./queries";
import { MicrophoneStatusHeader } from "./components/MicrophoneStatusHeader";
import { VoiceControlConfigCard } from "./components/VoiceControlConfigCard";
import { MicrophonePrivacyCard } from "./components/MicrophonePrivacyCard";
import { MicrophoneDeviceCard } from "./components/MicrophoneDeviceCard";
import type { VoiceConfigUpdateRequest } from "@/services";
import { toast } from "@/components";
import { cn } from "@/lib/utils";
import { useVoiceStore } from "@/store/useVoiceStore";

export const MicrophonePage: FC = () => {
  const {
    data: micStatus,
    isFetching: statusFetching,
    refetch: refetchStatus,
  } = useMicrophoneStatusQuery();

  const {
    data: voiceConfig,
    isFetching: isVoiceConfigFetching,
    refetch: refetchVoiceConfig,
  } = useVoiceConfigQuery();

  const toggleMicMutation = useToggleMicrophoneMutation();
  const updateAutoStartMutation = useUpdateMicrophoneAutoStartMutation();
  const updateVoiceConfigMutation = useUpdateVoiceConfigMutation();

  const isOn = useMemo(() => {
    if (!micStatus) return false;
    return Boolean(
      micStatus.is_on ||
      (typeof micStatus.state === "string" && micStatus.state.toLowerCase() === "on")
    );
  }, [micStatus]);

  const autoStart = Boolean(
    voiceConfig?.mic_auto_start ?? (micStatus?.auto_start || micStatus?.mic_auto_start)
  );

  const handleToggleStatus = async () => {
    if (toggleMicMutation.isPending) return;
    const nextState = isOn ? "off" : "on";
    try {
      await toggleMicMutation.mutateAsync(nextState);
      useVoiceStore.setState({ isMicOn: nextState === "on" });
    } catch (err: unknown) {
      const msg = (err as Error)?.message || "Failed to toggle microphone state.";
      toast.error(msg, { title: "Microphone Error" });
    }
  };

  const handleToggleAutoStart = async () => {
    if (updateAutoStartMutation.isPending || updateVoiceConfigMutation.isPending) return;
    const nextVal = !autoStart;
    try {
      await Promise.all([
        updateAutoStartMutation.mutateAsync(nextVal),
        updateVoiceConfigMutation.mutateAsync({ mic_auto_start: nextVal }),
      ]);
      useVoiceStore.setState({ micAutoStart: nextVal });
    } catch (err: unknown) {
      const msg = (err as Error)?.message || "Failed to update microphone auto-start.";
      toast.error(msg, { title: "Configuration Error" });
    }
  };

  const handleUpdateVoiceConfig = async (updates: VoiceConfigUpdateRequest) => {
    try {
      await updateVoiceConfigMutation.mutateAsync(updates);
    } catch (err: unknown) {
      const msg = (err as Error)?.message || "Failed to update voice configuration.";
      toast.error(msg, { title: "Voice Configuration Error" });
    }
  };

  const handleRefreshAll = async () => {
    await Promise.all([refetchStatus(), refetchVoiceConfig()]);
    toast.info("Synchronized microphone status and local voice settings.", {
      title: "System Synchronization",
    });
  };

  return (
    <div
      id="subpage-microphone-configurations"
      className="flex flex-col h-full w-full overflow-hidden select-none bg-zinc-950/40 text-zinc-100"
    >
      {/* Top Header Bar */}
      <div className="flex-none px-3.5 sm:px-6 py-3.5 sm:py-4 border-b border-white/[0.06] bg-zinc-950/60 backdrop-blur-md">
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 max-w-7xl mx-auto">
          <div className="flex items-center gap-3.5">
            <div className="flex items-center justify-center w-11 h-11 rounded-2xl bg-cyan-500/10 border border-cyan-500/25 text-cyan-400 shadow-[0_0_20px_rgba(6,182,212,0.2)] shrink-0">
              <Mic className="w-5 h-5" />
            </div>
            <div>
              <div className="flex items-center gap-2 flex-wrap">
                <h1 className="text-xl font-bold tracking-tight text-white">
                  Voice & Mic
                </h1>
                <span className="px-2 py-0.5 rounded-full text-[10px] font-semibold uppercase tracking-wider bg-emerald-500/10 text-emerald-400 border border-emerald-500/20">
                  100% Local Offline
                </span>
              </div>
              <p className="text-xs text-zinc-400 mt-0.5">
                Local Faster-Whisper speech recognition (STT), wake-word activation, and Paradee hf_alpha speech synthesis (TTS)
              </p>
            </div>
          </div>

          <button
            type="button"
            id="btn-refresh-mic-and-voice"
            onClick={handleRefreshAll}
            disabled={statusFetching || isVoiceConfigFetching}
            title="Refresh microphone & local voice settings"
            className="p-2 rounded-xl bg-zinc-900/80 border border-white/[0.08] text-zinc-400 hover:text-white hover:bg-white/[0.04] transition-all cursor-pointer disabled:opacity-50 shrink-0 self-start sm:self-auto"
          >
            <RefreshCw
              className={cn(
                "w-4 h-4",
                (statusFetching || isVoiceConfigFetching) && "animate-spin text-cyan-400"
              )}
            />
          </button>
        </div>
      </div>

      {/* Main Content Viewport */}
      <div
        id="microphone-subpage-viewport"
        className="flex-1 overflow-y-auto px-3.5 sm:px-6 py-4 sm:py-6"
      >
        <div className="max-w-7xl mx-auto space-y-6">
          <MicrophoneStatusHeader
            isOn={isOn}
            stateLoading={toggleMicMutation.isPending}
            autoStart={autoStart}
            autoStartLoading={updateAutoStartMutation.isPending || updateVoiceConfigMutation.isPending}
            onToggleStatus={handleToggleStatus}
            onToggleAutoStart={handleToggleAutoStart}
            onRefresh={() => refetchStatus()}
            refreshing={statusFetching}
          />

          <VoiceControlConfigCard
            voiceConfig={voiceConfig}
            onUpdateVoiceConfig={handleUpdateVoiceConfig}
            isUpdating={updateVoiceConfigMutation.isPending}
          />

          <MicrophoneDeviceCard isOn={isOn} autoStart={autoStart} />

          <MicrophonePrivacyCard />

          <div className="pt-4 pb-2 text-center text-xs text-zinc-500 font-mono flex items-center justify-center gap-2">
            <span>MIRA Local Voice Engine</span>
            <span>•</span>
            <span>Faster-Whisper tiny.en (STT) & Paradee hf_alpha (TTS)</span>
            <span>•</span>
            <span>Zero Cloud Calls</span>
          </div>
        </div>
      </div>
    </div>
  );
};

export default MicrophonePage;
