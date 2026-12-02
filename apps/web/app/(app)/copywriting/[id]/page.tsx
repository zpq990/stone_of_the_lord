"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { ArrowLeft, ExternalLink } from "lucide-react";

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

          <Card>
            <CardHeader>
              <CardTitle className="text-base">引用</CardTitle>
            </CardHeader>
            <CardContent>
              {citations.length === 0 ? (
                <p className="text-sm text-muted-foreground">暂无</p>
              ) : (
                <ul className="space-y-2">
                  {citations.map((citation, index) => {
                    const url = citation.url || "#";
                    return (
                      <li key={`${url}-${index}`}>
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
