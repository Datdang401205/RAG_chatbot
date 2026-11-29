import { translate, type Locale, type TranslationKey } from "@/lib/i18n";

const tones: Record<string, string> = {
  uploaded: "bg-slate-500/15 text-slate-300",
  parsing: "bg-amber-500/15 text-amber-300",
  embedding: "bg-violet-500/15 text-violet-300",
  generating: "bg-cyan-500/15 text-cyan-300",
  ready: "bg-emerald-500/15 text-emerald-300",
  failed: "bg-rose-500/15 text-rose-300",
  deleted: "bg-slate-500/10 text-slate-500",
};

export function StatusBadge({ status, locale }: { status: string; locale: Locale }) {
  const known = new Set(["uploaded", "parsing", "embedding", "generating", "ready", "failed", "deleted"]);
  const text = known.has(status) ? translate(locale, `status_${status}` as TranslationKey) : status;

  return (
    <span className={`rounded-full px-2 py-0.5 text-xs font-medium ${tones[status] ?? tones.uploaded}`}>
      {text}
    </span>
  );
}
