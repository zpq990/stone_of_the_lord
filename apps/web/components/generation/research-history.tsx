"use client";

import Link from "next/link";
import { useState, type FormEvent } from "react";
import { Search } from "lucide-react";

import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { ErrorState } from "@/components/common/error-state";
import { LoadMore } from "@/components/common/load-more";
import { useResearchInfinite } from "@/lib/api/queries";
import { formatDateTime, stripMarkdownPrefix, truncate } from "@/lib/format";

export function ResearchHistory() {
  const [qInput, setQInput] = useState("");
  const [q, setQ] = useState("");
  const query = useResearchInfinite({ q, limit: 10 });
  const items = query.data?.pages.flatMap((page) => page.items) ?? [];

  function onSearch(event: FormEvent) {
    event.preventDefault();
    setQ(qInput.trim());
  }

  return (
    <Card>
      <CardHeader className="space-y-3">
        <CardTitle className="text-base">历史报告</CardTitle>
        <form className="flex gap-2" onSubmit={onSearch}>
          <Input
            value={qInput}
            onChange={(event) => setQInput(event.target.value)}
            placeholder="搜索标题 / 主题"
          />
          <Button type="submit" variant="outline" size="icon" aria-label="搜索">
            <Search className="size-4" />
          </Button>
        </form>
      </CardHeader>
      <CardContent className="space-y-3">
        {query.isPending ? (
          <div className="space-y-2">
            {[0, 1, 2].map((key) => (
              <Skeleton key={key} className="h-14 w-full" />
            ))}
          </div>
        ) : null}

        {query.error ? (
          <ErrorState error={query.error} onRetry={() => query.refetch()} />
        ) : null}

        {!query.isPending && !query.error && items.length === 0 ? (
          <p className="py-6 text-center text-sm text-muted-foreground">
            {q ? "没有匹配的报告。" : "还没有生成过调研报告。"}
          </p>
        ) : null}

        <ul className="divide-y">
          {items.map((report) => (
            <li key={report.id}>
              <Link
                href={`/research/${report.id}`}
                className="-mx-2 block rounded-md px-2 py-2.5 hover:bg-muted"
              >
                <p className="line-clamp-2 text-sm font-medium">
                  {report.title}
                </p>
                <p className="mt-0.5 text-xs text-muted-foreground">
                  {formatDateTime(report.createdAt)}
                  {report.summary
                    ? ` · ${truncate(stripMarkdownPrefix(report.summary), 40)}`
                    : ""}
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
