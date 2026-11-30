"use client";

import { Moon, Sun } from "lucide-react";
import { translate, useLocale } from "@/lib/i18n";
import { useTheme } from "@/lib/theme";

export function ThemeToggle({ compact = false }: { compact?: boolean }) {
  const { theme, toggle } = useTheme();
  const locale = useLocale();
  const Icon = theme === "dark" ? Sun : Moon;

  return (
    <button
      type="button"
      onClick={toggle}
      aria-label={translate(locale, "theme")}
      className={
        compact
          ? "rounded-lg border border-slate-700 p-1 text-slate-400 transition hover:bg-slate-800/60 hover:text-slate-100"
          : "flex items-center gap-3 rounded-lg px-3 py-2 text-sm text-slate-400 transition hover:bg-slate-800/60 hover:text-slate-100"
      }
    >
      <Icon size={16} />
      {!compact && translate(locale, "theme")}
    </button>
  );
}
