import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { AggregateConsole } from "@/components/global/aggregate-console";
import {
  INITIAL_AGGREGATE_STATE,
  type AggregateState,
  type AggregateStreamState,
} from "@/lib/hooks/aggregate-state";

const { start, cancel, reset, state } = vi.hoisted(() => ({
  start: vi.fn(),
  cancel: vi.fn(),
  reset: vi.fn(),
  state: { current: {} as Record<string, unknown> },
}));

vi.mock("@/lib/hooks/use-aggregate-generation", () => ({
  useAggregateGeneration: () => ({
    ...state.current,
    start,
    cancel,
    reset,
  }),
}));

function setState(next: AggregateState & { isBusy?: boolean }) {
  state.current = {
    ...INITIAL_AGGREGATE_STATE,
    error: undefined,
    isBusy: next.status === "streaming",
    ...next,
  };
}

function stream(
  streamId: "research" | "copywriting",
  overrides: Partial<AggregateStreamState> = {},
): AggregateStreamState {
  return {
    streamId,
    agent: streamId,
    taskId: `task-${streamId}`,
    text: "",
    status: "running",
    ...overrides,
  };
}

describe("AggregateConsole", () => {
  beforeEach(() => {
    start.mockReset();
    cancel.mockReset();
    reset.mockReset();
    setState(INITIAL_AGGREGATE_STATE);
  });

  it("starts with both agents selected and requires input", async () => {
    const user = userEvent.setup();
    render(<AggregateConsole />);

    const checkboxes = screen.getAllByRole("checkbox");
    expect(checkboxes).toHaveLength(2);
    checkboxes.forEach((box) => expect(box).toBeChecked());

    const startButton = screen.getByRole("button", { name: /并行生成/ });
    expect(startButton).toBeDisabled();

    await user.type(
      screen.getByPlaceholderText(/AI CRM 市场趋势/),
      "AI CRM 趋势",
    );
    expect(startButton).toBeEnabled();

    await user.click(startButton);
    expect(start).toHaveBeenCalledWith("AI CRM 趋势", [
      "research",
      "copywriting",
    ]);
  });

  it("disables start when fewer than two agents are selected", async () => {
    const user = userEvent.setup();
    render(<AggregateConsole />);

    await user.type(
      screen.getByPlaceholderText(/AI CRM 市场趋势/),
      "AI CRM 趋势",
    );
    await user.click(screen.getAllByRole("checkbox")[0]);

    expect(
      screen.getByRole("button", { name: /并行生成/ }),
    ).toBeDisabled();
    expect(screen.getByText("至少选择两项")).toBeInTheDocument();
  });

  it("renders two panes, per-stream errors and result links", () => {
    setState({
      ...INITIAL_AGGREGATE_STATE,
      status: "done",
      order: ["research", "copywriting"],
      streams: {
        research: stream("research", {
          status: "done",
          text: "调研正文",
          resultId: "result-r",
        }),
        copywriting: stream("copywriting", {
          status: "error",
          error: { code: "upstream_error", message: "文案生成失败" },
        }),
      },
    });
    render(<AggregateConsole />);

    expect(screen.getByText("调研正文")).toBeInTheDocument();
    expect(screen.getByText("文案生成失败")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "查看结果" })).toHaveAttribute(
      "href",
      "/research/result-r",
    );
  });

  it("shows the background-continues notice after stopping", () => {
    setState({
      ...INITIAL_AGGREGATE_STATE,
      status: "cancelled",
      order: ["research", "copywriting"],
      streams: {
        research: stream("research", { status: "detached" }),
        copywriting: stream("copywriting", { status: "detached" }),
      },
    });
    render(<AggregateConsole />);

    expect(screen.getByText(/已停止接收/)).toBeInTheDocument();
    expect(screen.getAllByText("后台继续")).toHaveLength(2);
  });

  it("shows a stop button while streaming", async () => {
    const user = userEvent.setup();
    setState({
      ...INITIAL_AGGREGATE_STATE,
      status: "streaming",
      order: ["research", "copywriting"],
      streams: {
        research: stream("research"),
        copywriting: stream("copywriting"),
      },
    });
    render(<AggregateConsole />);

    await user.click(screen.getByRole("button", { name: /停止接收/ }));
    expect(cancel).toHaveBeenCalledTimes(1);
  });
});
