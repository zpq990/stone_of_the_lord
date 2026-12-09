"use client";

import { Badge } from "@/components/ui/badge";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import type { StoryboardPlan, SubtitleTiming } from "@/lib/api/aliases";
import { formatSeconds } from "@/lib/format";

interface StoryboardTimelineProps {
  plan: StoryboardPlan | null | undefined;
  timing: SubtitleTiming | null | undefined;
}

function timingLabel(timing: SubtitleTiming | null | undefined): string {
  if (timing?.source === "tts") {
    return (timing.words?.length ?? 0) > 0 ? "TTS 逐词" : "TTS 精准";
  }
  if (timing?.source === "estimated") return "字符估算";
  return "无";
}

export function StoryboardTimeline({ plan, timing }: StoryboardTimelineProps) {
  const shots = plan?.shots ?? [];
  if (shots.length === 0) return null;

  const total = shots[shots.length - 1]?.end ?? 0;
  const cues = timing?.cues ?? [];

  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2 text-base">
          分镜与字幕时间轴
        </CardTitle>
        <CardDescription>
          镜头由脚本句子切分，画面切换跟随语音节奏；字幕时间戳在 TTS
          配音下精确到词。
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-4">
        <div className="flex flex-wrap items-center gap-2 text-xs">
          <Badge variant="secondary">
            {plan?.source === "llm" ? "AI 分镜" : "自动分镜"}
          </Badge>
          <Badge variant="outline">时间戳：{timingLabel(timing)}</Badge>
          <span className="text-muted-foreground">{shots.length} 个镜头</span>
          {cues.length > 0 ? (
            <span className="text-muted-foreground">{cues.length} 条字幕</span>
          ) : null}
          {(timing?.words?.length ?? 0) > 0 ? (
            <span className="text-muted-foreground">
              {timing?.words?.length} 个词级时间点
            </span>
          ) : null}
        </div>

        {total > 0 ? (
          <div
            className="flex h-3 w-full overflow-hidden rounded-full bg-muted"
            role="img"
            aria-label="分镜时长比例"
          >
            {shots.map((shot, index) => {
              const width = ((shot.end - shot.start) / total) * 100;
              return (
                <div
                  key={shot.index}
                  title={`镜头 ${shot.index}：${formatSeconds(shot.start)}–${formatSeconds(shot.end)}`}
                  className={
                    index % 2 === 0 ? "bg-primary/80" : "bg-primary/45"
                  }
                  style={{ width: `${Math.max(width, 0)}%` }}
                />
              );
            })}
          </div>
        ) : null}

        <ol className="space-y-3">
          {shots.map((shot) => (
            <li key={shot.index} className="rounded-md border p-3 text-sm">
              <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
                <span className="font-medium">镜头 {shot.index}</span>
                <span className="font-mono text-muted-foreground">
                  {formatSeconds(shot.start)}–{formatSeconds(shot.end)} ·{" "}
                  {formatSeconds(shot.duration)}
                </span>
              </div>
              {shot.visual ? (
                <p className="mt-2 text-muted-foreground">
                  画面建议：{shot.visual}
                </p>
              ) : null}
              {shot.text ? (
                <p className="mt-1.5 leading-relaxed">{shot.text}</p>
              ) : null}
              <p className="mt-2 text-xs text-muted-foreground">
                使用图片：
                {(shot.imageIndexes ?? []).length > 0
                  ? (shot.imageIndexes ?? []).map((item) => item + 1).join("、")
                  : "—"}
              </p>
            </li>
          ))}
        </ol>

        {cues.length > 0 ? (
          <details className="rounded-md border p-3">
            <summary className="cursor-pointer text-xs font-medium">
              字幕时间轴（{cues.length} 条）
            </summary>
            <ul className="mt-2 space-y-1.5 text-xs">
              {cues.map((cue, index) => (
                <li key={`${cue.start}-${index}`} className="flex gap-3">
                  <span className="w-32 shrink-0 font-mono text-muted-foreground">
                    {formatSeconds(cue.start)}–{formatSeconds(cue.end)}
                  </span>
                  <span className="leading-relaxed">{cue.text}</span>
                </li>
              ))}
            </ul>
          </details>
        ) : null}

        {timing?.source === "estimated" ? (
          <p className="text-xs text-muted-foreground">
            未使用 TTS 精确边界，时间戳按字符占比估算。
          </p>
        ) : null}
      </CardContent>
    </Card>
  );
}
