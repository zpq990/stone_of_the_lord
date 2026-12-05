import type { Intent } from "@/lib/api/aliases";

const dateTimeFormatter = new Intl.DateTimeFormat("zh-CN", {
  year: "numeric",
  month: "2-digit",
  day: "2-digit",
  hour: "2-digit",
  minute: "2-digit",
  hour12: false,
});

const dateFormatter = new Intl.DateTimeFormat("zh-CN", {
  year: "numeric",
  month: "2-digit",
  day: "2-digit",
});

export function formatDateTime(value?: string | null): string {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return dateTimeFormatter.format(date);
}

export function formatDate(value?: string | null): string {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return dateFormatter.format(date);
}

/** Convert a `datetime-local`/`date` input value to an ISO 8601 UTC string. */
export function toIsoFromInput(value?: string | null): string | undefined {
  if (!value) return undefined;
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return undefined;
  return date.toISOString();
}

/** Convert an ISO timestamp to the value expected by `datetime-local`. */
export function toLocalInputValue(value?: string | null): string {
  if (!value) return "";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "";
  const pad = (part: number) => String(part).padStart(2, "0");
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(
    date.getHours(),
  )}:${pad(date.getMinutes())}`;
}

export const INTENT_LABELS: Record<Intent, string> = {
  sales: "销售 Agent",
  research: "调研 Agent",
  copywriting: "文案 Agent",
  video: "视频 Agent",
  orchestration: "编排引擎",
  query: "数据查询",
  general: "通用",
};

export const INTENT_DESCRIPTIONS: Record<Intent, string> = {
  sales: "客户名片、拜访计划与拜访记录",
  research: "行业调研报告生成",
  copywriting: "营销文案生成",
  video: "图片 + 配音合成口播视频",
  orchestration: "客户数据 + 图片合成口播视频",
  query: "查询销售数据",
  general: "未命中明确意图",
};

export function intentLabel(intent: string): string {
  return INTENT_LABELS[intent as Intent] ?? intent;
}

export function intentDescription(intent: string): string {
  return INTENT_DESCRIPTIONS[intent as Intent] ?? "未识别的意图";
}

export function layerLabel(layer: string): string {
  if (layer === "rule") return "规则命中";
  if (layer === "llm") return "LLM 兜底";
  if (layer === "explicit") return "手动指定";
  return "兜底";
}

export function confidenceLabel(confidence: number): string {
  return `${Math.round(confidence * 100)}%`;
}

export const VISIT_STATUS_LABELS: Record<string, string> = {
  planned: "计划中",
  visited: "已拜访",
  cancelled: "已取消",
};

export function visitStatusLabel(status: string): string {
  return VISIT_STATUS_LABELS[status] ?? status;
}

export const API_KEY_STATUS_LABELS: Record<string, string> = {
  active: "有效",
  revoked: "已作废",
  expired: "已过期",
};

export function apiKeyStatusLabel(status: string): string {
  return API_KEY_STATUS_LABELS[status] ?? status;
}

export const VIDEO_STATUS_LABELS: Record<string, string> = {
  queued: "排队中",
  running: "生成中",
  completed: "已完成",
  failed: "失败",
};

export function videoStatusLabel(status: string): string {
  return VIDEO_STATUS_LABELS[status] ?? status;
}

export function imageSelectionModeLabel(mode: string): string {
  if (mode === "auto") return "自动挑选";
  if (mode === "mixed") return "手动 + 自动";
  return "手动选择";
}

export function imageSelectionSourceLabel(source: string): string {
  if (source === "llm") return "LLM 语义挑选";
  if (source === "fallback") return "最近素材回退";
  return "无";
}

export const ORCHESTRATION_STEP_LABELS: Record<string, string> = {
  collect: "读取客户资料",
  video: "生成口播视频",
};

export function orchestrationStepLabel(name: string): string {
  return ORCHESTRATION_STEP_LABELS[name] ?? name;
}

export function formatSeconds(value?: number | null): string {
  if (value == null || !Number.isFinite(value) || value < 0) return "—";
  const rounded = Math.round(value * 10) / 10;
  const minutes = Math.floor(rounded / 60);
  const seconds = rounded - minutes * 60;
  if (minutes === 0) return `${seconds.toFixed(1)}s`;
  return `${minutes}:${seconds.toFixed(1).padStart(4, "0")}`;
}

export function formatBytes(value?: number | null): string {
  if (!value || value <= 0) return "—";
  const units = ["B", "KB", "MB", "GB"];
  let amount = value;
  let unit = 0;
  while (amount >= 1024 && unit < units.length - 1) {
    amount /= 1024;
    unit += 1;
  }
  return `${amount.toFixed(unit === 0 ? 0 : 1)} ${units[unit]}`;
}

export function roleLabel(role: string): string {
  if (role === "admin") return "管理员";
  if (role === "user") return "普通用户";
  return role;
}

export function truncate(text: string, max = 80): string {
  const normalized = text.replace(/\s+/g, " ").trim();
  return normalized.length > max ? `${normalized.slice(0, max)}…` : normalized;
}

/** Strip leading Markdown heading markers from a summary snippet. */
export function stripMarkdownPrefix(text?: string | null): string {
  if (!text) return "";
  return text
    .replace(/^#{1,6}\s*/, "")
    .replace(/\*\*/g, "")
    .trim();
}
