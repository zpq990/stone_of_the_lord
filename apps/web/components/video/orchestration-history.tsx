"use client";

import Link from "next/link";
import { useState, type FormEvent } from "react";
import { Search } from "lucide-react";

import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { ErrorState } from "@/components/common/error-state";
import { LoadMore } from "@/components/common/load-more";
import { VideoStatusBadge } from "@/components/video/video-status-badge";
import { useOrchestrationRunsInfinite } from "@/lib/api/queries";
import { formatDateTime, truncate } from "@/lib/format";

const ALL = "__all__";

export function OrchestrationHistory() {
  const [qInput, setQInput] = useState("");
  const [q, setQ] = useState("");
  const [status, setStatus] = useState("");
  const query = useOrchestrationRunsInfinite({ q, status, limit: 10 });
  const items = query.data?.pages.flatMap((page) => page.items) ?? [];

  function onSearch(event: FormEvent) {
    event.preventDefault();
    setQ(qInput.trim());
  }

  return (
    <Card>
      <CardHeader className="space-y-3">
        <CardTitle className="text-base">编排历史</CardTitle>
        <form className="flex gap-2" onSubmit={onSearch}>
          <Input
            value={qInput}
            onChange={(event) => setQInput(event.target.value)}
            placeholder="搜索主题"
          />
          <Button type="submit" variant="outline" size="icon" aria-label="搜索">
            <Search className="size-4" />
          </Button>
        </form>
        <Select
          value={status || ALL}
          onValueChange={(value) => setStatus(value === ALL ? "" : value)}
        >
          <SelectTrigger className="w-full">
            <SelectValue placeholder="全部状态" />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value={ALL}>全部状态</SelectItem>
            <SelectItem value="queued">排队中</SelectItem>
            <SelectItem value="running">生成中</SelectItem>
            <SelectItem value="completed">已完成</SelectItem>
            <SelectItem value="failed">失败</SelectItem>
          </SelectContent>
        </Select>
      </CardHeader>
      <CardContent className="space-y-3">
        {query.isPending ? (
          <div className="space-y-2">
            {[0, 1, 2].map((key) => (
              <Skeleton key={key} className="h-16 w-full" />
            ))}
          </div>
        ) : null}

        {query.error ? (
          <ErrorState error={query.error} onRetry={() => query.refetch()} />
        ) : null}

        {!query.isPending && !query.error && items.length === 0 ? (
          <p className="py-6 text-center text-sm text-muted-foreground">
            {q ? "没有匹配的编排任务。" : "还没有创建过编排任务。"}
          </p>
        ) : null}

        <ul className="divide-y">
          {items.map((run) => (
            <li key={run.id}>
              <Link
                href={`/video/runs/${run.id}`}
                className="-mx-2 block rounded-md px-2 py-2.5 hover:bg-muted"
              >
                <div className="flex items-center justify-between gap-2">
                  <p className="line-clamp-2 text-sm font-medium">
                    {truncate(run.brief, 60)}
                  </p>
                  <VideoStatusBadge status={run.status} />
                </div>
                <p className="mt-0.5 text-xs text-muted-foreground">
                  {formatDateTime(run.createdAt)}
                  {run.status === "running" ? ` · ${run.progress}%` : ""}
                  {run.error ? ` · ${run.error}` : ""}
                </p>
              </Link>
            </li>
          ))}
        </ul>

        <LoadMore
          hasNextPage={Boolean(query.hasNextPage)}
          loading={query.isFetchingNextPage}
          onClick={() => {
            void query.fetchNextPage();
          }}
        />
      </CardContent>
    </Card>
  );
}
