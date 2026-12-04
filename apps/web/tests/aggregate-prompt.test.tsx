import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { AggregatePrompt } from "@/components/global/aggregate-prompt";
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

const INTENTS = ["research", "copywriting"];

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

function renderPrompt(disabled = false) {
  return render(
    <AggregatePrompt
      input="调研 AI CRM 趋势并写一条朋友圈文案"
      intents={INTENTS}
      disabled={disabled}
    />,
  );
}

describe("AggregatePrompt", () => {
  beforeEach(() => {
    start.mockReset();
    cancel.mockReset();
    reset.mockReset();
    setState(INITIAL_AGGREGATE_STATE);
  });

  it("starts both agents only after the explicit click", async () => {
    const user = userEvent.setup();
    renderPrompt();

    expect(start).not.toHaveBeenCalled();
    expect(screen.getByText("建议并行")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /并行生成/ }));
    expect(start).toHaveBeenCalledWith(
      "调研 AI CRM 趋势并写一条朋友圈文案",
      INTENTS,
    );
  });

  it("disables starting while route detection is pending", async () => {
    const user = userEvent.setup();
    renderPrompt(true);

    const startButton = screen.getByRole("button", { name: /并行生成/ });
    expect(startButton).toBeDisabled();
    await user.click(startButton);
    expect(start).not.toHaveBeenCalled();
  });

  it("shows stop while streaming and renders two panes", async () => {
    const user = userEvent.setup();
    setState({
      ...INITIAL_AGGREGATE_STATE,
      status: "streaming",
      order: ["research", "copywriting"],
      streams: {
        research: stream("research", { text: "调研正文" }),
        copywriting: stream("copywriting", { text: "文案正文" }),
      },
    });
    renderPrompt();

    expect(screen.getByText("调研正文")).toBeInTheDocument();
    expect(screen.getByText("文案正文")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /并行生成/ })).toBeDisabled();

    await user.click(screen.getByRole("button", { name: /停止接收/ }));
    expect(cancel).toHaveBeenCalledTimes(1);
  });

  it("renders per-stream errors and result links", () => {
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
    renderPrompt();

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
    renderPrompt();

    expect(screen.getByText(/已停止接收/)).toBeInTheDocument();
    expect(screen.getAllByText("后台继续")).toHaveLength(2);
  });
});
