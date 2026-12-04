import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook } from "@testing-library/react";
import type { ReactNode } from "react";
import { describe, expect, it, vi } from "vitest";

import {
  useCancelSalesAction,
  useConfirmSalesAction,
  usePlanSalesAction,
} from "@/lib/api/queries";

const { post } = vi.hoisted(() => ({ post: vi.fn() }));

vi.mock("@/lib/auth/session", () => ({
  useAuth: () => ({ client: { post } }),
}));

function wrapperFor(queryClient: QueryClient) {
  return function Wrapper({ children }: { children: ReactNode }) {
    return (
      <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>
    );
  };
}

describe("sales action hooks", () => {
  it("posts the natural-language plan request", async () => {
    post.mockResolvedValue({ status: "needs_clarification" });
    const queryClient = new QueryClient();
    const { result } = renderHook(() => usePlanSalesAction(), {
      wrapper: wrapperFor(queryClient),
    });

    await act(async () => {
      await result.current.mutateAsync({
        input: "查一下张三",
        clientContext: { timeZone: "Asia/Shanghai" },
      });
    });

    expect(post).toHaveBeenCalledWith(
      "/api/v1/agents/sales/actions/plan",
      {
        input: "查一下张三",
        clientContext: { timeZone: "Asia/Shanghai" },
      },
    );
  });

  it("confirms with an idempotency key and invalidates caches", async () => {
    post.mockResolvedValue({
      status: "created",
      action: "create_visit",
      message: "拜访计划已创建",
      entity: { id: "visit-1" },
      links: { entityUrl: "/sales/visits/visit-1" },
    });
    const queryClient = new QueryClient();
    const invalidate = vi.spyOn(queryClient, "invalidateQueries");
    const { result } = renderHook(() => useConfirmSalesAction(), {
      wrapper: wrapperFor(queryClient),
    });

    await act(async () => {
      await result.current.mutateAsync({ actionId: "action-1" });
    });

    expect(post).toHaveBeenCalledWith(
      "/api/v1/agents/sales/actions/action-1/confirm",
      {},
      { idempotencyKey: expect.any(String) },
    );
    expect(invalidate).toHaveBeenCalledWith({ queryKey: ["cards"] });
    expect(invalidate).toHaveBeenCalledWith({ queryKey: ["visits"] });
  });

  it("cancels a pending action", async () => {
    post.mockResolvedValue({ status: "cancelled" });
    const queryClient = new QueryClient();
    const { result } = renderHook(() => useCancelSalesAction(), {
      wrapper: wrapperFor(queryClient),
    });

    await act(async () => {
      await result.current.mutateAsync({ actionId: "action-2" });
    });

    expect(post).toHaveBeenCalledWith(
      "/api/v1/agents/sales/actions/action-2/cancel",
      {},
    );
  });
});
