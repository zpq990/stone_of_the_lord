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

export function splitPlatforms(value: string): string[] {
  return value
    .split(/[,，\n]+/)
    .map((platform) => platform.trim())
    .filter(Boolean);
}

export const researchFormSchema = z.object({
  topic: z
    .string()
    .trim()
    .min(1, "请输入调研主题")
    .max(2000, "主题不能超过 2000 个字符"),
  model: z.string().trim().optional(),
  useSearch: z.boolean(),
  depth: z.enum(["standard", "deep"]),
});

export const copywritingFormSchema = z.object({
  purpose: z
    .string()
    .trim()
    .min(1, "请输入文案目的")
    .max(64, "目的不能超过 64 个字符"),
  style: z.string().trim().max(64, "风格不能超过 64 个字符"),
  audience: z.string().trim().max(128, "受众不能超过 128 个字符"),
  platforms: z
    .string()
    .trim()
    .max(200, "平台不能超过 200 个字符")
    .refine((value) => splitPlatforms(value).length <= 5, "最多 5 个平台"),
  model: z.string().trim().optional(),
  useSearch: z.boolean(),
});

export const videoFormSchema = z.object({
  brief: z
    .string()
    .trim()
    .min(1, "请输入视频主题")
    .max(2000, "主题不能超过 2000 个字符"),
  model: z.string().trim().optional(),
  subtitles: z.boolean().default(false),
  tts: z.boolean().default(false),
  ttsVoice: z.string().trim().default(""),
  ttsRate: z.string().trim().default(""),
  storyboard: z.boolean().default(false),
});

export const orchestrationFormSchema = z.object({
  brief: z.string().trim().max(2000, "主题不能超过 2000 个字符"),
  visitLimitPerCustomer: z.number().int().min(0).max(10),
  model: z.string().trim().optional(),
  subtitles: z.boolean().default(false),
  tts: z.boolean().default(false),
  ttsVoice: z.string().trim().default(""),
  ttsRate: z.string().trim().default(""),
  storyboard: z.boolean().default(false),
});

export function validateOrchestrationSelection(
  customerIds: string[],
  visitIds: string[] | null,
): string | null {
  if (customerIds.length < 1) return "请至少选择 1 位客户";
  if (customerIds.length > 10) return "最多选择 10 位客户";
  if (visitIds && visitIds.length > 50) return "最多选择 50 条拜访记录";
  return null;
}

export const VIDEO_IMAGE_MIMES = ["image/png", "image/jpeg", "image/webp"];
export const VIDEO_AUDIO_MIMES = [
  "audio/mpeg",
  "audio/wav",
  "audio/x-wav",
  "audio/wave",
  "audio/mp4",
  "audio/x-m4a",
  "audio/ogg",
  "audio/flac",
  "audio/aac",
];

export const MAX_VIDEO_IMAGES = 10;
export const AUTO_SELECT_IMAGE_COUNT = 5;

export interface VideoFileLimits {
  maxImages?: number;
  maxImageBytes?: number;
  maxAudioBytes?: number;
  requireImages?: boolean;
}

export function validateVideoFiles(
  images: File[],
  audio: File | null,
  limits: VideoFileLimits = {},
): string | null {
  const maxImages = limits.maxImages ?? MAX_VIDEO_IMAGES;
  const maxImageBytes = limits.maxImageBytes ?? 20 * 1024 * 1024;
  const maxAudioBytes = limits.maxAudioBytes ?? 100 * 1024 * 1024;
  if (limits.requireImages !== false && images.length < 1) {
    return "请至少选择 1 张图片";
  }
  if (images.length > maxImages) return `最多选择 ${maxImages} 张图片`;
  for (const image of images) {
    if (!VIDEO_IMAGE_MIMES.includes(image.type)) {
      return "图片仅支持 PNG / JPEG / WebP";
    }
    if (image.size > maxImageBytes) {
      return `单张图片不能超过 ${Math.round(maxImageBytes / 1024 / 1024)}MB`;
    }
  }
  if (audio) {
    if (!VIDEO_AUDIO_MIMES.includes(audio.type)) {
      return "音频仅支持 MP3 / WAV / M4A / OGG / FLAC / AAC";
    }
    if (audio.size > maxAudioBytes) {
      return `音频不能超过 ${Math.round(maxAudioBytes / 1024 / 1024)}MB`;
    }
  }
  return null;
}

export function validateMediaSelection(
  totalImages: number,
  maxImages = MAX_VIDEO_IMAGES,
): string | null {
  if (totalImages < 0) return "图片数量无效";
  if (totalImages > maxImages) return `最多选择 ${maxImages} 张图片`;
  return null;
}

export type LoginValues = z.infer<typeof loginSchema>;
export type RouteInputValues = z.infer<typeof routeInputSchema>;
export type CardFormValues = z.infer<typeof cardFormSchema>;
export type VisitFormValues = z.infer<typeof visitFormSchema>;
export type RecordFormValues = z.infer<typeof recordFormSchema>;
export type ChangePasswordValues = z.infer<typeof changePasswordSchema>;
export type ApiKeyFormValues = z.infer<typeof apiKeyFormSchema>;
export type ResearchFormValues = z.infer<typeof researchFormSchema>;
export type CopywritingFormValues = z.infer<typeof copywritingFormSchema>;
export type VideoFormValues = z.infer<typeof videoFormSchema>;
export type VideoFormInput = z.input<typeof videoFormSchema>;
export type OrchestrationFormValues = z.infer<typeof orchestrationFormSchema>;
export type OrchestrationFormInput = z.input<typeof orchestrationFormSchema>;
