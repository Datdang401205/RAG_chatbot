"use client";

import { X } from "lucide-react";
import { Dialog } from "@/components/Dialog";
import { translate, useLocale } from "@/lib/i18n";
import type { Source } from "@/lib/sse";

export function SourceDrawer({ source, onClose }: { source: Source | null; onClose: () => void }) {
  const locale = useLocale();

  if (!source) return null;

  return (
    <Dialog
      open
      onClose={onClose}
      label={`${translate(locale, "sources")} ${source.n} · ${source.source}`}
      className="absolute right-0 top-0 flex h-full w-full max-w-md flex-col border-l border-slate-800 bg-slate-900 shadow-2xl"
    >
      <div className="flex items-center justify-between border-b border-slate-800 px-5 py-4">
        <div>
          <p className="text-xs text-cyan-300">[{source.n}] {translate(locale, "sources")}</p>
          <p className="mt-1 text-sm font-medium text-slate-200">{source.source}</p>
        </div>
        <button
          type="button"
          onClick={onClose}
          aria-label={translate(locale, "close")}
          className="rounded-lg p-2 text-slate-400 hover:bg-slate-800 hover:text-slate-100"
        >
          <X size={18} />
        </button>
      </div>
      <div className="flex gap-4 border-b border-slate-800 px-5 py-3 text-xs text-slate-400">
        <span>{translate(locale, "page")}: {source.page ?? "-"}</span>
        <span>{translate(locale, "score")}: {source.score.toFixed(2)}</span>
      </div>
      <div className="flex-1 overflow-auto px-5 py-4 text-sm leading-relaxed whitespace-pre-wrap text-slate-300">
        {source.text}
      </div>
    </Dialog>
  );
}
