"use client";

import Link from "next/link";
import type { ReactNode } from "react";
import {
  ArrowRight,
  Clapperboard,
  FilePenLine,
  Search,
  type LucideIcon,
} from "lucide-react";

import {
  Card,
  CardContent,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { ErrorState } from "@/components/common/error-state";
import {
  useRecentCopywriting,
  useRecentResearch,
  useRecentVideoJobs,
} from "@/lib/api/queries";
import { formatDateTime, truncate, videoStatusLabel } from "@/lib/format";

function ContentCard({
  title,
  icon: Icon,
  href,
  hasMore,
  isPending,
  error,
  onRetry,
  empty,
  children,
}: {
  title: string;
  icon: LucideIcon;
  href: string;
  hasMore?: boolean;
  isPending: boolean;
  error: unknown;
  onRetry: () => void;
  empty: string;
  children: ReactNode;
}) {
  return (
    <Card className="flex flex-col">
      <CardHeader className="flex-row items-center justify-between space-y-0 pb-3">
        <CardTitle className="flex items-center gap-2 text-sm">
          <Icon className="size-4 text-muted-foreground" />
          {title}
        </CardTitle>
        <Link
          href={href}
          className="inline-flex items-center gap-1 text-xs text-muted-foreground hover:text-foreground"
        >
          查看全部
          <ArrowRight className="size-3" />
        </Link>
      </CardHeader>
      <CardContent className="flex-1">
        {isPending ? <Skeleton className="h-16 w-full" /> : null}
        {error ? <ErrorState error={error} onRetry={onRetry} /> : null}
        {!isPending && !error && !children ? (
          <p className="py-4 text-sm text-muted-foreground">{empty}</p>
        ) : null}
        {children}
        {hasMore ? (
          <p className="pt-2 text-[11px] text-muted-foreground">还有更多</p>
        ) : null}
      </CardContent>
    </Card>
  );
}

export function RecentGenerations() {
  const research = useRecentResearch();
  const copywriting = useRecentCopywriting();
  const video = useRecentVideoJobs();

  const researchItems = research.data?.items ?? [];
  const copywritingItems = copywriting.data?.items ?? [];
  const videoItems = video.data?.items ?? [];

  return (
    <div className="grid gap-4 xl:grid-cols-3">
      <ContentCard
        title="最近调研"
        icon={Search}
        href="/research"
        hasMore={research.data?.hasMore}
        isPending={research.isPending}
        error={research.error}
        onRetry={() => research.refetch()}
        empty="还没有生成过调研报告。"
      >
        {researchItems.length > 0 ? (
          <ul className="divide-y">
            {researchItems.map((report) => (
              <li key={report.id}>
                <Link
                  href={`/research/${report.id}`}
                  className="-mx-2 flex items-center justify-between gap-3 rounded-md px-2 py-2 hover:bg-muted"
                >
                  <p className="line-clamp-1 text-sm font-medium">
                    {report.title}
                  </p>
                  <span className="shrink-0 text-[11px] text-muted-foreground">
                    {formatDateTime(report.createdAt)}
                  </span>
                </Link>
              </li>
            ))}
          </ul>
        ) : null}
      </ContentCard>

      <ContentCard
        title="最近文案"
        icon={FilePenLine}
        href="/copywriting"
        hasMore={copywriting.data?.hasMore}
        isPending={copywriting.isPending}
        error={copywriting.error}
        onRetry={() => copywriting.refetch()}
        empty="还没有生成过文案。"
      >
        {copywritingItems.length > 0 ? (
          <ul className="divide-y">
            {copywritingItems.map((item) => (
              <li key={item.id}>
                <Link
                  href={`/copywriting/${item.id}`}
                  className="-mx-2 flex items-center justify-between gap-3 rounded-md px-2 py-2 hover:bg-muted"
                >
                  <div className="min-w-0">
                    <p className="line-clamp-1 text-sm font-medium">
                      {item.purpose}
                    </p>
                    <p className="truncate text-xs text-muted-foreground">
                      {[item.style, item.audience].filter(Boolean).join(" · ") ||
                        "未指定风格/受众"}
                    </p>
                  </div>
                  <span className="shrink-0 text-[11px] text-muted-foreground">
                    {formatDateTime(item.createdAt)}
                  </span>
                </Link>
              </li>
            ))}
          </ul>
        ) : null}
      </ContentCard>

      <ContentCard
        title="最近视频"
        icon={Clapperboard}
        href="/video"
        hasMore={video.data?.hasMore}
        isPending={video.isPending}
        error={video.error}
        onRetry={() => video.refetch()}
        empty="还没有创建过视频任务。"
      >
        {videoItems.length > 0 ? (
          <ul className="divide-y">
            {videoItems.map((job) => (
              <li key={job.id}>
                <Link
                  href={`/video/${job.id}`}
                  className="-mx-2 flex items-center justify-between gap-3 rounded-md px-2 py-2 hover:bg-muted"
                >
                  <div className="min-w-0">
                    <p className="line-clamp-1 text-sm font-medium">
                      {truncate(job.brief, 40)}
                    </p>
                    <p className="text-xs text-muted-foreground">
                      {videoStatusLabel(job.status)}
                      {job.status === "running" ? ` · ${job.progress}%` : ""}
                    </p>
                  </div>
                  <span className="shrink-0 text-[11px] text-muted-foreground">
                    {formatDateTime(job.createdAt)}
                  </span>
                </Link>
              </li>
            ))}
          </ul>
        ) : null}
      </ContentCard>
    </div>
  );
}
