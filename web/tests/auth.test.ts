import { afterEach, describe, expect, it, vi } from "vitest";

function createMemoryStorage(): Storage {
  const store = new Map<string, string>();
  return {
    get length() {
      return store.size;
    },
    clear() {
      store.clear();
    },
    getItem(key: string) {
      return store.get(key) ?? null;
    },
    key(index: number) {
      return Array.from(store.keys())[index] ?? null;
    },
    removeItem(key: string) {
      store.delete(key);
    },
    setItem(key: string, value: string) {
      store.set(key, value);
    },
  };
}

async function loadAuth() {
  vi.resetModules();
  return import("../lib/auth");
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("auth storage", () => {
  it("stores and clears token and user email in sessionStorage", async () => {
    const sessionStorage = createMemoryStorage();
    vi.stubGlobal("window", { sessionStorage });

    const auth = await loadAuth();
    expect(auth.getToken()).toBe("");
    expect(auth.getUserEmail()).toBe("");

    auth.setToken("tok-123");
    auth.setUserEmail("alice@example.com");

    expect(sessionStorage.getItem("rag_token")).toBe("tok-123");
    expect(sessionStorage.getItem("rag_user")).toBe("alice@example.com");
    expect(auth.getToken()).toBe("tok-123");
    expect(auth.getUserEmail()).toBe("alice@example.com");

    // Verify cold module reload hydrates from sessionStorage
    const reloaded = await loadAuth();
    expect(reloaded.getToken()).toBe("tok-123");
    expect(reloaded.getUserEmail()).toBe("alice@example.com");

    reloaded.clearUserEmail();
    expect(reloaded.getUserEmail()).toBe("");
    expect(sessionStorage.getItem("rag_user")).toBeNull();
    expect(reloaded.getToken()).toBe("tok-123");

    reloaded.setUserEmail("alice@example.com");
    reloaded.clearToken();
    expect(reloaded.getToken()).toBe("");
    expect(reloaded.getUserEmail()).toBe("");
    expect(sessionStorage.getItem("rag_token")).toBeNull();
    expect(sessionStorage.getItem("rag_user")).toBeNull();
  });

  it("clearSession removes both token and rag_user", async () => {
    const sessionStorage = createMemoryStorage();
    vi.stubGlobal("window", { sessionStorage });

    const auth = await loadAuth();
    auth.setToken("tok-456");
    auth.setUserEmail("bob@example.com");
    auth.clearSession();

    expect(auth.getToken()).toBe("");
    expect(auth.getUserEmail()).toBe("");
    expect(sessionStorage.getItem("rag_token")).toBeNull();
    expect(sessionStorage.getItem("rag_user")).toBeNull();
  });

  it("handles SSR safely when window is undefined", async () => {
    vi.stubGlobal("window", undefined);

    const auth = await loadAuth();
    expect(auth.getToken()).toBe("");
    expect(auth.getUserEmail()).toBe("");

    auth.setToken("ssr-token");
    auth.setUserEmail("ssr@example.com");
    expect(auth.getToken()).toBe("ssr-token");
    expect(auth.getUserEmail()).toBe("ssr@example.com");

    auth.clearSession();
    expect(auth.getToken()).toBe("");
    expect(auth.getUserEmail()).toBe("");
  });
});
