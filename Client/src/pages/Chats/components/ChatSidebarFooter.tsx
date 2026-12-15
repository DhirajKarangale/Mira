import type { FC } from "react";
import { Trash2 } from "lucide-react";

interface ChatSidebarFooterProps {
  isCollapsed: boolean;
  isOverlayOpen: boolean;
  totalCount: number;
  hasSessions: boolean;
  onDeleteAllClick: () => void;
}

export const ChatSidebarFooter: FC<ChatSidebarFooterProps> = ({
  isCollapsed,
  isOverlayOpen,
  totalCount,
  hasSessions,
  onDeleteAllClick,
}) => (
  <div className="h-8 flex items-center justify-between px-3 text-xs text-zinc-400 font-mono select-none overflow-hidden whitespace-nowrap w-full">
    {!isCollapsed || isOverlayOpen ? (
      <>
        <span className="truncate">Total Chats: {totalCount}</span>
        {hasSessions && (
          <button
            type="button"
            id="btn-footer-delete-all"
            onClick={onDeleteAllClick}
            className="text-[11px] font-sans text-zinc-500 hover:text-rose-400 hover:bg-rose-500/10 px-1.5 py-0.5 rounded transition-colors cursor-pointer flex items-center gap-1"
            title="Delete All Chats"
          >
            <Trash2 className="w-3 h-3 text-rose-400" />
            <span>Delete All</span>
          </button>
        )}
      </>
    ) : (
      <span
        className="flex items-center justify-center min-w-[24px] h-6 px-1.5 rounded-full bg-zinc-900 border border-white/10 text-cyan-400 font-semibold text-[11px] shadow-sm"
        title={`Total Chats: ${totalCount}`}
      >
        {totalCount}
      </span>
    )}
  </div>
);
