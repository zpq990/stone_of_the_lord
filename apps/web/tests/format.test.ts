import { describe, expect, it } from "vitest";

import {
  formatDate,
  formatDateTime,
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

  it("truncates long text", () => {
    expect(truncate("a".repeat(100), 10)).toBe("a".repeat(10) + "…");
    expect(truncate("short", 10)).toBe("short");
  });
});
