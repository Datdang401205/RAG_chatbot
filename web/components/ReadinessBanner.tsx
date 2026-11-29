"use client";

import { LoaderCircle } from "lucide-react";
import { readinessMessage, useReadiness } from "@/lib/health";
import { useLocale } from "@/lib/i18n";

export function ReadinessBanner() {
  const status = useReadiness();
  const locale = useLocale();
  const message = readinessMessage(status, locale);
  if (!message) return null;

  return (
    <div
      role="status"
      aria-live="polite"
      className="sticky top-0 z-50 mx-auto flex w-fit max-w-[92vw] items-center gap-2 rounded-b-xl border border-slate-800 border-t-0 bg-slate-900 px-4 py-2 text-xs text-slate-200 shadow-lg"
    >
      <LoaderCircle size={14} className="animate-spin text-cyan-300" />
      {message}
    </div>
  );
}
