import { translate, type Locale } from "@/lib/i18n";

const prompts: Record<Locale, string[]> = {
  vi: [
    "Tóm tắt các điểm chính của báo cáo thường niên.",
    "Doanh thu tăng bao nhiêu? Trích dẫn nguồn.",
    "Có những rủi ro nào được nêu trong tài liệu?",
  ],
  en: [
    "Summarize the key points of the annual report.",
    "How much did revenue grow? Cite sources.",
    "What risks are mentioned in the document?",
  ],
};

export function PromptSuggestions({ locale, onPick }: { locale: Locale; onPick: (prompt: string) => void }) {
  return (
    <div className="flex flex-wrap items-center gap-2">
      <span className="text-[11px] uppercase tracking-wide text-slate-500">{translate(locale, "askAgain")}</span>
      {prompts[locale].map((prompt) => (
        <button
          key={prompt}
          type="button"
          onClick={() => onPick(prompt)}
          className="rounded-full border border-slate-800 bg-slate-900/60 px-3 py-1 text-xs text-slate-400 transition hover:border-cyan-500/40 hover:text-cyan-200"
        >
          {prompt}
        </button>
      ))}
    </div>
  );
}
