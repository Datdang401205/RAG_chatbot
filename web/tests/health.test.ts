import { describe, expect, it } from "vitest";
import {
  checkHealth,
  isFreeProfile,
  parseHealth,
  readinessFromHealth,
} from "../lib/health";

describe("health", () => {
  it("parses free profile fields from a health response", () => {
    const health = parseHealth(
      {
        ok: true,
        ready: false,
        profile: "free",
        ephemeral: true,
        seed_docs: true,
        uploads_enabled: true,
      },
      true,
    );

    expect(health).toEqual({
      ok: true,
      ready: false,
      profile: "free",
      ephemeral: true,
      seed_docs: true,
      uploads_enabled: true,
    });
    expect(isFreeProfile(health)).toBe(true);
    expect(readinessFromHealth(health)).toBe("warming");
  });

  it("treats a plain profile as non-free and ignores malformed fields", () => {
    const health = parseHealth({ ok: true, ready: true, profile: 42, ephemeral: "yes" }, true);

    expect(health.profile).toBeNull();
    expect(health.ephemeral).toBe(false);
    expect(health.seed_docs).toBe(false);
    expect(health.uploads_enabled).toBe(true);
    expect(isFreeProfile(health)).toBe(false);
    expect(readinessFromHealth(health)).toBe("ready");
  });

  it("marks failed responses as waking", () => {
    expect(readinessFromHealth(parseHealth({ ready: true }, false))).toBe("waking");
  });

  it("checkHealth returns parsed fields", async () => {
    const originalFetch = globalThis.fetch;
    globalThis.fetch = async () =>
      new Response(
        JSON.stringify({
          ok: true,
          ready: true,
          profile: "free",
          ephemeral: true,
          seed_docs: true,
          uploads_enabled: false,
        }),
        { status: 200, headers: { "Content-Type": "application/json" } },
      );

    try {
      const health = await checkHealth();
      expect(health.ready).toBe(true);
      expect(health.profile).toBe("free");
      expect(health.seed_docs).toBe(true);
      expect(health.uploads_enabled).toBe(false);
      expect(isFreeProfile(health)).toBe(true);
    } finally {
      globalThis.fetch = originalFetch;
    }
  });
});
