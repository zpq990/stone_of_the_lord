import { describe, expect, it } from "vitest";

import {
  orchestrationFormSchema,
  validateMediaSelection,
  validateOrchestrationSelection,
  validateVideoFiles,
} from "@/lib/validators";

describe("validateOrchestrationSelection", () => {
  it("requires at least one customer", () => {
    expect(validateOrchestrationSelection([], null)).toBe("请至少选择 1 位客户");
  });

  it("caps customers at ten", () => {
    const ids = Array.from({ length: 11 }, (_, index) => `card-${index}`);
    expect(validateOrchestrationSelection(ids, null)).toBe("最多选择 10 位客户");
  });

  it("allows auto mode and up to fifty manual visits", () => {
    const ids = ["card-1"];
    expect(validateOrchestrationSelection(ids, null)).toBeNull();
    expect(
      validateOrchestrationSelection(
        ids,
        Array.from({ length: 50 }, (_, index) => `visit-${index}`),
      ),
    ).toBeNull();
    expect(
      validateOrchestrationSelection(
        ids,
        Array.from({ length: 51 }, (_, index) => `visit-${index}`),
      ),
    ).toBe("最多选择 50 条拜访记录");
  });
});

describe("validateMediaSelection", () => {
  it("requires at least one image from uploads or the material library", () => {
    expect(validateMediaSelection(0)).toBe("请至少选择或上传 1 张图片");
    expect(validateMediaSelection(1)).toBeNull();
  });

  it("caps the combined image count", () => {
    expect(validateMediaSelection(10)).toBeNull();
    expect(validateMediaSelection(11)).toBe("最多选择 10 张图片");
  });
});

describe("validateVideoFiles", () => {
  it("can validate library-only selections without uploaded images", () => {
    expect(validateVideoFiles([], null, { requireImages: false })).toBeNull();
    expect(validateVideoFiles([], null)).toBe("请至少选择 1 张图片");
  });
});

describe("orchestrationFormSchema", () => {
  it("accepts an empty brief and keeps the visit limit", () => {
    const parsed = orchestrationFormSchema.parse({
      brief: "",
      visitLimitPerCustomer: 5,
      model: "",
    });
    expect(parsed.visitLimitPerCustomer).toBe(5);
    expect(parsed.subtitles).toBe(false);
    expect(parsed.tts).toBe(false);
    expect(parsed.storyboard).toBe(false);
  });

  it("accepts the subtitle, tts and storyboard toggles", () => {
    const parsed = orchestrationFormSchema.parse({
      brief: "",
      visitLimitPerCustomer: 5,
      subtitles: true,
      tts: true,
      storyboard: true,
    });
    expect(parsed.subtitles).toBe(true);
    expect(parsed.tts).toBe(true);
    expect(parsed.storyboard).toBe(true);
  });

  it("rejects a brief over 2000 characters and an out-of-range limit", () => {
    expect(
      orchestrationFormSchema.safeParse({
        brief: "x".repeat(2001),
        visitLimitPerCustomer: 5,
      }).success,
    ).toBe(false);
    expect(
      orchestrationFormSchema.safeParse({
        brief: "",
        visitLimitPerCustomer: 11,
      }).success,
    ).toBe(false);
  });
});
