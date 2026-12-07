import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { describe, expect, it, vi } from "vitest";

import type { SseEvent } from "@/lib/api/sse";
import { useGeneration } from "@/lib/hooks/use-generation";

const { stream, post, get } = vi.hoisted(() => ({
  stream: vi.fn(),
  post: vi.fn(),
  get: vi.fn(),
}));

vi.mock("@/lib/auth/session", () => ({
  useAuth: () => ({ client: { stream, post, get } }),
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

describe("useGeneration server cancellation", () => {
  it("cancels the background task and reflects the cancelled terminal state", async () => {
    async function* hanging(signal?: AbortSignal): AsyncGenerator<SseEvent> {
      yield event("meta", { task_id: "t1", type: "research" }, "1-0");
      yield event("token", { delta: "你" }, "2-0");
      await new Promise<void>((resolve) => {
        if (signal?.aborted) return resolve();
        signal?.addEventListener("abort", () => resolve(), { once: true });
      });
    }
    stream.mockImplementation(
      (_path: string, options: { signal?: AbortSignal }) =>
        hanging(options.signal),
    );
    post.mockResolvedValue({
      id: "t1",
      type: "research",
      status: "failed",
      input: {},
      result: { error: "cancelled", message: "Generation cancelled" },
    });

    const queryClient = new QueryClient();
    const { result } = renderHook(() => useGeneration("research"), {
      wrapper: wrapperFor(queryClient),
    });

    let started: Promise<void> | undefined;
    await act(async () => {
      started = result.current.start({ topic: "取消" });
      await Promise.resolve();
    });
    await waitFor(() => expect(result.current.status).toBe("streaming"));

    act(() => result.current.cancel());
    await waitFor(() => expect(result.current.background).toBe(true));

    await act(async () => {
      await result.current.cancelBackground();
    });

    expect(post).toHaveBeenCalledWith("/api/v1/tasks/t1/cancel", {});
    expect(result.current.status).toBe("cancelled");
    expect(result.current.background).toBe(false);
    expect(result.current.backgroundCancelled).toBe(true);
    expect(result.current.text).toBe("你");

    act(() => result.current.reset());
    await act(async () => {
      await started;
    });
  });
});
