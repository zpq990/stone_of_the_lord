import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { describe, expect, it, vi } from "vitest";

import type { SseEvent } from "@/lib/api/sse";
import { StreamError } from "@/lib/api/client";
import { useAggregateGeneration } from "@/lib/hooks/use-aggregate-generation";

const { stream } = vi.hoisted(() => ({ stream: vi.fn() }));

vi.mock("@/lib/auth/session", () => ({
  useAuth: () => ({ client: { stream } }),
}));

function wrapperFor(queryClient: QueryClient) {
  return function Wrapper({ children }: { children: ReactNode }) {
    return (
      <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>
    );
  };
}

function event(name: string, data: unknown): SseEvent {
  return { event: name, data };
}

const META = event("meta", {
  mode: "aggregate",
  streams: [
    {
      stream_id: "research",
      agent: "research",
      task_id: "task-r",
      status: "running",
    },
    {
      stream_id: "copywriting",
      agent: "copywriting",
      task_id: "task-c",
      status: "running",
    },
  ],
});

describe("useAggregateGeneration", () => {
  it("sends an aggregate request and merges two streams", async () => {
    async function* frames(): AsyncGenerator<SseEvent> {
      yield META;
      yield event("token", { stream_id: "research", delta: "调研" });
      yield event("token", { stream_id: "copywriting", delta: "文案" });
      yield event("stream_done", {
        stream_id: "research",
        task_id: "task-r",
        result_id: "result-r",
        search_cache_hit: true,
      });
      yield event("stream_done", {
        stream_id: "copywriting",
        task_id: "task-c",
        result_id: "result-c",
      });
      yield event("done", {
        mode: "aggregate",
        status: "completed",
        streams: [
          { stream_id: "research", status: "completed", result_id: "result-r" },
          {
            stream_id: "copywriting",
            status: "completed",
            result_id: "result-c",
          },
        ],
      });
    }
    stream.mockImplementation(() => frames());

    const queryClient = new QueryClient();
    const invalidate = vi.spyOn(queryClient, "invalidateQueries");
    const { result } = renderHook(() => useAggregateGeneration(), {
      wrapper: wrapperFor(queryClient),
    });

    await act(async () => {
      await result.current.start("AI CRM 趋势", ["research", "copywriting"]);
    });

    expect(stream).toHaveBeenCalledWith("/api/v1/gateway/dispatch", {
      body: {
        input: "AI CRM 趋势",
        responseMode: "aggregate",
        intents: ["research", "copywriting"],
      },
      signal: expect.any(AbortSignal),
    });
    expect(result.current.status).toBe("done");
    expect(result.current.streams.research.text).toBe("调研");
    expect(result.current.streams.copywriting.text).toBe("文案");
    expect(result.current.streams.research.resultId).toBe("result-r");
    expect(result.current.streams.research.searchCacheHit).toBe(true);
    expect(invalidate).toHaveBeenCalledWith({ queryKey: ["research"] });
    expect(invalidate).toHaveBeenCalledWith({ queryKey: ["copywriting"] });
  });

  it("marks running streams detached when the client stops receiving", async () => {
    async function* blocking(signal?: AbortSignal): AsyncGenerator<SseEvent> {
      yield META;
      await new Promise<void>((resolve) => {
        if (signal?.aborted) {
          resolve();
          return;
        }
        signal?.addEventListener("abort", () => resolve(), { once: true });
      });
    }
    stream.mockImplementation(
      (_path: string, options: { signal?: AbortSignal }) =>
        blocking(options.signal),
    );

    const queryClient = new QueryClient();
    const { result } = renderHook(() => useAggregateGeneration(), {
      wrapper: wrapperFor(queryClient),
    });

    let started: Promise<void> | undefined;
    await act(async () => {
      started = result.current.start("AI CRM 趋势", [
        "research",
        "copywriting",
      ]);
      await Promise.resolve();
    });
    await waitFor(() => expect(result.current.order).toHaveLength(2));

    act(() => result.current.cancel());
    await act(async () => {
      await started;
    });

    expect(result.current.status).toBe("cancelled");
    expect(result.current.streams.research.status).toBe("detached");
    expect(result.current.streams.research.taskId).toBe("task-r");
    expect(result.current.streams.copywriting.status).toBe("detached");
  });

  it("surfaces a fatal stream error", async () => {
    async function* failing(): AsyncGenerator<SseEvent> {
      yield META;
      throw new StreamError("upstream_error", "模型服务不可用", {
        retryable: true,
      });
    }
    stream.mockImplementation(() => failing());

    const queryClient = new QueryClient();
    const { result } = renderHook(() => useAggregateGeneration(), {
      wrapper: wrapperFor(queryClient),
    });

    await act(async () => {
      await result.current.start("AI CRM 趋势", ["research", "copywriting"]);
    });

    expect(result.current.status).toBe("error");
    expect(result.current.error?.code).toBe("upstream_error");
    expect(result.current.error?.retryable).toBe(true);
  });
});
