import { describe, expect, it } from "vitest";

import { orchestrationFormSchema, validateOrchestrationSelection } from "@/lib/validators";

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

describe("orchestrationFormSchema", () => {
  it("accepts an empty brief and keeps the visit limit", () => {
    const parsed = orchestrationFormSchema.parse({
      brief: "",
      visitLimitPerCustomer: 5,
      model: "",
    });
    expect(parsed.visitLimitPerCustomer).toBe(5);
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
