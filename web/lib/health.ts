import { useEffect, useRef, useState } from "react";
import { API_URL } from "@/lib/api-url";
import { translate, type Locale } from "@/lib/i18n";

export type Readiness = "waking" | "warming" | "ready";

export async function checkHealth(): Promise<{ ok: boolean; ready: boolean }> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 1500);
  try {
    const response = await fetch(`${API_URL}/health`, {
      signal: controller.signal,
      cache: "no-store",
    });
    const body = (await response.json()) as { ok?: boolean; ready?: boolean };
    return { ok: response.ok && body.ok === true, ready: body.ready === true };
  } finally {
    clearTimeout(timer);
  }
}

export function readinessMessage(status: Readiness, locale: Locale): string | null {
  if (status === "waking") return translate(locale, "waking");
  if (status === "warming") return translate(locale, "warming");
  return null;
}

export function useReadiness(): Readiness {
  const [status, setStatus] = useState<Readiness>("waking");
  const statusRef = useRef<Readiness>("waking");

  useEffect(() => {
    let active = true;
    let timer: ReturnType<typeof setTimeout> | undefined;

    const update = (next: Readiness) => {
      statusRef.current = next;
      if (active) setStatus(next);
    };

    const poll = async () => {
      try {
        const health = await checkHealth();
        if (!health.ok) update("waking");
        else update(health.ready ? "ready" : "warming");
      } catch {
        update("waking");
      }
      if (active && statusRef.current !== "ready") timer = setTimeout(() => void poll(), 1500);
    };

    void poll();
    return () => {
      active = false;
      if (timer) clearTimeout(timer);
    };
  }, []);

  return status;
}
