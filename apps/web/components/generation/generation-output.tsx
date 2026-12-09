"use client";

import Link from "next/link";
import type { ReactNode } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  ExternalLink,
  Loader2,
  Sparkles,
  Square,
  XCircle,
  type LucideIcon,
} from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardHeader,
} from "@/components/ui/card";
import { Markdown } from "@/components/common/markdown";
import type {
  GenerationError,
  GenerationIntent,
  GenerationState,
} from "@/lib/hooks/use-generation";

function resultHref(intent: GenerationIntent, id: string): string {
  return intent === "research" ? `/research/${id}` : `/copywriting/${id}`;
}

function errorTitle(error: GenerationError): string {
  switch (error.code) {
    case "rate_limited":
      return "并发生成已达上限";
    case "service_unavailable":
      return "LLM 服务不可用";
    case "validation_error":
      return "请求校验失败";
    case "stream_incomplete":
      return "生成连接中断";
    case "upstream_error":
    case "upstream_timeout":
      return "上游模型调用失败";
    case "background_failed":
      return "后台生成失败";
    case "background_timeout":
      return "后台任务超时";
    default:
      return "生成失败";
  }
}

function errorHint(error: GenerationError): string | null {
  switch (error.code) {
    case "rate_limited":
      return error.retryAfterSeconds
        ? `每用户同时最多 2 个生成任务，请 ${error.retryAfterSeconds} 秒后重试。`
        : "每用户同时最多 2 个生成任务，请稍后重试。";
    case "service_unavailable":
      return "后端未配置 LLM，或模型服务暂时不可用。";
    case "validation_error":
      return error.allowed?.length
        ? `可选模型：${error.allowed.join("、")}`
        : "请检查输入内容后重试。";
    case "stream_incomplete":
      return "连接提前结束；后台可能仍在生成，可稍后在历史中查看。";
    case "background_failed":
    case "background_timeout":
      return "请稍后在历史中查看，或重新生成。";
    default:
      return error.retryable ? "该错误可重试。" : null;
  }
}

function GenerationErrorPanel({
  error,
  onRetry,
}: {
  error: GenerationError;
  onRetry?: () => void;
}) {
  return (
    <div className="rounded-xl border border-destructive/30 bg-destructive/5 p-4">
      <div className="flex items-start gap-3">
        <AlertTriangle className="mt-0.5 size-4 text-destructive" />
        <div className="min-w-0 flex-1 space-y-1">
          <p className="text-sm font-medium">{errorTitle(error)}</p>
          {errorHint(error) ? (
            <p className="text-sm text-muted-foreground">{errorHint(error)}</p>
          ) : null}
          <p className="break-words text-xs text-muted-foreground/80">
            {error.message}
            {error.traceId ? ` · trace ${error.traceId}` : ""}
          </p>
        </div>
        {onRetry ? (
          <Button variant="outline" size="sm" onClick={onRetry}>
            重试
          </Button>
        ) : null}
      </div>
    </div>
  );
}

function StatusBar({
  icon: Icon,
  label,
  busy,
  meta,
  right,
}: {
  icon: LucideIcon;
  label: string;
  busy?: boolean;
  meta?: GenerationState["meta"];
  right?: ReactNode;
}) {
  return (
    <div className="flex flex-wrap items-center gap-2 text-sm">
      <Icon
        className={
          busy ? "size-4 animate-spin text-primary" : "size-4 text-muted-foreground"
        }
      />
      <span className="font-medium">{label}</span>
      {meta?.model ? <Badge variant="outline">{meta.model}</Badge> : null}
      {meta?.taskId ? (
        <span className="font-mono text-[10px] text-muted-foreground/70">
          task {meta.taskId.slice(0, 8)}
        </span>
      ) : null}
      {right ? <div className="ml-auto">{right}</div> : null}
    </div>
  );
}

