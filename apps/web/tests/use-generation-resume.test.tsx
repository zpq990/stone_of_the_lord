import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { describe, expect, it, vi } from "vitest";

import { StreamError } from "@/lib/api/client";
import type { SseEvent } from "@/lib/api/sse";
import { useGeneration } from "@/lib/hooks/use-generation";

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

function event(name: string, data: unknown, id: string): SseEvent {
  return { event: name, data, id };
}

describe("useGeneration resume", () => {
  it("resumes from the last event id after an interrupted stream", async () => {
    async function* first(): AsyncGenerator<SseEvent> {
      yield event(
        "meta",
        { task_id: "t1", model: "mock/model", type: "research" },
        "1-0",
      );
      yield event("token", { delta: "你" }, "2-0");
      throw new StreamError("stream_incomplete", "connection lost", {
        taskId: "t1",
      });
    }

    async function* resumed(): AsyncGenerator<SseEvent> {
      // The replayed meta may be synthesized from the DB without a model.
      yield event("meta", { task_id: "t1", type: "research" }, "2-5");
      yield event("token", { delta: "好" }, "3-0");
      yield event("done", { task_id: "t1", result_id: "r1" }, "4-0");
    }

    stream.mockImplementationOnce(() => first());
    stream.mockImplementationOnce(() => resumed());

    const queryClient = new QueryClient();
    const { result } = renderHook(() => useGeneration("research"), {
      wrapper: wrapperFor(queryClient),
    });

    await act(async () => {
      await result.current.start({ topic: "重连" });
    });

    await waitFor(() => expect(result.current.status).toBe("done"));
    expect(result.current.text).toBe("你好");
    expect(result.current.resultId).toBe("r1");
    expect(result.current.meta.model).toBe("mock/model");
    expect(stream).toHaveBeenNthCalledWith(
      1,
      "/api/v1/agents/research",
      expect.objectContaining({ body: { topic: "重连" } }),
    );
    expect(stream).toHaveBeenNthCalledWith(
      2,
      "/api/v1/stream/t1",
      expect.objectContaining({
        method: "GET",
        query: { after: "2-0" },
      }),
    );
  });

  it("does not resume a terminal stream error", async () => {
    async function* failed(): AsyncGenerator<SseEvent> {
      yield event("meta", { task_id: "t1", type: "research" }, "1-0");
      throw new StreamError("upstream_error", "boom", {
        retryable: true,
        taskId: "t1",
      });
    }

    stream.mockImplementationOnce(() => failed());

    const queryClient = new QueryClient();
    const { result } = renderHook(() => useGeneration("research"), {
      wrapper: wrapperFor(queryClient),
    });

    await act(async () => {
      await result.current.start({ topic: "失败" });
    });

    expect(result.current.status).toBe("error");
    expect(result.current.error?.code).toBe("upstream_error");
    expect(stream).toHaveBeenCalledTimes(1);
  });
});
