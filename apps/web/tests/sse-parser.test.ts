import { describe, expect, it } from "vitest";

import { createSseParser, parseSseStream } from "@/lib/api/sse";

function streamFromChunks(chunks: Uint8Array[]): ReadableStream<Uint8Array> {
  return new ReadableStream<Uint8Array>({
    start(controller) {
      for (const chunk of chunks) controller.enqueue(chunk);
      controller.close();
    },
  });
}

describe("createSseParser", () => {
  it("parses a single frame", () => {
    const parser = createSseParser();
    expect(
      parser.push('event: meta\ndata: {"task_id":"t1"}\n\n'),
    ).toEqual([{ event: "meta", data: { task_id: "t1" } }]);
  });

  it("parses the SSE id field", () => {
    const parser = createSseParser();
    expect(
      parser.push('id: 123-0\nevent: token\ndata: {"delta":"a"}\n\n'),
    ).toEqual([{ event: "token", data: { delta: "a" }, id: "123-0" }]);
  });

  it("keeps the last id field in a frame", () => {
    const parser = createSseParser();
    expect(
      parser.push('id: 1-0\nid: 2-0\nevent: token\ndata: {"delta":"a"}\n\n'),
    ).toEqual([{ event: "token", data: { delta: "a" }, id: "2-0" }]);
  });

  it("buffers frames split across chunks", () => {
    const parser = createSseParser();
    expect(parser.push('event: token\ndata: {"delta":"a"}')).toEqual([]);
    expect(parser.push("\n\n")).toEqual([
      { event: "token", data: { delta: "a" } },
    ]);
  });

  it("handles CRLF and multiple frames in one chunk", () => {
    const parser = createSseParser();
    const events = parser.push(
      'event: meta\r\ndata: {"a":1}\r\n\r\nevent: ping\r\ndata: {}\r\n\r\n',
    );
    expect(events).toEqual([
      { event: "meta", data: { a: 1 } },
      { event: "ping", data: {} },
    ]);
  });

  it("ignores comments and preserves multi-line data", () => {
    const parser = createSseParser();
    const events = parser.push(
      ': keep-alive\nevent: token\ndata: line1\ndata: line2\n\n',
    );
    expect(events).toEqual([{ event: "token", data: "line1\nline2" }]);
  });

  it("keeps non-JSON data as a raw string", () => {
    const parser = createSseParser();
    expect(parser.push("event: token\ndata: not-json\n\n")).toEqual([
      { event: "token", data: "not-json" },
    ]);
  });

  it("flushes an unterminated final frame", () => {
    const parser = createSseParser();
    expect(parser.push('event: done\ndata: {"ok":true}')).toEqual([]);
    expect(parser.flush()).toEqual([{ event: "done", data: { ok: true } }]);
  });
});

describe("parseSseStream", () => {
  it("decodes multi-byte Chinese text split across byte chunks", async () => {
    const text = 'event: token\ndata: {"delta":"你好"}\n\n';
    const bytes = new TextEncoder().encode(text);
    // Split inside the UTF-8 sequence for 你 (e4 bd a0).
    const split = bytes.indexOf(0xe4) + 1;
    const stream = streamFromChunks([
      bytes.slice(0, split),
      bytes.slice(split),
    ]);

    const events = [];
    for await (const event of parseSseStream(stream)) events.push(event);

    expect(events).toEqual([{ event: "token", data: { delta: "你好" } }]);
  });

  it("parses frames delivered one byte at a time", async () => {
    const bytes = new TextEncoder().encode(
      'event: ping\ndata: {}\n\nevent: done\ndata: {"result_id":"r1"}\n\n',
    );
    const chunks = Array.from(bytes, (byte) => Uint8Array.of(byte));
    const events = [];
    for await (const event of parseSseStream(streamFromChunks(chunks))) {
      events.push(event);
    }

    expect(events.map((event) => event.event)).toEqual(["ping", "done"]);
  });
});
