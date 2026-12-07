import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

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