export function GenerationOutput({
  state,
  intent,
  onCancel,
  onCancelBackground,
  cancellingBackground = false,
  onRetry,
}: {
  state: GenerationState;
  intent: GenerationIntent;
  onCancel: () => void;
  onCancelBackground?: () => void;
  cancellingBackground?: boolean;
  onRetry?: () => void;
}) {
  const {
    status,
    text,
    meta,
    resultId,
    searchDegraded,
    retrievalDegraded,
    searchCacheHit,
    deepFallback,
    error,
    background,
    backgroundCancelled,
    backgroundCancelError,
  } = state;

  if (status === "idle") {
    return (
      <Card>
        <CardContent className="flex flex-col items-center justify-center gap-3 py-14 text-center">
          <span className="flex size-10 items-center justify-center rounded-full bg-muted text-muted-foreground">
            <Sparkles className="size-5" />
          </span>
          <div>
            <p className="text-sm font-medium">等待生成</p>
            <p className="text-sm text-muted-foreground">
              填写左侧表单并开始生成，结果会逐字出现在这里。
            </p>
          </div>
        </CardContent>
      </Card>
    );
  }

  return (
    <Card>
      <CardHeader className="space-y-3">
        {status === "streaming" ? (
          <StatusBar
            icon={Loader2}
            label="正在生成"
            busy
            meta={meta}
            right={
              <Button variant="outline" size="sm" onClick={onCancel}>
                <Square className="size-3.5" />
                停止接收
              </Button>
            }
          />
        ) : null}

        {status === "done" ? (
          <StatusBar
            icon={CheckCircle2}
            label="生成完成"
            meta={meta}
            right={
              resultId ? (
                <Button asChild size="sm">
                  <Link href={resultHref(intent, resultId)}>
                    查看完整结果
                    <ExternalLink className="size-3.5" />
                  </Link>
                </Button>
              ) : null
            }
          />
        ) : null}

        {status === "cancelled" ? (
          <StatusBar
            icon={background ? Loader2 : Square}
            label={
              background
                ? "已停止接收，后台继续生成"
                : backgroundCancelled
                  ? "后台生成已取消"
                  : "已停止接收"
            }
            busy={background}
            meta={meta}
            right={
              <div className="flex flex-wrap items-center gap-2">
                {background && onCancelBackground ? (
                  <Button
                    variant="outline"
                    size="sm"
                    disabled={cancellingBackground}
                    onClick={onCancelBackground}
                  >
                    {cancellingBackground ? (
                      <Loader2 className="size-3.5 animate-spin" />
                    ) : (
                      <XCircle className="size-3.5" />
                    )}
                    取消后台生成
                  </Button>
                ) : null}
                {state.backgroundResultId ? (
                  <Button asChild size="sm">
                    <Link href={resultHref(intent, state.backgroundResultId)}>
                      查看后台结果
                      <ExternalLink className="size-3.5" />
                    </Link>
                  </Button>
                ) : null}
              </div>
            }
          />
        ) : null}

        {status === "error" ? (
          <StatusBar icon={AlertTriangle} label="生成失败" meta={meta} />
        ) : null}

        {searchDegraded ? (
          <p className="text-xs text-muted-foreground">
            本次未使用搜索或搜索无结果，内容基于模型知识生成。
          </p>
        ) : null}

        {deepFallback ? (
          <p className="text-xs text-muted-foreground">
            {deepFallback === "timeout"
              ? "深度调研超时，本次已回退为普通搜索。"
              : deepFallback === "error"
                ? "深度调研失败，本次已回退为普通搜索。"
                : "深度调研未完成，本次已回退为普通搜索。"}
          </p>
        ) : null}

        {searchCacheHit && !searchDegraded ? (
          <p className="text-xs text-muted-foreground">
            本次搜索结果来自缓存，信息时效以来源页面为准。
          </p>
        ) : null}

        {retrievalDegraded ? (
          <p className="text-xs text-muted-foreground">
            历史参考暂不可用，本次未使用历史内容生成。
          </p>
        ) : null}
      </CardHeader>

      <CardContent className="space-y-4">
        {status === "error" && error ? (
          <GenerationErrorPanel error={error} onRetry={onRetry} />
        ) : null}

        {status === "cancelled" && background ? (
          <p className="rounded-md border bg-muted/40 px-3 py-2 text-xs text-muted-foreground">
            停止只影响当前页面接收；服务端会继续生成并保存。完成后这里会出现结果链接。
          </p>
        ) : null}

        {status === "cancelled" && backgroundCancelError ? (
          <p className="rounded-md border border-destructive/30 bg-destructive/5 px-3 py-2 text-xs text-destructive">
            {backgroundCancelError}
          </p>
        ) : null}

        {status === "cancelled" && backgroundCancelled ? (
          <p className="rounded-md border bg-muted/40 px-3 py-2 text-xs text-muted-foreground">
            后台生成已取消，未保留本次结果。
          </p>
        ) : null}

        {status === "cancelled" && error ? (
          <GenerationErrorPanel error={error} onRetry={onRetry} />
        ) : null}

        {status === "done" ? (
          <Markdown>{text || "（无内容）"}</Markdown>
        ) : (
          <div className="whitespace-pre-wrap break-words text-sm leading-6">
            {text}
            {status === "streaming" ? (
              <span className="ml-0.5 inline-block h-4 w-1 animate-pulse bg-primary align-middle" />
            ) : null}
            {!text && status !== "streaming" ? (
              <span className="text-muted-foreground">（无内容）</span>
            ) : null}
          </div>
        )}
      </CardContent>
    </Card>
  );
}
