"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { ArrowLeft, ExternalLink } from "lucide-react";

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
}

interface Source extends Citation {
  snippet?: string;
}

function LinkList({ items }: { items: Citation[] }) {
  if (items.length === 0) {
    return <p className="text-sm text-muted-foreground">暂无</p>;
  }
  return (
    <ul className="space-y-2">
      {items.map((item, index) => {
        const url = item.url || "#";
        const title = item.title || url;
        return (
          <li key={`${url}-${index}`}>
            <a
              href={url}
              target="_blank"
              rel="noreferrer"
              className="inline-flex items-start gap-1.5 text-sm text-primary hover:underline"
            >
              <ExternalLink className="mt-0.5 size-3.5 shrink-0" />
              <span className="break-all">{title}</span>
            </a>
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
  const sources = (data.sources ?? []) as Source[];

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
          <Card>
            <CardHeader>
              <CardTitle className="text-base">引用</CardTitle>
            </CardHeader>
            <CardContent>
              <LinkList items={citations} />
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle className="text-base">来源</CardTitle>
            </CardHeader>
            <CardContent>
              {sources.length === 0 ? (
                <p className="text-sm text-muted-foreground">暂无</p>
              ) : (
                <ul className="space-y-3">
                  {sources.map((source, index) => {
                    const url = source.url || "#";
                    return (
                      <li key={`${url}-${index}`} className="space-y-1">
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
