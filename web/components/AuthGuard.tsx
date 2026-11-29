"use client";

import { useEffect, useState, type ReactNode } from "react";
import { useRouter } from "next/navigation";
import { getToken, setToken } from "@/lib/auth";
import { translate, useLocale } from "@/lib/i18n";

export function AuthGuard({ children }: { children: ReactNode }) {
  const router = useRouter();
  const locale = useLocale();
  const [ready, setReady] = useState(false);

  useEffect(() => {
    const mockBuild =
      process.env.NEXT_PUBLIC_MOCK_AUTH === "1" &&
      Boolean(process.env.NEXT_PUBLIC_API_URL?.includes("127.0.0.1"));
    if (mockBuild) setToken("lighthouse");

    const check = () => {
      if (mockBuild || getToken()) setReady(true);
      else router.replace("/login");
    };
    check();
    window.addEventListener("auth:unauthorized", check);
    return () => window.removeEventListener("auth:unauthorized", check);
  }, [router]);

  if (!ready) {
    return (
      <div className="grid min-h-screen place-items-center bg-slate-950 text-slate-400">
        {translate(locale, "signingIn")}
      </div>
    );
  }

  return children;
}
