"use client";

import { useEffect, useState } from "react";
import { Download, X } from "lucide-react";
import { api } from "@/lib/api";
import { translate, useLocale, type Locale } from "@/lib/i18n";
import { Dialog } from "@/components/Dialog";
import { Markdown } from "@/components/Markdown";
import type { DocumentOut, MarkdownOut } from "@/lib/types";

function parserLabel(locale: Locale, parser: string | null | undefined): string {
  if (parser === "markitdown") return translate(locale, "parserMarkitdown");
  if (parser === "llamaparse") return translate(locale, "parserLlamaparse");
  if (parser === "local") return translate(locale, "parserLocal");
  return parser ?? "-";
}

export function MarkdownDrawer({
  doc,
  onClose,
}: {
  doc: DocumentOut | null;
  onClose: () => void;
}) {
  const locale = useLocale();
  const [data, setData] = useState<MarkdownOut | null>(null);
  const [raw, setRaw] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!doc) return;
    let active = true;
    api
      .markdown(doc.id)
      .then((result) => {
        if (active) setData(result);
      })
      .catch((caught: unknown) => {
        if (active) setError(caught instanceof Error ? caught.message : translate(locale, "markdownLoadFailed"));
      });
    return () => {
      active = false;
    };
  }, [doc, locale]);

  if (!doc) return null;

  const parser = data?.parser ?? doc.parser;
  const note = data?.parser_note ?? doc.parser_note;

  return (
    <Dialog
      open
      onClose={onClose}
      label={`${translate(locale, "markdown")} · ${doc.filename}`}
      className="absolute right-0 top-0 flex h-full w-full max-w-2xl flex-col border-l border-slate-800 bg-slate-900 shadow-2xl"
    >
      <div className="flex items-start justify-between gap-3 border-b border-slate-800 px-5 py-4">
        <div>
          <p className="text-xs text-cyan-300">{translate(locale, "markdown")}</p>
          <p className="mt-1 text-sm font-medium text-slate-200">{doc.filename}</p>
          <div className="mt-2 flex flex-wrap gap-2">
            <span className="rounded-full bg-cyan-500/10 px-2 py-1 text-xs text-cyan-300">
              {parserLabel(locale, parser)}
            </span>
            {note && (
              <span className="rounded-full bg-amber-500/10 px-2 py-1 text-xs text-amber-300">
                {translate(locale, "fallbackNote")}: {note}
              </span>
            )}
          </div>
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

      <div className="flex flex-wrap items-center gap-2 border-b border-slate-800 px-5 py-3">
        <button
          type="button"
          onClick={() => setRaw(false)}
          className={`rounded-lg px-3 py-1.5 text-xs ${raw ? "text-slate-400 hover:bg-slate-800" : "bg-cyan-500 text-[var(--accent-fg)]"}`}
        >
          {translate(locale, "markdownRendered")}
        </button>
        <button
          type="button"
          onClick={() => setRaw(true)}
          className={`rounded-lg px-3 py-1.5 text-xs ${raw ? "bg-cyan-500 text-[var(--accent-fg)]" : "text-slate-400 hover:bg-slate-800"}`}
        >
          {translate(locale, "markdownRaw")}
        </button>
        <button
          type="button"
          onClick={() =>
            void api.downloadMarkdown(doc.id, `${doc.filename}.md`).catch((caught: unknown) =>
              setError(caught instanceof Error ? caught.message : translate(locale, "markdownLoadFailed")),
            )
          }
          className="ml-auto inline-flex items-center gap-1 rounded-lg border border-slate-700 px-3 py-1.5 text-xs text-slate-300 hover:bg-slate-800"
        >
          <Download size={14} />
          {translate(locale, "downloadMd")}
        </button>
      </div>

      {data?.truncated && (
        <p className="border-b border-slate-800 px-5 py-2 text-xs text-amber-300">
          {translate(locale, "markdownTruncated")}
        </p>
      )}
      {error && <p className="border-b border-slate-800 px-5 py-2 text-xs text-rose-300">{error}</p>}

      <div className="flex-1 overflow-auto px-5 py-4 text-sm leading-relaxed">
        {!data && !error && <p className="text-slate-500">{translate(locale, "markdownMissing")}</p>}
        {data && raw && (
          <pre className="whitespace-pre-wrap break-words font-mono text-xs text-slate-300">
            {data.text}
          </pre>
        )}
        {data && !raw && (
          <div className="text-slate-300">
            <Markdown content={data.text} />
          </div>
        )}
      </div>
    </Dialog>
  );
}
