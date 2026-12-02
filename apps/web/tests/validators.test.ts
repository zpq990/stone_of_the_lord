import { describe, expect, it } from "vitest";

import {
  apiKeyFormSchema,
  cardFormSchema,
  changePasswordSchema,
  loginSchema,
  recordFormSchema,
  routeInputSchema,
  visitFormSchema,
} from "@/lib/validators";

describe("validators", () => {
  it("requires a card name and accepts optional fields", () => {
    expect(cardFormSchema.safeParse({ name: "" }).success).toBe(false);
    const result = cardFormSchema.safeParse({
      name: "张三",
      company: "",
      title: "",
      phone: "",
      wechat: "",
      email: "",
      address: "",
      tags: "",
      remark: "",
    });
    expect(result.success).toBe(true);
  });

  it("rejects an invalid email", () => {
    const result = cardFormSchema.safeParse({
      name: "张三",
      company: "",
      title: "",
      phone: "",
      wechat: "",
      email: "not-an-email",
      address: "",
      tags: "",
      remark: "",
    });
    expect(result.success).toBe(false);
  });

  it("requires customer and planned time for a visit", () => {
    expect(
      visitFormSchema.safeParse({
        customerId: "",
        plannedAt: "",
        location: "",
        purpose: "",
      }).success,
    ).toBe(false);
    expect(
      visitFormSchema.safeParse({
        customerId: "customer-1",
        plannedAt: "2026-12-05T10:00",
        location: "",
        purpose: "",
      }).success,
    ).toBe(true);
  });

  it("requires visit content", () => {
    expect(
      recordFormSchema.safeParse({
        customerId: "customer-1",
        content: "",
      }).success,
    ).toBe(false);
  });

  it("requires matching new passwords of at least 8 chars", () => {
    expect(
      changePasswordSchema.safeParse({
        oldPassword: "old",
        newPassword: "short",
        confirmPassword: "short",
      }).success,
    ).toBe(false);
    expect(
      changePasswordSchema.safeParse({
        oldPassword: "old",
        newPassword: "new-password",
        confirmPassword: "different",
      }).success,
    ).toBe(false);
    expect(
      changePasswordSchema.safeParse({
        oldPassword: "old",
        newPassword: "new-password",
        confirmPassword: "new-password",
      }).success,
    ).toBe(true);
  });

  it("validates login, route input and API key names", () => {
    expect(loginSchema.safeParse({ username: "", password: "" }).success).toBe(false);
    expect(routeInputSchema.safeParse({ input: "  " }).success).toBe(false);
    expect(routeInputSchema.safeParse({ input: "帮我安排拜访" }).success).toBe(true);
    expect(apiKeyFormSchema.safeParse({ name: "" }).success).toBe(false);
    expect(apiKeyFormSchema.safeParse({ name: "CLI" }).success).toBe(true);
  });
});
