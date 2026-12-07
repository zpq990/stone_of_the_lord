import { afterAll, afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import { setupServer } from "msw/node";
import { http, HttpResponse } from "msw";

import { createApiClient } from "@/lib/api/client";
import type { SseEvent } from "@/lib/api/sse";

const BASE = "http://api.test";
const server = setupServer();
const encoder = new TextEncoder();

beforeAll(() => server.listen());
afterEach(() => server.resetHandlers());
afterAll(() => server.close());

function sseBody(frames: string[]): ReadableStream<Uint8Array> {
  return new ReadableStream<Uint8Array>({
    start(controller) {
      for (const frame of frames) controller.enqueue(encoder.encode(frame));
      controller.close();
    },
  });
}

function streamResponse(frames: string[]) {
  return new HttpResponse(sseBody(frames), {
    headers: { "Content-Type": "text/event-stream; charset=utf-8" },
  });
}

function makeClient(
  overrides: Partial<Parameters<typeof createApiClient>[0]> = {},
) {
  return createApiClient({
    baseUrl: BASE,
    getAccessToken: () => "token-1",
    refresh: vi.fn(async () => null),
    ...overrides,
  });
}

async function collect(
  client: ReturnType<typeof createApiClient>,
): Promise<SseEvent[]> {
  const events: SseEvent[] = [];
  for await (const event of client.stream("/stream", {
    body: { topic: "test" },
  })) {
    events.push(event);
  }
  return events;
}

describe("ApiClient.stream", () => {
  it("yields meta, token and done frames", async () => {
    server.use(
      http.post(`${BASE}/stream`, () =>
        streamResponse([
          'event: meta\ndata: {"task_id":"t1","model":"m","type":"research"}\n\n',
          'event: token\ndata: {"delta":"你"}\n\n',
          'event: token\ndata: {"delta":"好"}\n\n',
          'event: done\ndata: {"task_id":"t1","result_id":"r1","finish_reason":"stop","search_degraded":false}\n\n',
        ]),
      ),
    );

    const events = await collect(makeClient());

    expect(events.map((event) => event.event)).toEqual([
      "meta",
      "token",
      "token",
      "done",
    ]);
    expect((events[1].data as { delta: string }).delta).toBe("你");
    expect((events[3].data as { result_id: string }).result_id).toBe("r1");
  });

  it("supports GET replay with query cursor and SSE ids", async () => {
    let seenContentType: string | null = null;
    server.use(
      http.get(`${BASE}/stream`, ({ request }) => {
        expect(request.url).toBe(`${BASE}/stream?after=1-0`);
        seenContentType = request.headers.get("content-type");
        return streamResponse([
          'id: 2-0\nevent: token\ndata: {"delta":"续"}\n\n',
          'id: 3-0\nevent: done\ndata: {"task_id":"t1","result_id":"r1"}\n\n',
        ]);
      }),
    );

    const events: SseEvent[] = [];
    for await (const event of makeClient().stream("/stream", {
      method: "GET",
      query: { after: "1-0" },
    })) {
      events.push(event);
    }

    expect(seenContentType).toBeNull();
    expect(events.map((event) => event.event)).toEqual(["token", "done"]);
    expect(events.map((event) => event.id)).toEqual(["2-0", "3-0"]);
  });

  it("refreshes once on a pre-stream invalid_token and retries with the new token", async () => {
    let calls = 0;
    const seen: Array<string | null> = [];
    server.use(
      http.post(`${BASE}/stream`, ({ request }) => {
        calls += 1;
        seen.push(request.headers.get("authorization"));
        if (calls === 1) {
          return HttpResponse.json(
            { code: "invalid_token", message: "expired" },
            { status: 401 },
          );
        }
        return streamResponse([
          'event: done\ndata: {"task_id":"t1","result_id":"r1","finish_reason":"stop","search_degraded":false}\n\n',
        ]);
      }),
    );

    const refresh = vi.fn(async () => "token-2");
    const events = await collect(makeClient({ refresh }));

    expect(refresh).toHaveBeenCalledTimes(1);
    expect(seen).toEqual(["Bearer token-1", "Bearer token-2"]);
    expect(events.map((event) => event.event)).toEqual(["done"]);
  });

  it("maps an in-stream error frame to StreamError with taskId", async () => {
    server.use(
      http.post(`${BASE}/stream`, () =>
        streamResponse([
          'event: meta\ndata: {"task_id":"t1","model":"m","type":"research"}\n\n',
          'event: error\ndata: {"code":"upstream_error","message":"boom","retryable":true}\n\n',
        ]),
      ),
    );

    await expect(collect(makeClient())).rejects.toMatchObject({
      name: "StreamError",
      code: "upstream_error",
      retryable: true,
      taskId: "t1",
    });
  });

  it("rejects an EOF without a done/error frame", async () => {
    server.use(
      http.post(`${BASE}/stream`, () =>
        streamResponse([
          'event: meta\ndata: {"task_id":"t1","model":"m","type":"research"}\n\n',
          'event: token\ndata: {"delta":"partial"}\n\n',
        ]),
      ),
    );

    await expect(collect(makeClient())).rejects.toMatchObject({
      name: "StreamError",
      code: "stream_incomplete",
      taskId: "t1",
    });
  });

  it("rejects a non-SSE response", async () => {
    server.use(
      http.post(`${BASE}/stream`, () => HttpResponse.json({ ok: true })),
    );

    await expect(collect(makeClient())).rejects.toMatchObject({
      code: "invalid_stream",
    });
  });
});
