import { describe, expect, it } from "vitest";
import { createSSEParser, parseSSE } from "../lib/sse";

describe("createSSEParser", () => {
  it("parses frames split across chunks without losing token spaces", () => {
    const events: Array<[string, string]> = [];
    const parser = createSSEParser((event, data) => events.push([event, data]));

    parser("event: sources\ndata: [{\"n\":1}]\n\nevent: token\ndata: \" leading\"");
    parser("\n\nevent: done\ndata: {\"latency_ms\":2}\n\n");

    expect(events).toEqual([
      ["sources", "[{\"n\":1}]"],
      ["token", "\" leading\""],
      ["done", "{\"latency_ms\":2}"],
    ]);
  });

  it("parses JSON payloads with parseSSE", () => {
    expect(parseSSE("event: done\ndata: {\"latency_ms\":12}\n\n")).toEqual([
      { event: "done", data: { latency_ms: 12 } },
    ]);
  });
});
