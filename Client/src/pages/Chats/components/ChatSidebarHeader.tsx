import type { FC } from "react";
import { MessageSquare, PanelLeftClose, PanelLeftOpen, Search, Trash2 } from "lucide-react";
import { cn } from "@/lib/utils";

interface ChatSidebarHeaderProps {
  isCollapsed: boolean;
  isOverlayOpen: boolean;
  hasSessions: boolean;
  searchQuery: string;
  onSearchChange: (val: string) => void;
  onExpand: () => void;
  onCollapse: () => void;
  onDeleteAllClick: () => void;
}

export const ChatSidebarHeader: FC<ChatSidebarHeaderProps> = ({
  isCollapsed,
  isOverlayOpen,
  hasSessions,
  searchQuery,
  onSearchChange,
  onExpand,
  onCollapse,
  onDeleteAllClick,
}) => (
  <div className="relative w-full h-full flex items-center">
    <div
      className={cn(
        "absolute inset-0 flex items-center justify-center transition-all duration-200",
        isCollapsed && !isOverlayOpen
          ? "opacity-100 pointer-events-auto scale-100"
          : "opacity-0 pointer-events-none scale-90"
      )}
    >
      <button
        type="button"
        id="btn-sidebar-open"
        onClick={onExpand}
        title="Expand sidebar"
        aria-label="Expand sidebar"
        className="flex items-center justify-center w-8 h-8 rounded-lg text-zinc-400 hover:text-cyan-400 hover:bg-white/10 transition-colors cursor-pointer outline-none focus-visible:ring-1 focus-visible:ring-cyan-400"
      >
        <PanelLeftOpen className="w-4 h-4" />
      </button>
    </div>

    <div
      className={cn(
        "w-full flex flex-col gap-2 transition-[opacity,transform] duration-200",
        !isCollapsed || isOverlayOpen
          ? "opacity-100 pointer-events-auto translate-x-0"
          : "opacity-0 pointer-events-none -translate-x-2"
      )}
    >
      <div className="flex items-center justify-between w-full">
        <div className="flex items-center gap-2 min-w-0">
          <div className="flex items-center justify-center w-7 h-7 rounded-lg bg-blue-500/10 border border-blue-500/20 text-blue-400 shrink-0">
            <MessageSquare className="w-3.5 h-3.5" />
          </div>
          <span className="font-semibold text-xs tracking-wider text-zinc-100 uppercase truncate">
            Chats
          </span>
        </div>

        <div className="flex items-center gap-1 shrink-0">
          {hasSessions && (
            <button
              type="button"
              id="btn-sidebar-delete-all"
              onClick={onDeleteAllClick}
              title="Delete All Chats"
              aria-label="Delete All Chats"
              className="p-1 rounded-md text-zinc-400 hover:text-rose-400 hover:bg-rose-500/10 transition-colors cursor-pointer"
            >
              <Trash2 className="w-3.5 h-3.5" />
            </button>
          )}
          <button
            type="button"
            id="btn-sidebar-close"
            onClick={onCollapse}
            title="Close sidebar"
            aria-label="Close sidebar"
            className="p-1 rounded-md text-zinc-400 hover:text-zinc-100 hover:bg-white/10 transition-colors cursor-pointer"
          >
            <PanelLeftClose className="w-4 h-4" />
          </button>
        </div>
      </div>

      <div className="relative w-full">
        <Search className="absolute left-2.5 top-1/2 -translate-y-1/2 w-3.5 h-3.5 text-zinc-500 pointer-events-none" />
        <input
          type="text"
          id="input-sidebar-search"
          placeholder="Search by name or session ID..."
          value={searchQuery}
          onChange={(e) => onSearchChange(e.target.value)}
          className="w-full pl-8 pr-2.5 py-1 text-xs bg-zinc-900/90 border border-white/[0.08] rounded-md text-zinc-200 placeholder-zinc-500 focus:outline-none focus:border-cyan-500/60 focus:ring-1 focus:ring-inset focus:ring-cyan-500/40 transition-colors duration-150"
        />
      </div>
    </div>
  </div>
);
