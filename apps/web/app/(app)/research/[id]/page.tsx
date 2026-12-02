"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { ArrowLeft, ExternalLink, History } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { ErrorState } from "@/components/common/error-state";
import { Markdown } from "@/components/common/markdown";
import { PageHeader } from "@/components/common/page-header";
import { useResearchReport } from "@/lib/api/queries";
import { formatDateTime } from "@/lib/format";

interface Citation {
  title?: string;
  url?: string;
  snippet?: string;
  source?: string;
  entity?: string;
}

function isExternal(url: string): boolean {
  return url.startsWith("http://") || url.startsWith("https://");
}

function cleanSnippet(value?: string): string {
  if (!value) return "";
  return value.replace(/^#{1,6}\s*/, "").replace(/\*\*/g, "").trim();
}

function LinkList({ items }: { items: Citation[] }) {
  if (items.length === 0) {
    return <p className="text-sm text-muted-foreground">暂无</p>;
  }
  return (
    <ul className="space-y-2">
      {items.map((item, index) => {
        const url = item.url || "";
        const title = item.title || url || "未命名来源";
        return (
          <li key={`${url}-${index}`}>
            {isExternal(url) ? (
              <a
                href={url}
                target="_blank"
                rel="noreferrer"
                className="inline-flex items-start gap-1.5 text-sm text-primary hover:underline"
              >
                <ExternalLink className="mt-0.5 size-3.5 shrink-0" />
                <span className="break-all">{title}</span>
              </a>
            ) : (
              <span className="text-sm">{title}</span>
            )}
          </li>
        );
      })}
    </ul>
  );
}

function HistoryList({ items }: { items: Citation[] }) {
  return (
    <ul className="space-y-3">
      {items.map((item, index) => {
        const url = item.url || "";
        const title = item.title || url || "历史内容";
        const label = (
          <>
            <Badge variant="outline" className="shrink-0">
              历史
            </Badge>
            <span className="break-all">{title}</span>
          </>
        );
        return (
          <li key={`${url}-${index}`} className="space-y-1">
            {url.startsWith("/") ? (
              <Link
                href={url}
                className="inline-flex items-start gap-1.5 text-sm text-primary hover:underline"
              >
                {label}
              </Link>
            ) : isExternal(url) ? (
              <a
                href={url}
                target="_blank"
                rel="noreferrer"
                className="inline-flex items-start gap-1.5 text-sm text-primary hover:underline"
              >
                <ExternalLink className="mt-0.5 size-3.5 shrink-0" />
                {label}
              </a>
            ) : (
              <span className="inline-flex items-start gap-1.5 text-sm">{label}</span>
            )}
            {item.snippet ? (
              <p className="line-clamp-2 text-xs text-muted-foreground">
                {cleanSnippet(item.snippet)}
              </p>
            ) : null}
          </li>
        );
      })}
    </ul>
  );
}

export default function ResearchDetailPage() {
  const params = useParams<{ id: string }>();
  const report = useResearchReport(params.id);

  if (report.isPending) {
    return (
      <div className="space-y-4">
        <Skeleton className="h-8 w-48" />
        <Skeleton className="h-96 w-full" />
      </div>
    );
  }

  if (report.error || !report.data) {
    return (
      <div className="space-y-4">
        <Button asChild variant="ghost" size="sm">
          <Link href="/research">
            <ArrowLeft className="size-4" />
            返回调研
          </Link>
        </Button>
        <ErrorState
          error={report.error ?? new Error("报告不存在")}
          onRetry={() => report.refetch()}
        />
      </div>
    );
  }

  const data = report.data;
  const citations = (data.citations ?? []) as Citation[];
  const sources = (data.sources ?? []) as Citation[];
  const historyItems = Array.from(
    new Map(
      [...sources, ...citations]
        .filter((item) => item.source === "history" && item.url)
        .map((item) => [item.url as string, item]),
    ).values(),
  );
  const webCitations = citations.filter((item) => item.source !== "history");
  const webSources = sources.filter((item) => item.source !== "history");

  return (
    <div className="space-y-4">
      <div>
        <Button asChild variant="ghost" size="sm" className="-ml-2 mb-2">
          <Link href="/research">
            <ArrowLeft className="size-4" />
            返回调研
          </Link>
        </Button>
        <PageHeader
          title={data.title}
          description={`主题：${data.topic || "—"} · ${formatDateTime(data.createdAt)}`}
        />
      </div>

      <div className="grid items-start gap-4 xl:grid-cols-[1.6fr_1fr]">
        <Card>
          <CardHeader>
            <CardTitle className="text-base">报告正文</CardTitle>
          </CardHeader>
          <CardContent className="space-y-4">
            <Markdown>{data.contentMd || "（无内容）"}</Markdown>
          </CardContent>
        </Card>

        <div className="space-y-4">
          {historyItems.length > 0 ? (
            <Card>
              <CardHeader>
                <CardTitle className="flex items-center gap-2 text-base">
                  <History className="size-4 text-muted-foreground" />
                  历史参考
                </CardTitle>
              </CardHeader>
              <CardContent>
                <HistoryList items={historyItems} />
              </CardContent>
            </Card>
          ) : null}

          <Card>
            <CardHeader>
              <CardTitle className="text-base">引用</CardTitle>
            </CardHeader>
            <CardContent>
              <LinkList items={webCitations} />
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle className="text-base">来源</CardTitle>
            </CardHeader>
            <CardContent>
              {webSources.length === 0 ? (
                <p className="text-sm text-muted-foreground">暂无</p>
              ) : (
                <ul className="space-y-3">
                  {webSources.map((source, index) => {
                    const url = source.url || "";
                    return (
                      <li key={`${url}-${index}`} className="space-y-1">
                        {isExternal(url) ? (
                          <a
                            href={url}
                            target="_blank"
                            rel="noreferrer"
                            className="inline-flex items-start gap-1.5 text-sm text-primary hover:underline"
                          >
                            <ExternalLink className="mt-0.5 size-3.5 shrink-0" />
                            <span className="break-all">
                              {source.title || url}
                            </span>
                          </a>
                        ) : (
                          <span className="text-sm">
                            {source.title || url || "未命名来源"}
                          </span>
                        )}
                        {source.snippet ? (
                          <p className="line-clamp-2 text-xs text-muted-foreground">
                            {source.snippet}
                          </p>
                        ) : null}
                      </li>
                    );
                  })}
                </ul>
              )}
            </CardContent>
          </Card>
        </div>
      </div>
    </div>
  );
}
