import type { FC } from "react";
import { RefreshCw, Trash2 } from "lucide-react";

interface DeleteSessionModalProps {
  session: { id: string; name: string } | null;
  isDeleting: boolean;
  onCancel: () => void;
  onConfirm: () => void;
}

export const DeleteSessionModal: FC<DeleteSessionModalProps> = ({
  session,
  isDeleting,
  onCancel,
  onConfirm,
}) => {
  if (!session) return null;
  return (
    <div
      id="modal-delete-session-confirmation"
      className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-black/75 backdrop-blur-sm animate-in fade-in duration-150"
      onClick={onCancel}
    >
      <div
        className="w-full max-w-md rounded-2xl bg-zinc-900 border border-white/10 shadow-2xl p-6 space-y-5 animate-in zoom-in-95 duration-150 select-none"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-start gap-4">
          <div className="w-10 h-10 rounded-xl bg-rose-500/10 border border-rose-500/20 text-rose-400 flex items-center justify-center shrink-0">
            <Trash2 className="w-5 h-5" />
          </div>
          <div className="space-y-1 min-w-0 flex-1">
            <h3 className="text-base font-semibold text-zinc-100">Delete Chat Session?</h3>
            <p className="text-xs text-zinc-400 leading-relaxed">
              Are you sure you want to delete this chat session? All messages will be permanently removed from local encrypted storage and Redis memory.
            </p>
            <div className="mt-2 p-2 rounded-lg bg-zinc-950/60 border border-white/5 font-mono text-xs text-zinc-300 truncate">
              {session.name || session.id}
            </div>
          </div>
        </div>

        <div className="flex items-center justify-end gap-3 pt-2">
          <button
            type="button"
            id="btn-cancel-delete-session"
            onClick={onCancel}
            disabled={isDeleting}
            className="px-4 py-2 rounded-xl text-xs font-medium text-zinc-300 hover:text-white hover:bg-white/10 transition-colors disabled:opacity-50 cursor-pointer"
          >
            No
          </button>
          <button
            type="button"
            id="btn-confirm-delete-session"
            onClick={onConfirm}
            disabled={isDeleting}
            className="px-4 py-2 rounded-xl text-xs font-medium bg-rose-600 hover:bg-rose-500 active:scale-95 text-white transition-all shadow-md shadow-rose-600/20 disabled:opacity-50 flex items-center gap-2 cursor-pointer"
          >
            {isDeleting ? (
              <>
                <RefreshCw className="w-3.5 h-3.5 animate-spin" />
                <span>Deleting...</span>
              </>
            ) : (
              <span>Yes, Delete</span>
            )}
          </button>
        </div>
      </div>
    </div>
  );
};
