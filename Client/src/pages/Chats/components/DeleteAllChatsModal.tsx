import type { FC } from "react";
import { AlertTriangle, RefreshCw, Trash2 } from "lucide-react";
import { cn } from "@/lib/utils";
import { DELETE_ALL_CONFIRMATION_PHRASE } from "../constants";

interface DeleteAllChatsModalProps {
  isOpen: boolean;
  confirmText: string;
  isDeletingAll: boolean;
  onConfirmTextChange: (val: string) => void;
  onClose: () => void;
  onConfirm: () => void;
}

export const DeleteAllChatsModal: FC<DeleteAllChatsModalProps> = ({
  isOpen,
  confirmText,
  isDeletingAll,
  onConfirmTextChange,
  onClose,
  onConfirm,
}) => {
  if (!isOpen) return null;
  const isConfirmed =
    confirmText.trim().toUpperCase() === DELETE_ALL_CONFIRMATION_PHRASE;

  return (
    <div
      id="modal-delete-all-chats-confirmation"
      className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-black/80 backdrop-blur-sm animate-in fade-in duration-150"
      onClick={() => {
        if (!isDeletingAll) onClose();
      }}
    >
      <div
        className="w-full max-w-lg rounded-2xl bg-zinc-900 border border-rose-500/30 shadow-2xl p-6 space-y-5 animate-in zoom-in-95 duration-150 select-none"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-start gap-4">
          <div className="w-11 h-11 rounded-xl bg-rose-500/15 border border-rose-500/30 text-rose-400 flex items-center justify-center shrink-0">
            <AlertTriangle className="w-6 h-6 text-rose-400" />
          </div>
          <div className="space-y-1.5 min-w-0 flex-1">
            <h3 className="text-base font-semibold text-zinc-100">Delete All Chat Sessions?</h3>
            <p className="text-xs text-zinc-300 leading-relaxed">
              This action is <span className="font-semibold text-rose-400">permanent and irreversible</span>. All chat sessions and messages will be wiped from local encrypted storage, and all short-term conversation state will be cleared from Redis.
            </p>
          </div>
        </div>

        <div className="space-y-2 pt-1">
          <div className="flex items-center justify-between text-xs text-zinc-400">
            <span>To confirm, type the phrase below:</span>
            <button
              type="button"
              onClick={() => onConfirmTextChange(DELETE_ALL_CONFIRMATION_PHRASE)}
              className="font-mono font-bold text-xs text-rose-300 hover:text-rose-200 bg-rose-500/10 hover:bg-rose-500/20 px-2 py-0.5 rounded cursor-pointer transition-colors"
              title="Click to fill confirmation phrase"
            >
              {DELETE_ALL_CONFIRMATION_PHRASE}
            </button>
          </div>
          <input
            id="input-delete-all-confirm"
            type="text"
            autoFocus
            disabled={isDeletingAll}
            value={confirmText}
            onChange={(e) => onConfirmTextChange(e.target.value)}
            placeholder={DELETE_ALL_CONFIRMATION_PHRASE}
            className="w-full px-3 py-2 bg-zinc-950/80 border border-white/10 rounded-xl text-xs font-mono text-zinc-200 placeholder-zinc-600 focus:outline-none focus:border-rose-500 focus:ring-1 focus:ring-rose-500/40 transition-colors"
            onKeyDown={(e) => {
              if (e.key === "Enter" && isConfirmed && !isDeletingAll) {
                onConfirm();
              }
            }}
          />
        </div>

        <div className="flex items-center justify-end gap-3 pt-2">
          <button
            type="button"
            id="btn-cancel-delete-all"
            onClick={onClose}
            disabled={isDeletingAll}
            className="px-4 py-2 rounded-xl text-xs font-medium text-zinc-300 hover:text-white hover:bg-white/10 transition-colors disabled:opacity-50 cursor-pointer"
          >
            Cancel
          </button>
          <button
            type="button"
            id="btn-confirm-delete-all"
            onClick={onConfirm}
            disabled={!isConfirmed || isDeletingAll}
            className={cn(
              "px-4 py-2 rounded-xl text-xs font-medium transition-all shadow-md flex items-center gap-2 cursor-pointer",
              isConfirmed && !isDeletingAll
                ? "bg-rose-600 hover:bg-rose-500 active:scale-95 text-white shadow-rose-600/30"
                : "bg-zinc-800 text-zinc-500 opacity-60 cursor-not-allowed"
            )}
          >
            {isDeletingAll ? (
              <>
                <RefreshCw className="w-3.5 h-3.5 animate-spin" />
                <span>Deleting All Chats...</span>
              </>
            ) : (
              <>
                <Trash2 className="w-3.5 h-3.5" />
                <span>Delete All Chats</span>
              </>
            )}
          </button>
        </div>
      </div>
    </div>
  );
};
