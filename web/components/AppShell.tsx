"use client";

import { useEffect, useState, type ReactNode } from "react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { Files, Languages, LogOut, MessageSquareText, UserRound } from "lucide-react";
import { ThemeToggle } from "@/components/ThemeToggle";
import { api } from "@/lib/api";
import { clearSession, getToken, getUserEmail, setUserEmail } from "@/lib/auth";
import { setLocale, translate, useLocale } from "@/lib/i18n";

export function AppShell({ children }: { children: ReactNode }) {
  const locale = useLocale();
  const pathname = usePathname();
  const router = useRouter();
  const [userEmail, setEmail] = useState(() => getUserEmail());

  useEffect(() => {
    if (userEmail || !getToken()) return;
    let cancelled = false;
    api
      .me()
      .then((user) => {
        if (cancelled) return;
        setUserEmail(user.email);
        setEmail(user.email);
      })
      .catch(() => {
        // Ignore non-401 errors; 401 is handled globally by api.ts
      });
    return () => {
      cancelled = true;
    };
  }, [userEmail]);

  const links = [
    { href: "/", label: translate(locale, "chat"), icon: MessageSquareText },
    { href: "/documents", label: translate(locale, "documents"), icon: Files },
  ];

  const toggleLocale = () => setLocale(locale === "vi" ? "en" : "vi");

  const signOut = () => {
    clearSession();
    router.replace("/login");
  };

  return (
    <div className="flex min-h-screen bg-slate-950 text-slate-100">
      <aside className="hidden w-60 shrink-0 flex-col border-r border-slate-800 bg-slate-900/60 p-4 md:flex">
        <div className="mb-8 flex items-center gap-3 px-2">
          <div className="grid h-9 w-9 place-items-center rounded-xl bg-cyan-500/15 text-cyan-300">
            <MessageSquareText size={18} />
          </div>
          <div>
            <p className="text-sm font-semibold tracking-tight">{translate(locale, "appName")}</p>
            <p className="text-xs text-slate-500">{translate(locale, "tagline")}</p>
          </div>
        </div>

        <nav className="flex flex-col gap-1">
          {links.map(({ href, label, icon: Icon }) => {
            const active = pathname === href;
            return (
              <Link
                key={href}
                href={href}
                aria-current={active ? "page" : undefined}
                className={`flex items-center gap-3 rounded-lg px-3 py-2 text-sm transition ${
                  active ? "bg-cyan-500/15 text-cyan-200" : "text-slate-400 hover:bg-slate-800/60 hover:text-slate-100"
                }`}
              >
                <Icon size={16} />
                {label}
              </Link>
            );
          })}
        </nav>

        <div className="mt-auto flex flex-col gap-1">
          {userEmail && (
            <div
              className="mb-1 flex items-center gap-2 rounded-lg border border-slate-800/80 bg-slate-950/50 px-3 py-2 text-xs text-slate-300"
              title={userEmail}
            >
              <UserRound size={14} className="shrink-0 text-slate-400" />
              <span className="truncate">{userEmail}</span>
            </div>
          )}
          <ThemeToggle />
          <button
            type="button"
            onClick={toggleLocale}
            className="flex items-center gap-3 rounded-lg px-3 py-2 text-sm text-slate-400 transition hover:bg-slate-800/60 hover:text-slate-100"
          >
            <Languages size={16} />
            {translate(locale, "language")}: {locale.toUpperCase()}
          </button>
          <button
            type="button"
            onClick={signOut}
            className="flex items-center gap-3 rounded-lg px-3 py-2 text-sm text-slate-400 transition hover:bg-rose-500/10 hover:text-rose-300"
          >
            <LogOut size={16} />
            {translate(locale, "signOut")}
          </button>
        </div>
      </aside>

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="flex h-14 items-center justify-between gap-2 border-b border-slate-800 px-4 md:hidden">
          <div className="flex min-w-0 items-center gap-2">
            <span className="shrink-0 text-sm font-semibold">{translate(locale, "appName")}</span>
            {userEmail && (
              <span className="truncate text-xs text-slate-400" title={userEmail}>
                · {userEmail}
              </span>
            )}
          </div>
          <div className="flex shrink-0 gap-2">
            <ThemeToggle compact />
            <button type="button" onClick={toggleLocale} className="rounded-lg border border-slate-700 px-2 py-1 text-xs" aria-label={locale.toUpperCase()}>
              {locale.toUpperCase()}
            </button>
            <button type="button" onClick={signOut} className="rounded-lg border border-slate-700 px-2 py-1 text-xs">
              {translate(locale, "signOut")}
            </button>
          </div>
        </header>
        <main className="min-h-0 flex-1 pb-16 md:pb-0">{children}</main>
        <nav
          aria-label={translate(locale, "appName")}
          className="fixed inset-x-0 bottom-0 z-40 flex border-t border-slate-800 bg-slate-900/95 pb-[env(safe-area-inset-bottom)] backdrop-blur md:hidden"
        >
          {links.map(({ href, label, icon: Icon }) => {
            const active = pathname === href;
            return (
              <Link
                key={href}
                href={href}
                aria-current={active ? "page" : undefined}
                className={`flex min-h-14 flex-1 flex-col items-center justify-center gap-1 text-xs transition ${
                  active ? "bg-cyan-500/10 text-cyan-300" : "text-slate-400 hover:bg-slate-800/60 hover:text-slate-200"
                }`}
              >
                <Icon size={18} />
                <span>{label}</span>
              </Link>
            );
          })}
        </nav>
      </div>
    </div>
  );
}
