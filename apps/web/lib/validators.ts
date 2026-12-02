import { z } from "zod";

const optionalText = (max: number) =>
  z.string().trim().max(max, `不能超过 ${max} 个字符`);

export const loginSchema = z.object({
  username: z.string().trim().min(1, "请输入用户名").max(64, "用户名过长"),
  password: z.string().min(1, "请输入密码").max(256, "密码过长"),
});

export const routeInputSchema = z.object({
  input: z
    .string()
    .trim()
    .min(1, "请输入要识别的指令")
    .max(2000, "指令不能超过 2000 个字符"),
});

export const cardFormSchema = z.object({
  name: z.string().trim().min(1, "请输入姓名").max(128, "姓名过长"),
  company: optionalText(256),
  title: optionalText(256),
  phone: optionalText(64),
  wechat: optionalText(64),
  email: optionalText(256).refine(
    (value) => !value || /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(value),
    "邮箱格式不正确",
  ),
  address: optionalText(256),
  tags: optionalText(512),
  remark: optionalText(1000),
});

export const visitFormSchema = z.object({
  customerId: z.string().trim().min(1, "请选择客户"),
  plannedAt: z.string().min(1, "请选择计划时间"),
  location: optionalText(256),
  purpose: optionalText(500),
});

export const visitStatusSchema = z.object({
  status: z.enum(["planned", "visited", "cancelled"]),
});

export const recordFormSchema = z.object({
  customerId: z.string().trim().min(1, "请选择客户"),
  planId: z.string().trim().optional(),
  visitedAt: z.string().trim().optional(),
  content: z.string().trim().min(1, "请填写拜访内容").max(5000, "内容过长"),
  result: optionalText(1000),
  nextActions: optionalText(2000),
});

export const changePasswordSchema = z
  .object({
    oldPassword: z.string().min(1, "请输入当前密码"),
    newPassword: z
      .string()
      .min(8, "新密码至少 8 个字符")
      .max(256, "新密码过长"),
    confirmPassword: z.string().min(1, "请再次输入新密码"),
  })
  .refine((values) => values.newPassword === values.confirmPassword, {
    message: "两次输入的新密码不一致",
    path: ["confirmPassword"],
  });

export const apiKeyFormSchema = z.object({
  name: z.string().trim().min(1, "请输入名称").max(64, "名称过长"),
});

export type LoginValues = z.infer<typeof loginSchema>;
export type RouteInputValues = z.infer<typeof routeInputSchema>;
export type CardFormValues = z.infer<typeof cardFormSchema>;
export type VisitFormValues = z.infer<typeof visitFormSchema>;
export type RecordFormValues = z.infer<typeof recordFormSchema>;
export type ChangePasswordValues = z.infer<typeof changePasswordSchema>;
export type ApiKeyFormValues = z.infer<typeof apiKeyFormSchema>;
