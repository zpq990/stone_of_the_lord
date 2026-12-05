import { describe, expect, it } from "vitest";

import {
  formatDate,
  formatDateTime,
  imageSelectionModeLabel,
  imageSelectionSourceLabel,
  intentDescription,
  intentLabel,
  toIsoFromInput,
  toLocalInputValue,
  truncate,
  visitStatusLabel,
} from "@/lib/format";

describe("format", () => {
  it("converts datetime-local values to ISO and back", () => {
    const iso = toIsoFromInput("2026-12-05T10:30");
    expect(iso).toBe(new Date("2026-12-05T10:30").toISOString());
    expect(toLocalInputValue(iso)).toBe("2026-12-05T10:30");
  });

  it("returns undefined for empty or invalid dates", () => {
    expect(toIsoFromInput("")).toBeUndefined();
    expect(toIsoFromInput("not-a-date")).toBeUndefined();
    expect(toLocalInputValue("not-a-date")).toBe("");
  });

  it("formats dates and falls back for invalid input", () => {
    expect(formatDate("2026-12-05T10:30:00Z")).not.toBe("—");
    expect(formatDateTime(undefined)).toBe("—");
    expect(formatDateTime("not-a-date")).toBe("not-a-date");
  });

  it("maps intents and statuses to Chinese labels", () => {
    expect(intentLabel("sales")).toBe("销售 Agent");
    expect(intentLabel("unknown")).toBe("unknown");
    expect(intentDescription("sales")).toContain("客户名片");
    expect(visitStatusLabel("planned")).toBe("计划中");
    expect(visitStatusLabel("other")).toBe("other");
  });

  it("maps image selection modes and sources", () => {
    expect(imageSelectionModeLabel("manual")).toBe("手动选择");
    expect(imageSelectionModeLabel("auto")).toBe("自动挑选");
    expect(imageSelectionModeLabel("mixed")).toBe("手动 + 自动");
    expect(imageSelectionSourceLabel("llm")).toBe("LLM 语义挑选");
    expect(imageSelectionSourceLabel("fallback")).toBe("最近素材回退");
    expect(imageSelectionSourceLabel("none")).toBe("无");
  });

  it("truncates long text", () => {
    expect(truncate("a".repeat(100), 10)).toBe("a".repeat(10) + "…");
    expect(truncate("short", 10)).toBe("short");
  });
});
