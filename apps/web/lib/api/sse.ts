export interface SseEvent<T = unknown> {
  event: string;
  data: T;
  id?: string;
}

export interface SseParser {
  push(chunk: string): SseEvent[];
  flush(): SseEvent[];
}

function parseBlock(block: string): SseEvent | null {
  let event = "message";
  let id: string | undefined;
  const data: string[] = [];

  for (const rawLine of block.split("\n")) {
    const line = rawLine.endsWith("\r") ? rawLine.slice(0, -1) : rawLine;
    if (!line || line.startsWith(":")) continue;

    const colon = line.indexOf(":");
    const field = colon === -1 ? line : line.slice(0, colon);
    let value = colon === -1 ? "" : line.slice(colon + 1);
    if (value.startsWith(" ")) value = value.slice(1);

    if (field === "event") {
      event = value || "message";
    } else if (field === "id") {
      id = value || undefined;
    } else if (field === "data") {
      data.push(value);
    }
  }

  if (data.length === 0) return null;
  const raw = data.join("\n");

  let parsed: unknown = raw;
  try {
    parsed = JSON.parse(raw);
  } catch {
    // Keep the raw string; the caller can decide how to handle it.
  }
  return id ? { event, data: parsed, id } : { event, data: parsed };
}

/**
 * Byte-safe SSE parser.
 *
 * Feed decoded text chunks with `push`; it buffers partial frames. At EOF call
 * `flush` to parse a final frame that was not terminated by a blank line.
 */
export function createSseParser(): SseParser {
  let buffer = "";

  return {
    push(chunk: string): SseEvent[] {
      if (!chunk) return [];
      buffer += chunk;
      buffer = buffer.replace(/\r\n/g, "\n");

      const events: SseEvent[] = [];
      let boundary = buffer.indexOf("\n\n");
      while (boundary !== -1) {
        const block = buffer.slice(0, boundary);
        buffer = buffer.slice(boundary + 2);
        const event = parseBlock(block);
        if (event) events.push(event);
        boundary = buffer.indexOf("\n\n");
      }
      return events;
    },

    flush(): SseEvent[] {
      if (!buffer.trim()) {
        buffer = "";
        return [];
      }
      const block = buffer;
      buffer = "";
      const event = parseBlock(block);
      return event ? [event] : [];
    },
  };
}

/**
 * Decode a byte stream and yield parsed SSE frames.
 *
 * `TextDecoder` is used with `stream: true` so multi-byte UTF-8 sequences that
 * straddle chunk boundaries (common with Chinese tokens) are not corrupted.
 */
export async function* parseSseStream(
  stream: ReadableStream<Uint8Array>,
): AsyncGenerator<SseEvent, void, void> {
  const reader = stream.getReader();
  const decoder = new TextDecoder();
  const parser = createSseParser();

  try {
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      const text = decoder.decode(value, { stream: true });
      for (const event of parser.push(text)) yield event;
    }
    const tail = decoder.decode();
    for (const event of parser.push(tail)) yield event;
    for (const event of parser.flush()) yield event;
  } finally {
    reader.releaseLock();
  }
}
