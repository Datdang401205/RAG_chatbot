"use client";

import type { ReactNode } from "react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { Files, Languages, LogOut, MessageSquareText } from "lucide-react";
import { ThemeToggle } from "@/components/ThemeToggle";
import { clearToken } from "@/lib/auth";
import { setLocale, translate, useLocale } from "@/lib/i18n";

export function AppShell({ children }: { children: ReactNode }) {
  const locale = useLocale();
  const pathname = usePathname();
  const router = useRouter();

  const links = [
    { href: "/", label: translate(locale, "chat"), icon: MessageSquareText },
    { href: "/documents", label: translate(locale, "documents"), icon: Files },
  ];

  const toggleLocale = () => setLocale(locale === "vi" ? "en" : "vi");

  const signOut = () => {
    clearToken();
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
        <header className="flex h-14 items-center justify-between border-b border-slate-800 px-4 md:hidden">
          <span className="text-sm font-semibold">{translate(locale, "appName")}</span>
          <div className="flex gap-2">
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
