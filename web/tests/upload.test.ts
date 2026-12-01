import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError, api } from "../lib/api";

let reply = { status: 200, statusText: "OK", responseText: "" };

class FakeXhr {
  status = 0;
  statusText = "";
  responseText = "";
  upload: { onprogress: ((event: ProgressEvent) => void) | null } = { onprogress: null };
  onload: (() => void) | null = null;
  onerror: (() => void) | null = null;
  open() {}
  setRequestHeader() {}
  send() {
    Object.assign(this, reply);
    queueMicrotask(() => this.onload?.());
  }
}

beforeEach(() => {
  vi.stubGlobal("XMLHttpRequest", FakeXhr);
  vi.stubGlobal("sessionStorage", { getItem: () => null, setItem() {}, removeItem() {} });
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("uploadFiles", () => {
  it("rejects with ApiError on a non-JSON 502", async () => {
    reply = { status: 502, statusText: "Bad Gateway", responseText: "<html>Bad Gateway</html>" };
    const error = await api.uploadFiles([]).catch((e) => e);
    expect(error).toBeInstanceOf(ApiError);
    expect(error.status).toBe(502);
    expect(error.code).toBe("upload_failed");
    expect(error.message).toBe("Bad Gateway");
  });

  it("rejects with the server code and message on a JSON 400", async () => {
    reply = {
      status: 400,
      statusText: "Bad Request",
      responseText: JSON.stringify({ code: "too_large", message: "File too large" }),
    };
    const error = await api.uploadFiles([]).catch((e) => e);
    expect(error).toBeInstanceOf(ApiError);
    expect(error.status).toBe(400);
    expect(error.code).toBe("too_large");
    expect(error.message).toBe("File too large");
  });

  it("resolves with parsed documents on 200", async () => {
    reply = { status: 200, statusText: "OK", responseText: JSON.stringify([{ id: "a" }]) };
    await expect(api.uploadFiles([])).resolves.toEqual([{ id: "a" }]);
  });

  it("rejects when a 200 body is not JSON", async () => {
    reply = { status: 200, statusText: "OK", responseText: "garbage" };
    const error = await api.uploadFiles([]).catch((e) => e);
    expect(error).toBeInstanceOf(ApiError);
    expect(error.status).toBe(200);
    expect(error.message).toBe("Invalid server response");
  });
});
