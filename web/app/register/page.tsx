"use client";

import { useState, type FormEvent } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { Eye, EyeOff, MessageSquareText } from "lucide-react";
import { api, ApiError } from "@/lib/api";
import { setToken, setUserEmail } from "@/lib/auth";
import { setLocale, translate, translateAuthError, useLocale } from "@/lib/i18n";
import { ErrorToast } from "@/components/ErrorToast";
import { ThemeToggle } from "@/components/ThemeToggle";

export default function RegisterPage() {
  const router = useRouter();
  const locale = useLocale();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [inviteCode, setInviteCode] = useState("");
  const [visible, setVisible] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const canSubmit = Boolean(email.trim() && password && confirmPassword && inviteCode.trim()) && !busy;

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    const trimmedEmail = email.trim();
    const trimmedInvite = inviteCode.trim();
    if (!trimmedEmail || !password || !confirmPassword || !trimmedInvite || busy) return;

    if (password.length < 8) {
      setError(translate(locale, "passwordTooShort"));
      return;
    }
    if (password.length > 128) {
      setError(translate(locale, "passwordTooLong"));
      return;
    }
    if (password !== confirmPassword) {
      setError(translate(locale, "passwordMismatch"));
      return;
    }

    setBusy(true);
    setError(null);
    try {
      const result = await api.register(trimmedEmail, password, trimmedInvite);
      setToken(result.token);
      setUserEmail(result.user.email);
      router.replace("/");
    } catch (caught) {
      setError(
        caught instanceof ApiError
          ? translateAuthError(locale, caught.code)
          : translate(locale, "requestFailed"),
      );
    } finally {
      setBusy(false);
    }
  };

  return (
    <main className="grid min-h-screen place-items-center bg-slate-950 px-4 py-8">
      <div className="relative w-full max-w-sm rounded-2xl border border-slate-800 bg-slate-900/60 p-7 shadow-2xl">
        <div className="absolute right-4 top-4">
          <ThemeToggle compact />
        </div>
        <div className="mb-7 flex items-center gap-3">
          <div className="grid h-10 w-10 place-items-center rounded-xl bg-cyan-500/15 text-cyan-300">
            <MessageSquareText size={20} />
          </div>
          <div>
            <h1 className="text-lg font-semibold">{translate(locale, "registerTitle")}</h1>
            <p className="text-xs text-slate-500">{translate(locale, "appName")}</p>
          </div>
        </div>

        <p className="mb-5 rounded-xl border border-amber-500/30 bg-amber-500/10 p-3 text-xs leading-relaxed text-amber-300">
          {translate(locale, "dataProcessingNotice")}
        </p>

        <form onSubmit={(event) => void submit(event)} className="space-y-4">
          <label className="block">
            <span className="mb-2 block text-xs text-slate-400">{translate(locale, "email")}</span>
            <input
              type="email"
              value={email}
              onChange={(event) => setEmail(event.target.value)}
              autoComplete="email"
              placeholder={translate(locale, "emailPlaceholder")}
              required
              className="w-full rounded-xl border border-slate-800 bg-slate-950 px-3 py-3 text-sm placeholder:text-slate-600"
            />
          </label>

          <label className="block">
            <span className="mb-2 block text-xs text-slate-400">{translate(locale, "password")}</span>
            <span className="flex items-center rounded-xl border border-slate-800 bg-slate-950 px-3">
              <input
                type={visible ? "text" : "password"}
                value={password}
                onChange={(event) => setPassword(event.target.value)}
                autoComplete="new-password"
                minLength={8}
                maxLength={128}
                required
                className="flex-1 bg-transparent py-3 text-sm"
              />
              <button
                type="button"
                onClick={() => setVisible(!visible)}
                className="p-1 text-slate-500 hover:text-slate-200"
                aria-label={visible ? translate(locale, "hidePassword") : translate(locale, "showPassword")}
              >
                {visible ? <EyeOff size={16} /> : <Eye size={16} />}
              </button>
            </span>
          </label>

          <label className="block">
            <span className="mb-2 block text-xs text-slate-400">{translate(locale, "confirmPassword")}</span>
            <input
              type={visible ? "text" : "password"}
              value={confirmPassword}
              onChange={(event) => setConfirmPassword(event.target.value)}
              autoComplete="new-password"
              minLength={8}
              maxLength={128}
              required
              className="w-full rounded-xl border border-slate-800 bg-slate-950 px-3 py-3 text-sm"
            />
          </label>

          <label className="block">
            <span className="mb-2 block text-xs text-slate-400">{translate(locale, "inviteCode")}</span>
            <input
              type="text"
              value={inviteCode}
              onChange={(event) => setInviteCode(event.target.value)}
              autoComplete="off"
              required
              className="w-full rounded-xl border border-slate-800 bg-slate-950 px-3 py-3 text-sm"
            />
          </label>

          <button
            type="submit"
            disabled={!canSubmit}
            className="w-full rounded-xl bg-cyan-500 py-3 text-sm font-semibold text-[var(--accent-fg)] transition hover:bg-cyan-400 disabled:opacity-40"
          >
            {busy ? translate(locale, "registering") : translate(locale, "register")}
          </button>
        </form>

        <p className="mt-5 text-center text-xs text-slate-400">
          {translate(locale, "haveAccount")}{" "}
          <Link
            href="/login"
            className="font-medium text-cyan-400 underline-offset-2 hover:text-cyan-300 hover:underline"
          >
            {translate(locale, "signIn")}
          </Link>
        </p>

        <button
          type="button"
          onClick={() => setLocale(locale === "vi" ? "en" : "vi")}
          className="mt-3 flex min-h-11 w-full items-center justify-center rounded-lg px-3 py-2 text-center text-xs text-slate-500 transition hover:bg-slate-800/60 hover:text-slate-300"
        >
          {translate(locale, "language")}: {locale.toUpperCase()}
        </button>

        {error && <ErrorToast message={error} onClose={() => setError(null)} />}
      </div>
    </main>
  );
}
