"use client";

import { useEffect, useState, type ReactNode } from "react";
import { usePathname, useRouter } from "next/navigation";
import { getToken, getUserEmail, setToken, setUserEmail } from "@/lib/auth";
import { translate, useLocale } from "@/lib/i18n";

const PUBLIC_ROUTES = new Set(["/login", "/register"]);

export function AuthGuard({ children }: { children: ReactNode }) {
  const router = useRouter();
  const pathname = usePathname();
  const locale = useLocale();
  const [ready, setReady] = useState(false);

  useEffect(() => {
    const isPublic = PUBLIC_ROUTES.has(pathname);
    const mockBuild =
      process.env.NEXT_PUBLIC_MOCK_AUTH === "1" &&
      Boolean(process.env.NEXT_PUBLIC_API_URL?.includes("127.0.0.1"));
    if (mockBuild) {
      setToken("lighthouse");
      if (!getUserEmail()) setUserEmail("demo@example.com");
    }

    const check = () => {
      if (isPublic || mockBuild || getToken()) setReady(true);
      else router.replace("/login");
    };
    check();
    window.addEventListener("auth:unauthorized", check);
    return () => window.removeEventListener("auth:unauthorized", check);
  }, [pathname, router]);

  if (!ready) {
    return (
      <div className="grid min-h-screen place-items-center bg-slate-950 text-slate-400">
        {translate(locale, "signingIn")}
      </div>
    );
  }

  return children;
}
