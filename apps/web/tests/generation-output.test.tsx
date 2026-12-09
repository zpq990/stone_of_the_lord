import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { GenerationOutput } from "@/components/generation/generation-output";
import type { GenerationState } from "@/lib/hooks/use-generation";

function doneState(overrides: Partial<GenerationState> = {}): GenerationState {
  return {
    status: "done",
    text: "生成内容",
    meta: {},
    error: null,
    background: false,
    ...overrides,
  };
}

describe("GenerationOutput search cache hint", () => {
  it("shows the cache hint for a successful cache hit", () => {
    render(
      <GenerationOutput
        state={doneState({ searchCacheHit: true })}
        intent="research"
        onCancel={() => {}}
      />,
    );

    expect(
      screen.getByText("本次搜索结果来自缓存，信息时效以来源页面为准。"),
    ).toBeInTheDocument();
  });

  it("hides the cache hint when search is degraded", () => {
    render(
      <GenerationOutput
        state={doneState({ searchCacheHit: true, searchDegraded: true })}
        intent="research"
        onCancel={() => {}}
      />,
    );

    expect(
      screen.queryByText("本次搜索结果来自缓存，信息时效以来源页面为准。"),
    ).not.toBeInTheDocument();
    expect(
      screen.getByText("本次未使用搜索或搜索无结果，内容基于模型知识生成。"),
    ).toBeInTheDocument();
  });
});

describe("GenerationOutput deep research fallback hint", () => {
  it("explains a timeout fallback", () => {
    render(
      <GenerationOutput
        state={doneState({ deepFallback: "timeout" })}
        intent="research"
        onCancel={() => {}}
      />,
    );

    expect(
      screen.getByText("深度调研超时，本次已回退为普通搜索。"),
    ).toBeInTheDocument();
  });

  it("explains an error fallback", () => {
    render(
      <GenerationOutput
        state={doneState({ deepFallback: "error" })}
        intent="research"
        onCancel={() => {}}
      />,
    );

    expect(
      screen.getByText("深度调研失败，本次已回退为普通搜索。"),
    ).toBeInTheDocument();
  });

  it("shows no fallback hint when deep research completed", () => {
    render(
      <GenerationOutput
        state={doneState({ deepFallback: null })}
        intent="research"
        onCancel={() => {}}
      />,
    );

    expect(
      screen.queryByText(/深度调研.*回退为普通搜索/),
    ).not.toBeInTheDocument();
  });
});

describe("GenerationOutput background cancel", () => {
  it("offers a server cancel action after stopping receipt", () => {
    const onCancelBackground = vi.fn();
    render(
      <GenerationOutput
        state={doneState({ status: "cancelled", background: true })}
        intent="research"
        onCancel={() => {}}
        onCancelBackground={onCancelBackground}
      />,
    );

    fireEvent.click(screen.getByRole("button", { name: /取消后台生成/ }));
    expect(onCancelBackground).toHaveBeenCalledTimes(1);
  });

  it("shows the cancelled notice once the background task is cancelled", () => {
    render(
      <GenerationOutput
        state={doneState({
          status: "cancelled",
          background: false,
          backgroundCancelled: true,
        })}
        intent="research"
        onCancel={() => {}}
      />,
    );

    expect(screen.getByText("后台生成已取消")).toBeInTheDocument();
    expect(
      screen.getByText("后台生成已取消，未保留本次结果。"),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: /取消后台生成/ }),
    ).not.toBeInTheDocument();
  });
});
