import type { ChangeEvent, FC, KeyboardEvent, RefObject } from "react";
import {
  ArrowDown,
  ArrowRight,
  KeyRound,
  Mic,
  MicOff,
  RefreshCw,
  Send,
  ShieldCheck,
  Sparkles,
} from "lucide-react";
import { cn } from "@/lib/utils";
import type { SendingSessionDetails } from "@/store/useChatStore";

interface ChatComposerProps {
  textareaRef: RefObject<HTMLTextAreaElement | null>;
  inputText: string;
  selectedSessionId: string | null;
  hasMessages: boolean;
  showScrollBottom: boolean;
  isAutoScrolling: boolean;
  hasLlmKeys: boolean;
  isAiConfigsLoading: boolean;
  isMicOn: boolean;
  isCollectingCommand: boolean;
  isCurrentSessionSending: boolean;
  sendingSessions: Record<string, SendingSessionDetails>;
  sessionsError: string | null;
  onScrollToBottom: () => void;
  onNavigateAiConfig: () => void;
  onInputChange: (e: ChangeEvent<HTMLTextAreaElement>) => void;
  onKeyDown: (e: KeyboardEvent<HTMLTextAreaElement>) => void;
  onToggleMic: () => void;
  onSendClick: () => void;
}

export const ChatComposer: FC<ChatComposerProps> = ({
  textareaRef,
  inputText,
  selectedSessionId,
  hasMessages,
  showScrollBottom,
  isAutoScrolling,
  hasLlmKeys,
  isAiConfigsLoading,
  isMicOn,
  isCollectingCommand,
  isCurrentSessionSending,
  sendingSessions,
  sessionsError,
  onScrollToBottom,
  onNavigateAiConfig,
  onInputChange,
  onKeyDown,
  onToggleMic,
  onSendClick,
}) => {
  const isWaitingLocked =
    isCurrentSessionSending &&
    Boolean(
      selectedSessionId &&
        sendingSessions[selectedSessionId] &&
        Date.now() - sendingSessions[selectedSessionId].startedAt <= 20000
    );
  const canSend =
    Boolean(inputText.trim()) &&
    (hasLlmKeys || isAiConfigsLoading) &&
    !isWaitingLocked;

  return (
    <footer className="relative p-3 sm:p-4 border-t border-white/[0.08] bg-zinc-950/70 backdrop-blur-md shrink-0 z-10">
      {showScrollBottom && selectedSessionId && hasMessages && (
        <div className="absolute -top-12 right-4 sm:right-8 pointer-events-none z-30">
          <button
            type="button"
            id="btn-scroll-to-bottom"
            onClick={onScrollToBottom}
            disabled={isAutoScrolling}
            title={isAutoScrolling ? "Scrolling to bottom..." : "Scroll to latest messages"}
            aria-label="Scroll to latest messages"
            className={cn(
              "pointer-events-auto flex items-center justify-center w-9 h-9 rounded-full bg-zinc-900/95 hover:bg-zinc-800 text-cyan-400 hover:text-cyan-300 border border-cyan-500/40 hover:border-cyan-400/70 shadow-[0_4px_16px_rgba(0,0,0,0.6),0_0_12px_rgba(6,182,212,0.2)] backdrop-blur-md transition-all duration-200 animate-in fade-in slide-in-from-bottom-2",
              isAutoScrolling
                ? "opacity-40 cursor-not-allowed pointer-events-none scale-95"
                : "cursor-pointer hover:scale-110 active:scale-95"
            )}
          >
            <ArrowDown className="w-4 h-4" />
          </button>
        </div>
      )}

      <div className="max-w-6xl mx-auto w-full px-2 sm:px-6 space-y-2">
        {!hasLlmKeys && !isAiConfigsLoading && (
          <div
            id="chat-missing-llm-keys-banner"
            className="flex flex-col sm:flex-row items-center justify-between gap-3 p-3 px-4 rounded-xl border border-amber-500/30 bg-amber-500/10 backdrop-blur-xl animate-in fade-in duration-200 shadow-md shadow-amber-500/5 mb-2"
          >
            <div className="flex items-center gap-2.5 text-xs text-amber-200">
              <KeyRound className="w-4 h-4 text-amber-400 shrink-0" />
              <span>
                You don't have any LLM API keys configured. You cannot send messages until you add an LLM API key.
              </span>
            </div>
            <button
              type="button"
              id="btn-route-to-ai-config"
              onClick={onNavigateAiConfig}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-semibold bg-gradient-to-r from-amber-600 to-orange-600 hover:from-amber-500 hover:to-orange-500 text-white shadow-md shadow-amber-500/20 transition-all duration-200 active:scale-95 cursor-pointer shrink-0"
            >
              <KeyRound className="w-3.5 h-3.5" />
              <span>Add LLM Keys in AI Config</span>
              <ArrowRight className="w-3.5 h-3.5" />
            </button>
          </div>
        )}

        <div className="relative flex items-end gap-2 bg-zinc-900/90 border border-white/[0.1] focus-within:border-cyan-500/50 focus-within:ring-1 focus-within:ring-cyan-500/30 rounded-2xl p-2 transition-all">
          <textarea
            ref={textareaRef}
            id="input-chat-message"
            rows={1}
            value={inputText}
            onChange={onInputChange}
            onKeyDown={onKeyDown}
            placeholder={
              !hasLlmKeys && !isAiConfigsLoading
                ? "Add LLM keys in Configurations > AI Config to chat with MIRA..."
                : selectedSessionId
                  ? "Type your message... (Enter to send, Shift+Enter for new line)"
                  : "Type a prompt to start a new chat session..."
            }
            className="flex-1 max-h-44 min-h-[38px] bg-transparent resize-none text-xs sm:text-[13px] text-zinc-100 placeholder-zinc-500 focus:outline-none px-2 py-1.5 leading-relaxed overflow-y-auto"
          />

          <button
            type="button"
            id="btn-chat-mic-toggle"
            onClick={onToggleMic}
            title={
              isCollectingCommand
                ? "Mira is listening to your command... (Click to mute)"
                : isMicOn
                  ? "Microphone is Active: Say 'Mira' to talk (Click to mute)"
                  : "Microphone is Muted: Click to enable voice input"
            }
            aria-label="Toggle microphone"
            className={cn(
              "p-2 rounded-xl font-medium transition-all duration-150 flex items-center justify-center shrink-0 cursor-pointer shadow-md",
              isCollectingCommand
                ? "bg-cyan-500/20 text-cyan-300 border border-cyan-400/50 shadow-cyan-500/30 animate-pulse"
                : isMicOn
                  ? "bg-emerald-500/20 text-emerald-300 border border-emerald-500/30 hover:bg-emerald-500/30 shadow-emerald-500/20"
                  : "bg-zinc-800 text-zinc-400 hover:text-zinc-200 hover:bg-zinc-700/80"
            )}
          >
            {isCollectingCommand ? (
              <Sparkles className="w-4 h-4 text-cyan-300 animate-spin" />
            ) : isMicOn ? (
              <Mic className="w-4 h-4 text-emerald-400 animate-pulse" />
            ) : (
              <MicOff className="w-4 h-4 text-zinc-400" />
            )}
          </button>

          <button
            type="button"
            id="btn-send-message"
            onClick={onSendClick}
            disabled={!canSend}
            title={
              !hasLlmKeys && !isAiConfigsLoading
                ? "LLM API key required to send messages"
                : isCurrentSessionSending
                  ? "Waiting for AI response... (Click after 20s to unlock)"
                  : "Send message (Enter)"
            }
            aria-label="Send message"
            className={cn(
              "p-2 rounded-xl text-white font-medium transition-all duration-150 flex items-center justify-center shrink-0 cursor-pointer shadow-md",
              canSend && hasLlmKeys
                ? "bg-gradient-to-r from-blue-600 to-cyan-600 hover:from-blue-500 hover:to-cyan-500 active:scale-95 shadow-cyan-500/20"
                : "bg-zinc-800 text-zinc-500 opacity-60 cursor-not-allowed"
            )}
          >
            {isCurrentSessionSending ? (
              <RefreshCw className="w-4 h-4 animate-spin text-cyan-300" />
            ) : (
              <Send className="w-4 h-4" />
            )}
          </button>
        </div>

        <div className="flex flex-col sm:flex-row items-center justify-between gap-2 px-2 pt-1 text-[11px] text-zinc-400">
          <div className="flex items-center gap-1.5 text-zinc-400 text-[11px] text-center sm:text-left select-none">
            <ShieldCheck className="w-3.5 h-3.5 text-cyan-400/80 shrink-0" />
            <span>
              All chats are stored locally in secure, encrypted storage. Nobody else can read or alter them. Chats are not stored in the cloud or used for any other purposes.
            </span>
          </div>
          {sessionsError && (
            <span className="text-red-400 shrink-0 font-mono text-[10px]">Offline fallback active</span>
          )}
        </div>
      </div>
    </footer>
  );
};
