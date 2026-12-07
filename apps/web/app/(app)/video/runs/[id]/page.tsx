"use client";

import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import {
  ArrowLeft,
  CheckCircle2,
  CircleDashed,
  Clapperboard,
  FileText,
  Loader2,
  RotateCcw,
  Users,
  XCircle,
} from "lucide-react";
import { toast } from "sonner";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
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
import { isApiError } from "@/lib/api/client";
import {
  AuthenticatedDownload,
  AuthenticatedVideo,
} from "@/components/video/authenticated-media";
import { ProgressBar } from "@/components/video/progress-bar";
import { VideoStatusBadge } from "@/components/video/video-status-badge";
import {
  useCancelOrchestrationRun,
  useOrchestrationRun,
  useRetryOrchestrationRun,
} from "@/lib/hooks/use-orchestration-run";
import {
  formatDateTime,
  orchestrationStepLabel,
  truncate,
} from "@/lib/format";

const STEP_ICONS = {
  queued: CircleDashed,
  running: Loader2,
  completed: CheckCircle2,
  failed: XCircle,
} as const;

export default function OrchestrationRunPage() {
  const params = useParams<{ id: string }>();
  const router = useRouter();
  const run = useOrchestrationRun(params.id);
  const cancel = useCancelOrchestrationRun(params.id);
  const retry = useRetryOrchestrationRun(params.id);

  async function onCancel() {
    try {
      await cancel.mutateAsync();
      toast.success("编排任务已取消");
    } catch (error) {
      toast.error(isApiError(error) ? error.message : "取消失败，请稍后重试");
    }
  }

  async function onRetry() {
    try {
      const created = await retry.mutateAsync();
      toast.success("已创建重试任务");
      router.push(`/video/runs/${created.runId}`);
    } catch (error) {
      toast.error(isApiError(error) ? error.message : "重试失败，请稍后重试");
    }
  }

  if (run.isPending) {
    return (
      <div className="space-y-4">
        <Skeleton className="h-8 w-48" />
        <Skeleton className="h-96 w-full" />
      </div>
    );
  }

  if (run.error || !run.data) {
    return (
      <div className="space-y-4">
        <Button asChild variant="ghost" size="sm">
          <Link href="/video/orchestrate">
            <ArrowLeft className="size-4" />
            返回客户数据生成
          </Link>
        </Button>
        <ErrorState
          error={run.error ?? new Error("编排任务不存在")}
          onRetry={() => run.refetch()}
        />
      </div>
    );
  }

  const data = run.data;
  const active = data.status === "queued" || data.status === "running";
  const cancelled = data.stage === "cancelled";
  const outputPath = data.outputMaterialId
    ? `/api/v1/files/${data.outputMaterialId}`
    : null;
  const steps = [...(data.steps ?? [])].sort((a, b) => a.seq - b.seq);
  const customers = data.sources?.customers ?? [];
  const visits = data.sources?.visits ?? [];
  const customerNames = new Map(customers.map((item) => [item.id, item.name]));
  const cardItems = data.cardPlan?.cards ?? [];

  return (
    <div className="space-y-4">
      <Button asChild variant="ghost" size="sm">
        <Link href="/video/orchestrate">
          <ArrowLeft className="size-4" />
          返回客户数据生成
        </Link>
      </Button>

      <PageHeader
        title="编排任务详情"
        description={data.brief}
        actions={
          <div className="flex flex-wrap items-center justify-end gap-2">
            {cancelled ? (
              <Badge variant="secondary">已取消</Badge>
            ) : (
              <VideoStatusBadge status={data.status} />
            )}
            {active ? (
              <ConfirmDialog
                trigger={
                  <Button variant="outline" size="sm">
                    <XCircle className="size-4" />
                    取消任务
                  </Button>
                }
                title="取消编排任务？"
                description="将停止子视频渲染并释放资源，已生成的部分不会保留。"
                confirmLabel="取消任务"
                cancelLabel="继续等待"
                destructive
                loading={cancel.isPending}
                onConfirm={onCancel}
              />
            ) : null}
            {data.status === "failed" ? (
              <Button
                variant="outline"
                size="sm"
                disabled={retry.isPending}
                onClick={() => void onRetry()}
              >
                <RotateCcw className="size-4" />
                {retry.isPending ? "重试中…" : "重试任务"}
              </Button>
            ) : null}
            {outputPath && data.status === "completed" ? (
              <AuthenticatedDownload
                path={outputPath}
                filename={`orchestration-${data.id}.mp4`}
              />
            ) : null}
          </div>
        }
      />

      <div className="grid items-start gap-4 xl:grid-cols-[1.6fr_1fr]">
        <div className="space-y-4">
          <Card>
            <CardHeader>
              <CardTitle className="text-base">成片</CardTitle>
            </CardHeader>
            <CardContent className="space-y-2">
              {outputPath ? (
                <AuthenticatedVideo path={outputPath} />
              ) : (
                <div className="flex aspect-video items-center justify-center rounded-lg border border-dashed bg-muted/30 text-sm text-muted-foreground">
                  {data.status === "failed"
                    ? "任务失败，未生成成片"
                    : "生成中，完成后可在此播放"}
                </div>
              )}
              {data.videoJobId ? (
                <Button asChild variant="outline" size="sm">
                  <Link href={`/video/${data.videoJobId}`}>
                    <Clapperboard className="size-4" />
                    查看子视频任务与脚本
                  </Link>
                </Button>
              ) : null}
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle className="text-base">执行步骤</CardTitle>
            </CardHeader>
            <CardContent>
              <ol className="space-y-4">
                {steps.map((step) => {
                  const Icon =
                    STEP_ICONS[step.status as keyof typeof STEP_ICONS] ??
                    CircleDashed;
                  return (
                    <li key={step.seq} className="space-y-1.5">
                      <div className="flex items-center justify-between gap-2">
                        <div className="flex items-center gap-2">
                          <Icon
                            className={`size-4 ${
                              step.status === "running"
                                ? "animate-spin text-sky-600"
                                : step.status === "completed"
                                  ? "text-emerald-600"
                                  : step.status === "failed"
                                    ? "text-destructive"
                                    : "text-muted-foreground"
                            }`}
                          />
                          <span className="text-sm font-medium">
                            {orchestrationStepLabel(step.name)}
                          </span>
                        </div>
                        <span className="text-xs text-muted-foreground">
                          {step.progress}%
                        </span>
                      </div>
                      <ProgressBar value={step.progress} />
                      <div className="flex justify-between gap-3 text-xs text-muted-foreground">
                        <span>
                          {step.startedAt
                            ? `开始 ${formatDateTime(step.startedAt)}`
                            : "等待开始"}
                        </span>
                        <span>
                          {step.finishedAt
                            ? `结束 ${formatDateTime(step.finishedAt)}`
                            : ""}
                        </span>
                      </div>
                      {step.error ? (
                        <p className="rounded-md border border-destructive/30 bg-destructive/5 p-2 text-xs text-destructive">
                          {step.error}
                        </p>
                      ) : null}
                    </li>
                  );
                })}
              </ol>
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle className="flex items-center gap-2 text-base">
                <Users className="size-4 text-muted-foreground" />
                数据来源
              </CardTitle>
            </CardHeader>
            <CardContent className="space-y-4 text-sm">
              {customers.length === 0 ? (
                <p className="text-muted-foreground">没有可展示的客户资料。</p>
              ) : (
                <ul className="flex flex-wrap gap-1.5">
                  {customers.map((customer) => (
                    <li
                      key={customer.id}
                      className="rounded-full border bg-muted/40 px-2 py-0.5 text-xs"
                    >
                      {customer.name}
                      {customer.company ? ` · ${customer.company}` : ""}
                      <span className="text-muted-foreground">
                        {" "}
                        （{customer.visitCount} 次拜访）
                      </span>
                    </li>
                  ))}
                </ul>
              )}

              {visits.length === 0 ? (
                <p className="text-xs text-muted-foreground">
                  本次未引用拜访记录。
                </p>
              ) : (
                <ul className="space-y-2">
                  {visits.map((visit) => (
                    <li
                      key={visit.id}
                      className="rounded-md border p-2 text-xs leading-5"
                    >
                      <p className="font-medium">
                        {customerNames.get(visit.customerId) ?? "客户"} ·{" "}
                        {visit.visitedAt.slice(0, 10)}
                        {visit.result ? ` · ${visit.result}` : ""}
                      </p>
                      <p className="text-muted-foreground">
                        {truncate(visit.excerpt, 160)}
                      </p>
                    </li>
                  ))}
                </ul>
              )}

              {data.sources?.truncated ? (
                <p className="text-xs text-amber-600 dark:text-amber-400">
                  资料较多，已按长度截断部分拜访内容。
                </p>
              ) : null}
            </CardContent>
          </Card>

          {data.imageSource === "generate" ? (
            <Card>
              <CardHeader>
                <CardTitle className="flex items-center gap-2 text-base">
                  <FileText className="size-4 text-muted-foreground" />
                  生成数据卡片
                </CardTitle>
              </CardHeader>
              <CardContent className="space-y-2 text-sm">
                {data.cardPlan ? (
                  <>
                    <p className="text-xs text-muted-foreground">
                      {data.cardPlan.width}×{data.cardPlan.height} · 竖屏 · 共{" "}
                      {cardItems.length} 张
                    </p>
                    <ul className="space-y-1.5">
                      {cardItems.map((card) => (
                        <li
                          key={card.index}
                          className="flex items-center gap-2 rounded-md border px-2.5 py-1.5 text-xs"
                        >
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
                    {data.cardPlan.truncated ? (
                      <p className="text-xs text-amber-600 dark:text-amber-400">
                        客户较多，仅前几位生成客户卡；汇总卡仍统计全部客户与拜访。
                      </p>
                    ) : null}
                  </>
                ) : (
                  <p className="text-xs text-muted-foreground">
                    卡片生成中，完成后会显示清单。
                  </p>
                )}
              </CardContent>
            </Card>
          ) : null}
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
                <span className="text-muted-foreground">整体进度</span>
                <span className="font-medium">{data.progress}%</span>
              </div>
              <ProgressBar value={data.progress} />
              {data.status === "queued" || data.status === "running" ? (
                <p className="text-xs text-muted-foreground">
                  页面每 1.5 秒自动刷新，可离开页面稍后回来查看。
                </p>
              ) : null}
              {data.attempts > 0 ? (
                <p className="text-xs text-amber-600 dark:text-amber-400">
                  已自动重试 {data.attempts} 次
                </p>
              ) : null}
            </div>

            {cancelled ? (
              <div className="rounded-md border border-amber-500/30 bg-amber-500/5 p-2 text-xs text-amber-700 dark:text-amber-400">
                任务已取消，可点击上方“重试任务”重新生成。
              </div>
            ) : data.error ? (
              <div className="rounded-md border border-destructive/30 bg-destructive/5 p-2 text-xs text-destructive">
                {data.error}
              </div>
            ) : null}

            <dl className="space-y-2 text-xs">
              <div className="flex justify-between gap-3">
                <dt className="text-muted-foreground">编排 ID</dt>
                <dd className="flex items-center gap-1 truncate font-mono">
                  {data.id}
                  <CopyButton value={data.id} />
                </dd>
              </div>
              <div className="flex justify-between gap-3">
                <dt className="text-muted-foreground">父任务 ID</dt>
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
                <dt className="text-muted-foreground">画面来源</dt>
                <dd>
                  {data.imageSource === "generate"
                    ? "生成数据卡片"
                    : "素材库/上传图片"}
                </dd>
              </div>
              <div className="flex justify-between gap-3">
                <dt className="text-muted-foreground">
                  {data.imageSource === "generate" ? "卡片数量" : "图片数量"}
                </dt>
                <dd>
                  {data.imageSource === "generate"
                    ? `${cardItems.length} 张`
                    : (data.imageMaterialIds?.length ?? 0)}
                </dd>
              </div>
              <div className="flex justify-between gap-3">
                <dt className="text-muted-foreground">配音</dt>
                <dd>{data.audioMaterialId ? "有" : "无"}</dd>
              </div>
            </dl>
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
