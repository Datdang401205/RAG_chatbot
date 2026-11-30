import { useEffect, useState } from "react";
import { API_URL } from "@/lib/api-url";
import { translate, type Locale } from "@/lib/i18n";

export type Readiness = "waking" | "warming" | "ready";

export type Health = {
  ok: boolean;
  ready: boolean;
  profile: string | null;
  ephemeral: boolean;
  seed_docs: boolean;
  uploads_enabled: boolean;
};

export type HealthProfile = Health & {
  status: Readiness;
  isFree: boolean;
};

const initialHealth: Health = {
  ok: false,
  ready: false,
  profile: null,
  ephemeral: false,
  seed_docs: false,
  uploads_enabled: true,
};

export function parseHealth(body: unknown, responseOk: boolean): Health {
  const value = (body !== null && typeof body === "object" ? body : {}) as Record<string, unknown>;
  return {
    ok: responseOk && value.ok === true,
    ready: value.ready === true,
    profile: typeof value.profile === "string" && value.profile.length > 0 ? value.profile : null,
    ephemeral: value.ephemeral === true,
    seed_docs: value.seed_docs === true,
    uploads_enabled: typeof value.uploads_enabled === "boolean" ? value.uploads_enabled : true,
  };
}

export async function checkHealth(): Promise<Health> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 1500);
  try {
    const response = await fetch(`${API_URL}/health`, {
      signal: controller.signal,
      cache: "no-store",
    });
    return parseHealth(await response.json(), response.ok);
  } finally {
    clearTimeout(timer);
  }
}

export function isFreeProfile(health: Health): boolean {
  return health.profile === "free" || health.ephemeral;
}

export function readinessFromHealth(health: Health): Readiness {
  if (!health.ok) return "waking";
  return health.ready ? "ready" : "warming";
}

export function readinessMessage(status: Readiness, locale: Locale): string | null {
  if (status === "waking") return translate(locale, "waking");
  if (status === "warming") return translate(locale, "warming");
  return null;
}

export function useHealthProfile(): HealthProfile {
  const [health, setHealth] = useState<Health>(initialHealth);

  useEffect(() => {
    let active = true;
    let timer: ReturnType<typeof setTimeout> | undefined;

    const poll = async () => {
      let next = initialHealth;
      try {
        next = await checkHealth();
      } catch {
        next = initialHealth;
      }
      if (active) setHealth(next);
      if (active && !next.ready) timer = setTimeout(() => void poll(), 1500);
    };

    void poll();
    return () => {
      active = false;
      if (timer) clearTimeout(timer);
    };
  }, []);

  return {
    ...health,
    status: readinessFromHealth(health),
    isFree: isFreeProfile(health),
  };
}

export function useReadiness(): Readiness {
  return useHealthProfile().status;
}
