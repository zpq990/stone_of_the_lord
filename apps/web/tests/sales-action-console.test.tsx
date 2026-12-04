import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { SalesActionConsole } from "@/components/global/sales-action-console";
import {
  useCancelSalesAction,
  useConfirmSalesAction,
  usePlanSalesAction,
} from "@/lib/api/queries";

vi.mock("@/lib/api/queries", () => ({
  usePlanSalesAction: vi.fn(),
  useConfirmSalesAction: vi.fn(),
  useCancelSalesAction: vi.fn(),
}));

vi.mock("sonner", () => ({ toast: { success: vi.fn() } }));

const planMutate = vi.fn();
const confirmMutate = vi.fn();
const cancelMutate = vi.fn();

function mutation(overrides: Record<string, unknown> = {}) {
  return {
    mutate: vi.fn(),
    mutateAsync: vi.fn(),
    isPending: false,
    error: null,
    data: undefined,
    reset: vi.fn(),
    ...overrides,
  } as never;
}

beforeEach(() => {
  planMutate.mockReset();
  confirmMutate.mockReset();
  cancelMutate.mockReset();
  vi.mocked(usePlanSalesAction).mockReturnValue(
    mutation({ mutate: planMutate }) as never,
  );
  vi.mocked(useConfirmSalesAction).mockReturnValue(
    mutation({ mutate: confirmMutate }) as never,
  );
  vi.mocked(useCancelSalesAction).mockReturnValue(
    mutation({ mutate: cancelMutate }) as never,
  );
});

describe("SalesActionConsole", () => {
  it("shows a preview and confirms the pending action", async () => {
    vi.mocked(usePlanSalesAction).mockReturnValue(
      mutation({
        mutate: planMutate,
        data: {
          status: "needs_confirmation",
          action: "create_visit",
          actionLabel: "创建拜访计划",
          summary: "为 张三 创建拜访计划：2026-12-09 10:00",
          pendingActionId: "action-1",
          preview: [
            { label: "客户", value: "张三" },
            { label: "拜访时间", value: "2026-12-09 10:00" },
          ],
        },
      }) as never,
    );

    render(<SalesActionConsole input="拜访张三" />);
    expect(screen.getByText("创建拜访计划")).toBeInTheDocument();
    expect(screen.getByText("张三")).toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "确认创建" }));
    expect(confirmMutate).toHaveBeenCalledWith(
      { actionId: "action-1" },
      expect.any(Object),
    );
  });

  it("re-plans with the selected customer candidate", async () => {
    vi.mocked(usePlanSalesAction).mockReturnValue(
      mutation({
        mutate: planMutate,
        data: {
          status: "needs_clarification",
          message: "找到 2 位叫「张三」的客户，请选择一位。",
          candidates: [
            { id: "customer-1", name: "张三", company: "甲公司" },
          ],
        },
      }) as never,
    );

    render(<SalesActionConsole input="拜访张三" />);
    await userEvent.click(screen.getByRole("button", { name: /张三/ }));

    expect(planMutate).toHaveBeenCalledWith(
      expect.objectContaining({
        input: "拜访张三",
        clientContext: expect.objectContaining({ customerId: "customer-1" }),
      }),
    );
  });

  it("renders customer query results with links", () => {
    vi.mocked(usePlanSalesAction).mockReturnValue(
      mutation({
        mutate: planMutate,
        data: {
          status: "completed",
          action: "query_cards",
          actionLabel: "查询客户",
          message: "找到 1 位匹配「张三」的客户",
          items: [
            {
              id: "card-1",
              name: "张三",
              company: "甲公司",
              title: null,
            },
          ],
        },
      }) as never,
    );

    render(<SalesActionConsole input="查一下张三" />);
    expect(screen.getByText("张三")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "张三" })).toHaveAttribute(
      "href",
      "/sales/cards/card-1",
    );
  });

  it("shows the created result and entity link", () => {
    vi.mocked(useConfirmSalesAction).mockReturnValue(
      mutation({
        mutate: confirmMutate,
        data: {
          status: "created",
          action: "create_card",
          message: "客户名片已创建",
          entity: { id: "card-1" },
          links: { entityUrl: "/sales/cards/card-1" },
        },
      }) as never,
    );

    render(<SalesActionConsole input="创建张三" />);
    expect(screen.getByText("客户名片已创建")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "查看详情" })).toHaveAttribute(
      "href",
      "/sales/cards/card-1",
    );
  });
});
