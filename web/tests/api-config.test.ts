import { afterEach, describe, expect, it, vi } from "vitest";

async function loadApiUrl() {
  vi.resetModules();
  return (await import("../lib/api-url")).API_URL;
}

async function loadRewrites() {
  vi.resetModules();
  const config = (await import("../next.config")).default;
  return config.rewrites!();
}

afterEach(() => {
  vi.unstubAllEnvs();
});

describe("API_URL", () => {
  it.each([
    ["unset", undefined, "/api/backend"],
    ["empty", "", "/api/backend"],
    ["whitespace", "   ", "/api/backend"],
    ["trailing slash", "https://x.onrender.com//", "https://x.onrender.com"],
  ])("handles %s NEXT_PUBLIC_API_URL", async (_label, value, expected) => {
    vi.stubEnv("NEXT_PUBLIC_API_URL", value);
    expect(await loadApiUrl()).toBe(expected);
  });
});

describe("next.config rewrites", () => {
  it("returns no rewrites when API_PROXY_TARGET is unset", async () => {
    vi.stubEnv("API_PROXY_TARGET", undefined);
    expect(await loadRewrites()).toEqual([]);
  });

  it("proxies to a valid target and strips trailing slashes", async () => {
    vi.stubEnv("API_PROXY_TARGET", " https://x.onrender.com/ ");
    expect(await loadRewrites()).toEqual([
      { source: "/api/backend/:path*", destination: "https://x.onrender.com/:path*" },
    ]);
  });

  it("throws on a non-http target", async () => {
    vi.stubEnv("API_PROXY_TARGET", "/api/backend");
    await expect(loadRewrites()).rejects.toThrow(
      "API_PROXY_TARGET must start with http:// or https://",
    );
  });

  it("does not create a rewrite from NEXT_PUBLIC_API_URL alone", async () => {
    vi.stubEnv("API_PROXY_TARGET", undefined);
    vi.stubEnv("NEXT_PUBLIC_API_URL", "/api/backend");
    expect(await loadRewrites()).toEqual([]);
  });
});
