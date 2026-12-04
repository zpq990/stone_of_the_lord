"use client";

import Link from "next/link";
import { CircleAlert, Loader2 } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { intentLabel } from "@/lib/format";
import type {
  AggregateStreamState,
  AggregateStreamStatus,
} from "@/lib/hooks/aggregate-state";

function statusLabel(status: AggregateStreamStatus): string {
  switch (status) {
    case "running":
      return "生成中";
    case "done":
      return "已完成";
    case "error":
      return "失败";
    case "detached":
      return "后台继续";
  }
}

function StatusBadge({ status }: { status: AggregateStreamStatus }) {
  if (status === "running") {
    return (
      <Badge variant="secondary" className="gap-1">
        <Loader2 className="size-3 animate-spin" />
        {statusLabel(status)}
      </Badge>
    );
  }
  if (status === "error") {
    return <Badge variant="destructive">{statusLabel(status)}</Badge>;
  }
  if (status === "detached") {
    return <Badge variant="outline">{statusLabel(status)}</Badge>;
  }
  return <Badge>{statusLabel(status)}</Badge>;
}

function resultHref(stream: AggregateStreamState): string | undefined {
  if (!stream.resultId) return undefined;
  return stream.agent === "research"
    ? `/research/${stream.resultId}`
    : `/copywriting/${stream.resultId}`;
}

export function StreamPane({ stream }: { stream: AggregateStreamState }) {
  const href = resultHref(stream);
  return (
    <div className="flex min-h-56 flex-col rounded-xl border bg-background">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b px-3 py-2">
        <div className="flex items-center gap-2">
          <span className="text-sm font-medium">{intentLabel(stream.agent)}</span>
          <StatusBadge status={stream.status} />
        </div>
        {stream.taskId ? (
          <span className="font-mono text-[10px] text-muted-foreground">
            任务 {stream.taskId.slice(0, 8)}
          </span>
        ) : null}
      </div>
      <div className="min-h-32 flex-1 whitespace-pre-wrap px-3 py-3 text-sm leading-6">
        {stream.text}
        {!stream.text && stream.status === "running" ? (
          <span className="text-muted-foreground">等待首个 token…</span>
        ) : null}
      </div>
      {stream.error ? (
        <div className="flex items-start gap-2 border-t px-3 py-2 text-xs text-destructive">
          <CircleAlert className="mt-0.5 size-3.5 shrink-0" />
          <span>{stream.error.message || "生成失败"}</span>
        </div>
      ) : null}
      {href ? (
        <div className="border-t px-3 py-2">
          <Link className="text-xs font-medium text-primary hover:underline" href={href}>
            查看结果
          </Link>
        </div>
      ) : null}
    </div>
  );
}
