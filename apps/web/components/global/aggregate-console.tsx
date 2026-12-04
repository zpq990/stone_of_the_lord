"use client";

import Link from "next/link";
import { useState } from "react";
import { CircleAlert, Loader2, Square, Sparkles } from "lucide-react";

import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Checkbox } from "@/components/ui/checkbox";
import { Textarea } from "@/components/ui/textarea";
import { StreamPane } from "@/components/global/aggregate-stream-pane";
import type { AggregateStreamState } from "@/lib/hooks/aggregate-state";
import { useAggregateGeneration } from "@/lib/hooks/use-aggregate-generation";

const OPTIONS = [
  { id: "research", label: "调研报告", hint: "检索资料并生成报告" },
  { id: "copywriting", label: "营销文案", hint: "按平台生成推广文案" },
] as const;

export function AggregateConsole() {
  const [input, setInput] = useState("");
  const [selected, setSelected] = useState<string[]>(
    OPTIONS.map((option) => option.id),
  );
  const generation = useAggregateGeneration();

  const canStart = input.trim().length > 0 && selected.length >= 2;

  function toggle(id: string, checked: boolean) {
    setSelected((current) =>
      checked
        ? Array.from(new Set([...current, id]))
        : current.filter((item) => item !== id),
    );
  }

  function submit() {
    if (!canStart) return;
    void generation.start(
      input.trim(),
      OPTIONS.filter((option) => selected.includes(option.id)).map(
        (option) => option.id,
      ),
    );
  }

  const streams = generation.order
    .map((id) => generation.streams[id])
    .filter((stream): stream is AggregateStreamState => Boolean(stream));

  return (
    <Card>
      <CardHeader>
        <div className="flex items-center gap-2">
          <span className="flex size-8 items-center justify-center rounded-lg bg-primary/10 text-primary">
            <Sparkles className="size-4" />
          </span>
          <div>
            <CardTitle className="text-base">多 Agent 并行</CardTitle>
            <CardDescription>
              同一条请求同时跑调研和文案，两路结果在同一条事件流里返回。
            </CardDescription>
          </div>
        </div>
      </CardHeader>
      <CardContent className="space-y-4">
        <div className="space-y-3">
          <Textarea
            rows={3}
            value={input}
            placeholder="例如：AI CRM 市场趋势，写一条朋友圈新品文案"
            onChange={(event) => setInput(event.target.value)}
            disabled={generation.isBusy}
          />
          <div className="flex flex-wrap items-center gap-4">
            {OPTIONS.map((option) => (
              <label
                key={option.id}
                className="flex cursor-pointer items-center gap-2 text-sm"
              >
                <Checkbox
                  checked={selected.includes(option.id)}
                  onCheckedChange={(checked) =>
                    toggle(option.id, checked === true)
                  }
                  disabled={generation.isBusy}
                />
                <span>{option.label}</span>
                <span className="text-xs text-muted-foreground">
                  {option.hint}
                </span>
              </label>
            ))}
            {selected.length < 2 ? (
              <span className="text-xs text-destructive">至少选择两项</span>
            ) : null}
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <Button
              type="button"
              onClick={submit}
              disabled={!canStart || generation.isBusy}
            >
              {generation.isBusy ? (
                <Loader2 className="size-4 animate-spin" />
              ) : (
                <Sparkles className="size-4" />
              )}
              {generation.isBusy ? "并行生成中…" : "并行生成"}
            </Button>
            {generation.isBusy ? (
              <Button type="button" variant="outline" onClick={generation.cancel}>
                <Square className="size-3.5" />
                停止接收
              </Button>
            ) : null}
          </div>
        </div>

        {generation.status === "cancelled" ? (
          <div className="rounded-xl border border-dashed bg-muted/20 px-4 py-3 text-sm text-muted-foreground">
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
          <div className="flex flex-wrap items-center gap-3 rounded-xl border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
            <CircleAlert className="size-4 shrink-0" />
            <span className="flex-1">{generation.error.message}</span>
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={submit}
              disabled={!canStart || generation.isBusy}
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
      </CardContent>
    </Card>
  );
}
