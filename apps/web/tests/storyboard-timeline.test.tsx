import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { StoryboardTimeline } from "@/components/video/storyboard-timeline";
import type { StoryboardPlan, SubtitleTiming } from "@/lib/api/aliases";

const plan: StoryboardPlan = {
  source: "llm",
  shots: [
    {
      index: 1,
      sentenceStart: 1,
      sentenceEnd: 1,
      start: 0,
      end: 3,
      duration: 3,
      visual: "开场",
      text: "第一句",
      imageIndexes: [0, 1],
    },
    {
      index: 2,
      sentenceStart: 2,
      sentenceEnd: 3,
      start: 3,
      end: 8,
      duration: 5,
      visual: "展开",
      text: "第二句第三句",
      imageIndexes: [2],
    },
  ],
};

const timing: SubtitleTiming = {
  source: "tts",
  cues: [
    { start: 0, end: 3, text: "第一句" },
    { start: 3, end: 8, text: "第二句第三句" },
  ],
};

describe("StoryboardTimeline", () => {
  it("renders shots, visual hints, image indexes and cue timings", () => {
    render(<StoryboardTimeline plan={plan} timing={timing} />);

    expect(screen.getByText("AI 分镜")).toBeInTheDocument();
    expect(screen.getByText("时间戳：TTS 精准")).toBeInTheDocument();
    expect(screen.getByText("镜头 1")).toBeInTheDocument();
    expect(screen.getByText("画面建议：开场")).toBeInTheDocument();
    expect(screen.getByText("使用图片：1、2")).toBeInTheDocument();
    expect(screen.getByText("字幕时间轴（2 条）")).toBeInTheDocument();
    expect(screen.getAllByText(/0\.0s–3\.0s/).length).toBeGreaterThan(0);
  });

  it("labels word-level timing when word boundaries are available", () => {
    render(
      <StoryboardTimeline
        plan={plan}
        timing={{
          ...timing,
          words: [
            { start: 0, end: 1.5, text: "第一" },
            { start: 1.5, end: 3, text: "句" },
          ],
        }}
      />,
    );

    expect(screen.getByText("时间戳：TTS 逐词")).toBeInTheDocument();
    expect(screen.getByText("2 个词级时间点")).toBeInTheDocument();
  });

  it("labels fallback plans and estimated timing", () => {
    render(
      <StoryboardTimeline
        plan={{ source: "fallback", shots: plan.shots ?? [] }}
        timing={{ source: "estimated", cues: [] }}
      />,
    );

    expect(screen.getByText("自动分镜")).toBeInTheDocument();
    expect(screen.getByText("时间戳：字符估算")).toBeInTheDocument();
    expect(
      screen.getByText("未使用 TTS 精确边界，时间戳按字符占比估算。"),
    ).toBeInTheDocument();
  });

  it("renders nothing when no shots are available", () => {
    const { container } = render(
      <StoryboardTimeline plan={null} timing={null} />,
    );
    expect(container).toBeEmptyDOMElement();
  });
});
