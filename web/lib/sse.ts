export type Source = {
  n: number;
  source: string;
  page: number | null;
  score: number;
  text: string;
};

export type SSEHandler = (event: string, data: string) => void;

export function createSSEParser(onEvent: SSEHandler): (chunk: string) => void {
  let buffer = "";

  return (chunk: string) => {
    buffer += chunk.replace(/\r\n/g, "\n");
    let boundary = buffer.indexOf("\n\n");

    while (boundary >= 0) {
      const frame = buffer.slice(0, boundary);
      buffer = buffer.slice(boundary + 2);
      let event = "message";
      const data: string[] = [];

      for (const line of frame.split("\n")) {
        if (line.startsWith("event:")) event = line.slice(6).trim();
        if (line.startsWith("data:")) data.push(line.slice(5).replace(/^ /, ""));
      }

      if (data.length > 0) onEvent(event, data.join("\n"));
      boundary = buffer.indexOf("\n\n");
    }
  };
}

export function parseSSE(text: string): Array<{ event: string; data: unknown }> {
  const events: Array<{ event: string; data: unknown }> = [];
  const parser = createSSEParser((event, raw) => {
    try {
      events.push({ event, data: JSON.parse(raw) });
    } catch {
      events.push({ event, data: raw });
    }
  });
  parser(`${text.replace(/\r\n/g, "\n")}\n\n`);
  return events;
}
