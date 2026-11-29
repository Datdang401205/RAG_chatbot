import { translate, type Locale } from "@/lib/i18n";

export function KSelect({ value, onChange, locale }: { value: number; onChange: (value: number) => void; locale: Locale }) {
  return (
    <label className="flex items-center gap-2 text-xs text-slate-400">
      {translate(locale, "contexts")}
      <select
        value={value}
        onChange={(event) => onChange(Number(event.target.value))}
        className="rounded-lg border border-slate-800 bg-slate-900 px-2 py-1 text-xs text-slate-200 focus:border-cyan-500/50"
      >
        {Array.from({ length: 8 }, (_, index) => index + 1).map((count) => (
          <option key={count} value={count}>
            {count}
          </option>
        ))}
      </select>
    </label>
  );
}
