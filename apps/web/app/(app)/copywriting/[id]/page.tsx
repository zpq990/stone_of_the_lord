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
import { useCopywritingDetail } from "@/lib/api/queries";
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

export default function CopywritingDetailPage() {
  const params = useParams<{ id: string }>();
  const item = useCopywritingDetail(params.id);

  if (item.isPending) {
    return (
      <div className="space-y-4">
        <Skeleton className="h-8 w-48" />
        <Skeleton className="h-96 w-full" />
      </div>
    );
  }

  if (item.error || !item.data) {
    return (
      <div className="space-y-4">
        <Button asChild variant="ghost" size="sm">
          <Link href="/copywriting">
            <ArrowLeft className="size-4" />
            返回文案
          </Link>
        </Button>
        <ErrorState
          error={item.error ?? new Error("文案不存在")}
          onRetry={() => item.refetch()}
        />
      </div>
    );
  }

  const data = item.data;
  const citations = (data.citations ?? []) as Citation[];
  const platforms = (data.platforms ?? []).map(String);
  const historyItems = citations.filter(
    (citation) => citation.source === "history" && citation.url,
  );
  const webCitations = citations.filter(
    (citation) => citation.source !== "history",
  );

  return (
    <div className="space-y-4">
      <div>
        <Button asChild variant="ghost" size="sm" className="-ml-2 mb-2">
          <Link href="/copywriting">
            <ArrowLeft className="size-4" />
            返回文案
          </Link>
        </Button>
        <PageHeader
          title={data.purpose}
          description={[
            data.style ? `风格：${data.style}` : null,
            data.audience ? `受众：${data.audience}` : null,
            formatDateTime(data.createdAt),
          ]
            .filter(Boolean)
            .join(" · ")}
        />
      </div>

      <div className="grid items-start gap-4 xl:grid-cols-[1.6fr_1fr]">
        <Card>
          <CardHeader>
            <CardTitle className="text-base">文案正文</CardTitle>
          </CardHeader>
          <CardContent>
            <Markdown>{data.contentMd || "（无内容）"}</Markdown>
          </CardContent>
        </Card>

        <div className="space-y-4">
          <Card>
            <CardHeader>
              <CardTitle className="text-base">投放平台</CardTitle>
            </CardHeader>
            <CardContent>
              {platforms.length === 0 ? (
                <p className="text-sm text-muted-foreground">未指定</p>
              ) : (
                <div className="flex flex-wrap gap-1">
                  {platforms.map((platform) => (
                    <Badge key={platform} variant="outline">
                      {platform}
                    </Badge>
                  ))}
                </div>
              )}
            </CardContent>
          </Card>

          {historyItems.length > 0 ? (
            <Card>
              <CardHeader>
                <CardTitle className="flex items-center gap-2 text-base">
                  <History className="size-4 text-muted-foreground" />
                  历史参考
                </CardTitle>
              </CardHeader>
              <CardContent>
                <ul className="space-y-3">
                  {historyItems.map((citation, index) => {
                    const url = citation.url || "";
                    const title = citation.title || url || "历史内容";
                    return (
                      <li key={`${url}-${index}`} className="space-y-1">
                        {url.startsWith("/") ? (
                          <Link
                            href={url}
                            className="inline-flex items-start gap-1.5 text-sm text-primary hover:underline"
                          >
                            <Badge variant="outline" className="shrink-0">
                              历史
                            </Badge>
                            <span className="break-all">{title}</span>
                          </Link>
                        ) : isExternal(url) ? (
                          <a
                            href={url}
                            target="_blank"
                            rel="noreferrer"
                            className="inline-flex items-start gap-1.5 text-sm text-primary hover:underline"
                          >
                            <Badge variant="outline" className="shrink-0">
                              历史
                            </Badge>
                            <span className="break-all">{title}</span>
                          </a>
                        ) : (
                          <span className="text-sm">{title}</span>
                        )}
                        {citation.snippet ? (
                          <p className="line-clamp-2 text-xs text-muted-foreground">
                            {cleanSnippet(citation.snippet)}
                          </p>
                        ) : null}
                      </li>
                    );
                  })}
                </ul>
              </CardContent>
            </Card>
          ) : null}

          <Card>
            <CardHeader>
              <CardTitle className="text-base">引用</CardTitle>
            </CardHeader>
            <CardContent>
              {webCitations.length === 0 ? (
                <p className="text-sm text-muted-foreground">暂无</p>
              ) : (
                <ul className="space-y-2">
                  {webCitations.map((citation, index) => {
                    const url = citation.url || "";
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
                            <span className="break-all">
                              {citation.title || url}
                            </span>
                          </a>
                        ) : (
                          <span className="text-sm">
                            {citation.title || url || "未命名来源"}
                          </span>
                        )}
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
