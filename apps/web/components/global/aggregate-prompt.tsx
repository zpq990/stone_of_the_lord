"use client";

import Link from "next/link";
import { CircleAlert, Loader2, Sparkles, Square } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { StreamPane } from "@/components/global/aggregate-stream-pane";
import { intentLabel } from "@/lib/format";
import type { AggregateStreamState } from "@/lib/hooks/aggregate-state";
import { useAggregateGeneration } from "@/lib/hooks/use-aggregate-generation";

export function AggregatePrompt({
  input,
  intents,
  disabled = false,
}: {
  input: string;
  intents: string[];
  disabled?: boolean;
}) {
  const generation = useAggregateGeneration();

  function start() {
    if (disabled) return;
    void generation.start(input, intents);
  }

  const streams = generation.order
    .map((id) => generation.streams[id])
    .filter((stream): stream is AggregateStreamState => Boolean(stream));

  return (
    <div className="space-y-3 rounded-xl border bg-background p-3">
      <div className="flex flex-wrap items-center gap-2">
        <Badge>建议并行</Badge>
        {intents.map((intent) => (
          <Badge key={intent} variant="outline">
            {intentLabel(intent)}
          </Badge>
        ))}
        <span className="text-xs text-muted-foreground">
          检测到同时需要调研与文案，可一次并行生成。
        </span>
      </div>

      <div className="flex flex-wrap items-center gap-2">
        <Button
          type="button"
          size="sm"
          onClick={start}
          disabled={disabled || generation.isBusy}
        >
          {generation.isBusy ? (
            <Loader2 className="size-4 animate-spin" />
          ) : (
            <Sparkles className="size-4" />
          )}
          {generation.isBusy ? "并行生成中…" : "并行生成"}
        </Button>
        {generation.isBusy ? (
          <Button
            type="button"
            size="sm"
            variant="outline"
            onClick={generation.cancel}
          >
            <Square className="size-3.5" />
            停止接收
          </Button>
        ) : null}
      </div>

      {generation.status === "cancelled" ? (
        <div className="rounded-xl border border-dashed bg-muted/20 px-3 py-2 text-xs text-muted-foreground">
          已停止接收。后台生成会继续完成，可稍后在
          <Link className="mx-1 text-primary hover:underline" href="/research">
            调研历史
          </Link>
          或
          <Link className="mx-1 text-primary hover:underline" href="/copywriting">
            文案历史
          </Link>
          查看结果。
        </div>
      ) : null}

      {generation.error ? (
        <div className="flex flex-wrap items-center gap-3 rounded-xl border border-destructive/30 bg-destructive/5 px-3 py-2 text-xs text-destructive">
          <CircleAlert className="size-4 shrink-0" />
          <span className="flex-1">{generation.error.message}</span>
          <Button
            type="button"
            variant="outline"
            size="xs"
            onClick={start}
            disabled={disabled || generation.isBusy}
          >
            重试
          </Button>
        </div>
      ) : null}

      {streams.length > 0 ? (
        <div className="grid gap-3 md:grid-cols-2">
          {streams.map((stream) => (
            <StreamPane key={stream.streamId} stream={stream} />
          ))}
        </div>
      ) : null}
    </div>
  );
}
