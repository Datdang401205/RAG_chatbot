"use client";

import { CircleAlert, CircleCheck, X } from "lucide-react";
import { translate, useLocale } from "@/lib/i18n";

export function ErrorToast({
  message,
  onClose,
  tone = "error",
}: {
  message: string;
  onClose: () => void;
  tone?: "error" | "success";
}) {
  const locale = useLocale();
  const success = tone === "success";

  return (
    <div
      role={success ? "status" : "alert"}
      className={`fixed bottom-20 left-1/2 z-[60] flex max-w-[92vw] -translate-x-1/2 items-center gap-3 rounded-xl border px-4 py-3 text-sm shadow-2xl backdrop-blur md:bottom-5 ${
        success
          ? "border-emerald-500/30 bg-emerald-950/90 text-emerald-100"
          : "border-rose-500/30 bg-rose-950/90 text-rose-100"
      }`}
    >
      {success ? (
        <CircleCheck size={16} className="shrink-0 text-emerald-100" />
      ) : (
        <CircleAlert size={16} className="shrink-0 text-rose-300" />
      )}
      <span>{message}</span>
      <button
        type="button"
        onClick={onClose}
        aria-label={translate(locale, "close")}
        className={`ml-2 rounded p-1 ${success ? "hover:bg-emerald-500/20" : "hover:bg-rose-500/20"}`}
      >
        <X size={14} />
      </button>
    </div>
  );
}
