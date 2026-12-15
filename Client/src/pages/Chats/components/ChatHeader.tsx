import type { FC } from "react";
import { Bot, Check, Copy, PanelLeftOpen, Plus } from "lucide-react";

interface ChatHeaderProps {
  selectedSessionId: string | null;
  activeChatName?: string;
  messageCount: number;
  copiedSessionId: string | null;
  onOpenMobileSidebar: () => void;
  onCopySessionId: (sid: string) => void;
  onStartNewChat: () => void;
}

export const ChatHeader: FC<ChatHeaderProps> = ({
  selectedSessionId,
  activeChatName,
  messageCount,
  copiedSessionId,
  onOpenMobileSidebar,
  onCopySessionId,
  onStartNewChat,
}) => (
  <header className="h-14 px-3 sm:px-6 border-b border-white/[0.08] bg-zinc-950/50 backdrop-blur-md flex items-center justify-between shrink-0 z-10">
    <div className="flex items-center gap-2 sm:gap-3 min-w-0">
      <button
        type="button"
        id="btn-chat-mobile-sidebar-toggle"
        onClick={onOpenMobileSidebar}
        title="Open chats drawer"
        aria-label="Open chats drawer"
        className="md:hidden flex items-center justify-center w-8 h-8 rounded-lg text-zinc-400 hover:text-cyan-400 hover:bg-white/10 transition-colors cursor-pointer shrink-0"
      >
        <PanelLeftOpen className="w-4 h-4" />
      </button>

      <div className="flex items-center justify-center w-8 h-8 rounded-lg bg-cyan-500/10 border border-cyan-500/20 text-cyan-400 shrink-0">
        <Bot className="w-4 h-4" />
      </div>

      {selectedSessionId ? (
        <div className="min-w-0 flex flex-col justify-center">
          <div className="flex items-center gap-2">
            <h1 className="text-xs sm:text-sm font-semibold text-zinc-100 truncate">
              {activeChatName || "Conversation"}
            </h1>
            {messageCount > 0 && (
              <span className="text-[11px] text-zinc-500 font-mono hidden sm:inline">
                • {messageCount} {messageCount === 1 ? "message" : "messages"}
              </span>
            )}
          </div>

          <div className="flex items-center gap-1.5 text-xs text-zinc-400 font-mono">
            <span className="text-zinc-500 text-[11px]">ID:</span>
            <span className="text-zinc-300 text-[11px] truncate max-w-[180px] sm:max-w-[340px]">
              {selectedSessionId}
            </span>
            <button
              type="button"
              onClick={() => onCopySessionId(selectedSessionId)}
              title="Copy Session ID"
              aria-label="Copy session ID"
              className="p-0.5 rounded text-zinc-500 hover:text-zinc-300 transition-colors cursor-pointer"
            >
              {copiedSessionId === selectedSessionId ? (
                <Check className="w-3 h-3 text-emerald-400" />
              ) : (
                <Copy className="w-3 h-3" />
              )}
            </button>
          </div>
        </div>
      ) : (
        <div className="flex items-center gap-2">
          <h1 className="text-sm font-semibold text-zinc-200">New Conversation</h1>
        </div>
      )}
    </div>

    <div className="flex items-center gap-2">
      <button
        type="button"
        id="btn-header-new-chat"
        onClick={onStartNewChat}
        className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-medium bg-gradient-to-r from-blue-600 to-cyan-600 hover:from-blue-500 hover:to-cyan-500 text-white shadow-sm shadow-blue-500/20 active:scale-95 transition-all cursor-pointer"
      >
        <Plus className="w-3.5 h-3.5" />
        <span>New Chat</span>
      </button>
    </div>
  </header>
);
