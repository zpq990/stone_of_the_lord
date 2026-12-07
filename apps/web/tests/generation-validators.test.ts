import { describe, expect, it } from "vitest";

import {
  copywritingFormSchema,
  researchFormSchema,
  splitPlatforms,
} from "@/lib/validators";

describe("researchFormSchema", () => {
  it("requires a topic", () => {
    expect(
      researchFormSchema.safeParse({
        topic: "  ",
        model: "",
        useSearch: true,
        depth: "standard",
      }).success,
    ).toBe(false);
  });

  it("accepts a topic with the default model", () => {
    expect(
      researchFormSchema.safeParse({
        topic: "2026 年 AI Agent 趋势",
        model: "",
        useSearch: true,
        depth: "standard",
      }).success,
    ).toBe(true);
  });

  it("accepts deep research", () => {
    expect(
      researchFormSchema.safeParse({
        topic: "2026 年 AI Agent 趋势",
        model: "",
        useSearch: true,
        depth: "deep",
      }).success,
    ).toBe(true);
  });

  it("rejects an unknown depth", () => {
    expect(
      researchFormSchema.safeParse({
        topic: "2026 年 AI Agent 趋势",
        model: "",
        useSearch: true,
        depth: "turbo",
      }).success,
    ).toBe(false);
  });

  it("requires depth", () => {
    expect(
      researchFormSchema.safeParse({
        topic: "2026 年 AI Agent 趋势",
        model: "",
        useSearch: true,
      }).success,
    ).toBe(false);
  });

  it("rejects a topic over 2000 chars", () => {
    expect(
      researchFormSchema.safeParse({
        topic: "a".repeat(2001),
        model: "",
        useSearch: true,
        depth: "standard",
      }).success,
    ).toBe(false);
  });
});

describe("copywritingFormSchema", () => {
  const valid = {
    purpose: "朋友圈新品推广",
    style: "轻松",
    audience: "老客户",
    platforms: "朋友圈，小红书",
    model: "",
    useSearch: true,
  };

  it("accepts a valid form", () => {
    expect(copywritingFormSchema.safeParse(valid).success).toBe(true);
  });

  it("requires a purpose", () => {
    expect(
      copywritingFormSchema.safeParse({ ...valid, purpose: "" }).success,
    ).toBe(false);
  });

  it("rejects more than five platforms", () => {
    expect(
      copywritingFormSchema.safeParse({
        ...valid,
        platforms: "a,b,c,d,e,f",
      }).success,
    ).toBe(false);
  });

  it("rejects an over-long style", () => {
    expect(
      copywritingFormSchema.safeParse({
        ...valid,
        style: "a".repeat(65),
      }).success,
    ).toBe(false);
  });
});

describe("splitPlatforms", () => {
  it("splits Chinese/English commas and newlines", () => {
    expect(splitPlatforms("朋友圈,小红书，抖音\n微博")).toEqual([
      "朋友圈",
      "小红书",
      "抖音",
      "微博",
    ]);
  });

  it("returns an empty array for blank input", () => {
    expect(splitPlatforms("   ")).toEqual([]);
  });
});
