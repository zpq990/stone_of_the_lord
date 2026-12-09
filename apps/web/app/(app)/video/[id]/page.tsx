"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { ArrowLeft, Clapperboard, FileText, XCircle } from "lucide-react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import {
  Card,
  CardContent,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { ConfirmDialog } from "@/components/common/confirm-dialog";
import { CopyButton } from "@/components/common/copy-button";
import { ErrorState } from "@/components/common/error-state";
import { PageHeader } from "@/components/common/page-header";
import {
  AuthenticatedAudio,
  AuthenticatedDownload,
  AuthenticatedImage,
  AuthenticatedVideo,
} from "@/components/video/authenticated-media";
import { VideoStatusBadge } from "@/components/video/video-status-badge";
import { StoryboardTimeline } from "@/components/video/storyboard-timeline";
import { useCancelVideoJob, useVideoJob } from "@/lib/hooks/use-video-job";
import { ProgressBar } from "@/components/video/progress-bar";
import { isApiError } from "@/lib/api/client";
import {
  formatBytes,
  formatDateTime,
  imageSelectionModeLabel,
  imageSelectionSourceLabel,
} from "@/lib/format";

export default function VideoDetailPage() {
  const params = useParams<{ id: string }>();
  const job = useVideoJob(params.id);
  const cancelJob = useCancelVideoJob();

  async function onCancel() {
    try {
      await cancelJob.mutateAsync(params.id);
      toast.success("视频任务已取消");
    } catch (error) {
      toast.error(isApiError(error) ? error.message : "取消失败，请稍后重试");
    }
  }

  if (job.isPending) {
    return (
      <div className="space-y-4">
        <Skeleton className="h-8 w-48" />
        <Skeleton className="h-96 w-full" />
      </div>
    );
  }

  if (job.error || !job.data) {
    return (
      <div className="space-y-4">
        <Button asChild variant="ghost" size="sm">
          <Link href="/video">
            <ArrowLeft className="size-4" />
            返回视频
          </Link>
        </Button>
        <ErrorState
          error={job.error ?? new Error("视频任务不存在")}
          onRetry={() => job.refetch()}
        />
      </div>
    );
  }

  const data = job.data;
  const outputPath = data.outputMaterialId
    ? `/api/v1/files/${data.outputMaterialId}`
    : null;
  const inputs = data.inputs ?? [];
  const imageMaterialIds = data.imageMaterialIds ?? [];
  const images = inputs.filter((item) => item.role === "image");
  const audio = inputs.find((item) => item.role === "audio");
  const selection = data.imageSelection;
  const cardPlan = data.cardPlan;
  const cardItems = cardPlan?.cards ?? [];
  const generated = data.imageSource === "generate";
  const autoIds = new Set(selection?.autoMaterialIds ?? []);
  const autoCount = selection?.autoMaterialIds?.length ?? 0;
  const isPicking =
    !generated &&
    selection === null &&
    (data.status === "queued" || data.status === "running");
  const active = data.status === "queued" || data.status === "running";

  return (
    <div className="space-y-4">
      <Button asChild variant="ghost" size="sm">
        <Link href="/video">
          <ArrowLeft className="size-4" />
          返回视频
        </Link>
      </Button>

      <PageHeader
        title="视频任务详情"
        description={data.brief}
        actions={
          <div className="flex items-center gap-2">
            <VideoStatusBadge status={data.status} />
            {active ? (
              <ConfirmDialog
                trigger={
                  <Button variant="outline" size="sm">
                    <XCircle className="size-3.5" />
                    取消任务
                  </Button>
                }
                title="取消视频任务？"
                description="将停止当前渲染并释放并发槽，已生成的部分不会保留。"
                confirmLabel="取消任务"
                cancelLabel="继续等待"
                destructive
                loading={cancelJob.isPending}
                onConfirm={onCancel}
              />
            ) : null}
            {outputPath && data.status === "completed" ? (
              <AuthenticatedDownload path={outputPath} filename={`video-${data.id}.mp4`} />
            ) : null}
          </div>
        }
      />

      {data.tts ? (
        <p className="text-xs text-muted-foreground">
          配音音色：{data.ttsVoice ?? "服务端默认"} · 语速：
          {data.ttsRate ?? "服务端默认"}
        </p>
      ) : null}

      <div className="grid items-start gap-4 xl:grid-cols-[1.6fr_1fr]">
        <div className="space-y-4">
          <Card>
            <CardHeader>
              <CardTitle className="text-base">成片</CardTitle>
            </CardHeader>
            <CardContent>
              {outputPath ? (
                <AuthenticatedVideo path={outputPath} />
              ) : (
                <div className="flex aspect-video items-center justify-center rounded-lg border border-dashed bg-muted/30 text-sm text-muted-foreground">
                  {data.status === "failed"
                    ? "任务失败，未生成成片"
                    : "渲染中，完成后可在此播放"}
                </div>
              )}
            </CardContent>
          </Card>

          <Card>
            <CardHeader className="flex-row items-center justify-between space-y-0">
              <CardTitle className="text-base">口播脚本</CardTitle>
              {data.script ? <CopyButton value={data.script} /> : null}
            </CardHeader>
            <CardContent>
              {data.script ? (
                <pre className="max-h-96 overflow-auto whitespace-pre-wrap rounded-md bg-muted/40 p-3 text-sm leading-6">
                  {data.script}
                </pre>
              ) : (
                <p className="text-sm text-muted-foreground">
                  {data.status === "failed" ? "未生成脚本" : "脚本生成中…"}
                </p>
              )}
            </CardContent>
          </Card>

          <Card>
            <CardHeader className="flex-row items-center justify-between space-y-0">
              <CardTitle className="text-base">
                {generated ? "生成数据卡片" : "输入素材"}
              </CardTitle>
              {generated ? (
                <Badge variant="secondary">Pillow 生成</Badge>
              ) : selection ? (
                <Badge variant="secondary">
                  {imageSelectionModeLabel(selection.mode)}
                </Badge>
              ) : null}
            </CardHeader>
            <CardContent className="space-y-3">
              {isPicking ? (
                <p className="text-xs text-muted-foreground">
                  素材挑选中，完成后会自动从素材库补齐。
                </p>
              ) : null}
              {generated ? (
                cardPlan ? (
                  <>
                    <p className="text-xs text-muted-foreground">
                      {cardPlan.width}×{cardPlan.height} · 竖屏 · 共{" "}
                      {cardItems.length} 张
                    </p>
                    <ul className="space-y-1.5">
                      {cardItems.map((card) => (
                        <li
                          key={card.index}
                          className="flex items-center gap-2 rounded-md border px-2.5 py-1.5 text-xs"
                        >
                          <FileText className="size-3.5 shrink-0 text-muted-foreground" />
                          <span className="rounded bg-muted px-1.5 py-0.5 text-muted-foreground">
                            {card.kind === "cover"
                              ? "封面"
                              : card.kind === "customer"
                                ? "客户卡"
                                : "汇总卡"}
                          </span>
                          <span className="min-w-0 flex-1 truncate">
                            {card.title}
                          </span>
                          {card.kind === "customer" ? (
                            <span className="text-muted-foreground">
                              {card.visitCount ?? 0} 次拜访
                            </span>
                          ) : null}
                        </li>
                      ))}
                    </ul>
                    {cardPlan.truncated ? (
                      <p className="text-xs text-amber-600 dark:text-amber-400">
                        客户较多，仅前几位生成客户卡；汇总卡统计全部客户。
                      </p>
                    ) : null}
                  </>
                ) : (
                  <p className="text-xs text-muted-foreground">
                    卡片生成中，完成后会显示清单。
                  </p>
                )
              ) : (
                <div className="grid grid-cols-2 gap-2 sm:grid-cols-3">
                  {images.map((image, index) => (
                    <figure key={image.id} className="space-y-1">
                      <AuthenticatedImage
                        path={image.downloadUrl}
                        alt={image.filename ?? `素材 ${index + 1}`}
                        className="aspect-video w-full rounded-md border object-cover"
                      />
                      <figcaption className="truncate text-xs text-muted-foreground">
                        {index === 0 ? "首图 · " : ""}
                        {autoIds.has(image.id) ? "自动 · " : ""}
                        {image.filename ?? image.id}
                        {image.sizeBytes ? ` · ${formatBytes(image.sizeBytes)}` : ""}
                      </figcaption>
                    </figure>
                  ))}
                </div>
              )}
              {audio ? (
                <div className="space-y-1">
                  <p className="text-xs text-muted-foreground">
                    配音：{audio.filename ?? audio.id}
                    {audio.sizeBytes ? ` · ${formatBytes(audio.sizeBytes)}` : ""}
                  </p>
                  <AuthenticatedAudio path={audio.downloadUrl} />
                </div>
              ) : (
                <p className="text-xs text-muted-foreground">
                  {generated
                    ? "无配音：成片为静音，每张卡片 3 秒。"
                    : data.storyboard
                      ? "无配音：成片为静音，图片按分镜节奏切换。"
                      : "无配音：成片为静音，每张图片 3 秒。"}
                </p>
              )}
            </CardContent>
          </Card>

          <StoryboardTimeline
            plan={data.storyboardPlan}
            timing={data.subtitleTiming}
          />
        </div>

        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2 text-base">
              <Clapperboard className="size-4 text-muted-foreground" />
              任务状态
            </CardTitle>
          </CardHeader>
          <CardContent className="space-y-4 text-sm">
            <div className="space-y-2">
              <div className="flex items-center justify-between">
                <span className="text-muted-foreground">进度</span>
                <span className="font-medium">{data.progress}%</span>
              </div>
              <ProgressBar value={data.progress} />
              {data.status === "queued" || data.status === "running" ? (
                <p className="text-xs text-muted-foreground">
                  页面每 1.5 秒自动刷新，可离开页面稍后回来查看。
                </p>
              ) : null}
            </div>

            {data.error ? (
              <div className="rounded-md border border-destructive/30 bg-destructive/5 p-2 text-xs text-destructive">
                {data.error}
              </div>
            ) : null}

            <dl className="space-y-2 text-xs">
              <div className="flex justify-between gap-3">
                <dt className="text-muted-foreground">任务 ID</dt>
                <dd className="truncate font-mono">{data.taskId}</dd>
              </div>
              <div className="flex justify-between gap-3">
                <dt className="text-muted-foreground">创建时间</dt>
                <dd>{formatDateTime(data.createdAt)}</dd>
              </div>
              <div className="flex justify-between gap-3">
                <dt className="text-muted-foreground">更新时间</dt>
                <dd>{formatDateTime(data.updatedAt)}</dd>
              </div>
              <div className="flex justify-between gap-3">
                <dt className="text-muted-foreground">
                  {generated ? "卡片数量" : "图片数量"}
                </dt>
                <dd>
                  {generated
                    ? cardItems.length
                    : imageMaterialIds.length}
                </dd>
              </div>
              <div className="flex justify-between gap-3">
                <dt className="text-muted-foreground">素材来源</dt>
                <dd>
                  {generated
                    ? "生成数据卡片"
                    : selection
                      ? imageSelectionModeLabel(selection.mode)
                      : isPicking
                        ? "挑选中"
                        : "手动选择"}
                </dd>
              </div>
              <div className="flex justify-between gap-3">
                <dt className="text-muted-foreground">自动挑选</dt>
                <dd>
                  {generated
                    ? "不使用"
                    : selection && autoCount > 0
                      ? `${autoCount} 张 · ${imageSelectionSourceLabel(
                          selection.source,
                        )} · 候选 ${selection.candidates ?? 0}`
                      : "无"}
                </dd>
              </div>
              <div className="flex justify-between gap-3">
                <dt className="text-muted-foreground">配音</dt>
                <dd>
                  {data.tts ? "TTS" : data.audioMaterialId ? "上传" : "无"}
                </dd>
              </div>
              <div className="flex justify-between gap-3">
                <dt className="text-muted-foreground">字幕</dt>
                <dd>
                  {!data.subtitles
                    ? "无"
                    : data.status === "completed"
                      ? "已烧录"
                      : "已开启"}
                </dd>
              </div>
              <div className="flex justify-between gap-3">
                <dt className="text-muted-foreground">分镜</dt>
                <dd>
                  {!data.storyboard
                    ? "无"
                    : data.storyboardPlan
                      ? data.storyboardPlan.source === "llm"
                        ? "AI 分镜"
                        : "自动分镜"
                      : data.status === "completed"
                        ? "无"
                        : "已开启"}
                </dd>
              </div>
            </dl>
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
