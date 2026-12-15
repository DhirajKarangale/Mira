import type { FC } from "react";
import { Bot } from "lucide-react";
import { CHAT_LOADING_MESSAGES } from "../constants";

interface ChatThinkingIndicatorProps {
  loadingMessageIndex: number;
  selectedSessionId: string | null;
  onCancel: (sessionId: string) => void;
}

export const ChatThinkingIndicator: FC<ChatThinkingIndicatorProps> = ({
  loadingMessageIndex,
  selectedSessionId,
  onCancel,
}) => (
  <div className="flex items-start gap-3 w-full animate-in fade-in slide-in-from-bottom-2 duration-300">
    <div className="flex items-center justify-center w-8 h-8 rounded-lg bg-cyan-500/10 border border-cyan-500/20 text-cyan-400 shrink-0 shadow-[0_0_15px_rgba(6,182,212,0.15)]">
      <Bot className="w-4 h-4 animate-pulse" />
    </div>
    <div className="flex flex-col space-y-1.5 max-w-[88%] sm:max-w-[80%]">
      <div className="flex items-center gap-2 px-1 text-[11px] text-zinc-500 font-mono">
        <span className="font-semibold text-cyan-400">Mira</span>
        <span className="inline-block w-1.5 h-1.5 rounded-full bg-cyan-400 animate-ping" />
      </div>
      <div className="px-4 py-3 rounded-2xl rounded-tl-sm bg-zinc-900/90 border border-cyan-500/30 text-xs sm:text-[13px] text-zinc-200 shadow-[0_0_25px_rgba(6,182,212,0.1)] flex items-center justify-between gap-3">
        <div className="flex items-center gap-2 min-w-0">
          <div className="flex items-center gap-1.5 shrink-0">
            <span className="w-2 h-2 rounded-full bg-cyan-400 animate-bounce [animation-delay:-0.3s]" />
            <span className="w-2 h-2 rounded-full bg-cyan-400 animate-bounce [animation-delay:-0.15s]" />
            <span className="w-2 h-2 rounded-full bg-cyan-400 animate-bounce" />
          </div>
          <span className="font-mono text-cyan-300 text-xs transition-all duration-300 animate-pulse truncate">
            {CHAT_LOADING_MESSAGES[loadingMessageIndex]}
          </span>
        </div>
        {selectedSessionId && (
          <button
            type="button"
            id="btn-cancel-waiting"
            onClick={() => onCancel(selectedSessionId)}
            title="Cancel waiting and unlock chat input"
            aria-label="Cancel waiting"
            className="px-2 py-0.5 text-[11px] font-sans text-zinc-400 hover:text-cyan-300 hover:bg-white/10 rounded-lg border border-white/10 hover:border-cyan-500/40 shrink-0 transition-colors cursor-pointer"
          >
            Cancel
          </button>
        )}
      </div>
    </div>
  </div>
);
