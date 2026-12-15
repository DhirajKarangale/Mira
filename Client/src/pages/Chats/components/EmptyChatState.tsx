import type { FC } from "react";
import { Bot, ShieldCheck, Sparkles } from "lucide-react";
import { QUICK_PROMPTS } from "../constants";

interface EmptyChatStateProps {
  onSelectPrompt: (prompt: string) => void;
}

export const EmptyChatState: FC<EmptyChatStateProps> = ({ onSelectPrompt }) => (
  <div className="flex flex-col items-center justify-center h-full text-center max-w-md mx-auto space-y-6 py-12">
    <div className="relative">
      <div className="flex items-center justify-center w-16 h-16 rounded-2xl bg-gradient-to-tr from-blue-600/20 to-cyan-500/20 border border-cyan-500/30 text-cyan-400 shadow-[0_0_35px_rgba(6,182,212,0.2)]">
        <Bot className="w-8 h-8" />
      </div>
      <div className="absolute -bottom-1 -right-1 flex items-center justify-center w-6 h-6 rounded-lg bg-cyan-500 text-zinc-950 shadow-md">
        <Sparkles className="w-3.5 h-3.5" />
      </div>
    </div>

    <div className="space-y-2">
      <h2 className="text-2xl font-bold tracking-tight bg-gradient-to-r from-zinc-100 via-zinc-200 to-zinc-400 bg-clip-text text-transparent">
        MIRA Chat Assistant
      </h2>
      <p className="text-xs text-zinc-400 leading-relaxed">
        Select a previous session from the sidebar to review dialogue history, or start a new conversation below.
      </p>
    </div>

    <div className="flex items-start gap-3 p-3.5 rounded-xl bg-cyan-950/25 border border-cyan-500/25 text-left w-full shadow-[0_0_20px_rgba(6,182,212,0.06)] select-none">
      <ShieldCheck className="w-5 h-5 text-cyan-400 shrink-0 mt-0.5" />
      <p className="text-xs text-zinc-300 leading-relaxed font-sans">
        All chats are stored locally in secure, encrypted storage. Nobody else can read or alter them. Chats are not stored in the cloud or used for any other purposes.
      </p>
    </div>

    <div className="grid grid-cols-1 sm:grid-cols-2 gap-2 w-full text-left pt-1">
      {QUICK_PROMPTS.map((prompt, idx) => (
        <button
          key={idx}
          type="button"
          onClick={() => onSelectPrompt(prompt)}
          className="p-3 rounded-xl bg-zinc-900/60 hover:bg-zinc-800/80 border border-white/[0.06] hover:border-cyan-500/30 text-xs text-zinc-300 hover:text-white transition-all text-left space-y-1 group cursor-pointer"
        >
          <p className="font-medium group-hover:text-cyan-300 transition-colors">{prompt}</p>
          <span className="text-[10px] text-zinc-500">Click to fill prompt →</span>
        </button>
      ))}
    </div>
  </div>
);
