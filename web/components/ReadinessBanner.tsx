"use client";

import { Info, LoaderCircle } from "lucide-react";
import { readinessMessage, useHealthProfile } from "@/lib/health";
import { translate, useLocale } from "@/lib/i18n";

export function ReadinessBanner() {
  const { status, isFree } = useHealthProfile();
  const locale = useLocale();
  const message = readinessMessage(status, locale);
  if (!message) return null;

  const showFreeNotice = isFree && status !== "ready";

  return (
    <div
      role="status"
      aria-live="polite"
      className="sticky top-0 z-50 mx-auto flex w-fit max-w-[92vw] flex-col items-center gap-1 rounded-b-xl border border-slate-800 border-t-0 bg-slate-900 px-4 py-2 text-xs text-slate-200 shadow-lg"
    >
      <span className="flex items-center gap-2">
        <LoaderCircle size={14} className="animate-spin text-cyan-300 motion-reduce:animate-none" />
        {message}
      </span>
      {showFreeNotice && (
        <span className="flex items-center gap-1.5 text-amber-300">
          <Info size={13} className="shrink-0" />
          {translate(locale, "freeStartupNotice")}
        </span>
      )}
    </div>
  );
}
