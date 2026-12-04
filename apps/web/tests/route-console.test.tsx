import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { RouteConsole } from "@/components/global/route-console";

const { start, route } = vi.hoisted(() => ({
  start: vi.fn(),
  route: { current: {} as Record<string, unknown> },
}));

vi.mock("@/lib/api/queries", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/lib/api/queries")>();
  return { ...actual, useRoute: () => route.current };
});

vi.mock("@/lib/hooks/use-aggregate-generation", () => ({
  useAggregateGeneration: () => ({
    status: "idle",
    streams: {},
    order: [],
    error: undefined,
    start,
    cancel: vi.fn(),
    reset: vi.fn(),
    isBusy: false,
  }),
}));

const MULTI_INPUT = "调研 AI CRM 趋势并写一条朋友圈文案";

function setRoute(overrides: Record<string, unknown> = {}) {
  route.current = {
    data: undefined,
    error: null,
    isPending: false,
    variables: undefined,
    mutate: vi.fn(),
    reset: vi.fn(),
    ...overrides,
  };
}

async function submit(text: string) {
  const user = userEvent.setup();
  await user.type(screen.getByPlaceholderText(/帮我安排下周拜访客户/), text);
  await user.click(screen.getByRole("button", { name: /识别意图/ }));
}

describe("RouteConsole multi-intent", () => {
  beforeEach(() => {
    start.mockReset();
    setRoute();
  });

  it("offers the aggregate prompt for a detected multi-intent input", async () => {
    setRoute({
      data: {
        intent: "copywriting",
        layer: "rule",
        matched: "朋友圈",
        confidence: 1,
        intents: ["research", "copywriting"],
      },
    });
    render(<RouteConsole />);

    await submit(MULTI_INPUT);

    expect(screen.getByText("并行意图")).toBeInTheDocument();
    const button = screen.getByRole("button", { name: /并行生成/ });
    expect(button).toBeEnabled();

    const user = userEvent.setup();
    await user.click(button);
    expect(start).toHaveBeenCalledWith(MULTI_INPUT, [
      "research",
      "copywriting",
    ]);
  });

  it("keeps the single-intent view when no intents are suggested", async () => {
    setRoute({
      data: {
        intent: "research",
        layer: "rule",
        matched: "调研",
        confidence: 1,
        intents: null,
      },
    });
    render(<RouteConsole />);

    await submit("帮我调研 AI CRM 趋势");

    expect(screen.queryByText("并行意图")).not.toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: /并行生成/ }),
    ).not.toBeInTheDocument();
    expect(
      screen.getByRole("link", { name: /打开调研 Agent/ }),
    ).toBeInTheDocument();
  });

  it("hides the prompt while a new route request is pending", async () => {
    setRoute({
      data: {
        intent: "copywriting",
        layer: "rule",
        matched: "朋友圈",
        confidence: 1,
        intents: ["research", "copywriting"],
      },
      isPending: true,
    });
    render(<RouteConsole />);

    expect(screen.queryByText("并行意图")).not.toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: /并行生成/ }),
    ).not.toBeInTheDocument();
  });

  it("hides the prompt when the route request failed", async () => {
    setRoute({
      data: {
        intent: "copywriting",
        layer: "rule",
        matched: "朋友圈",
        confidence: 1,
        intents: ["research", "copywriting"],
      },
      error: new Error("识别失败"),
    });
    render(<RouteConsole />);

    expect(screen.queryByText("并行意图")).not.toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: /并行生成/ }),
    ).not.toBeInTheDocument();
  });
});
