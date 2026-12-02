"use client";

import Link from "next/link";
import { useState, type FormEvent } from "react";
import { Search } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { ErrorState } from "@/components/common/error-state";
import { LoadMore } from "@/components/common/load-more";
import { useCopywritingInfinite } from "@/lib/api/queries";
import { formatDateTime } from "@/lib/format";

export function CopywritingHistory() {
  const [qInput, setQInput] = useState("");
  const [q, setQ] = useState("");
  const query = useCopywritingInfinite({ q, limit: 10 });
  const items = query.data?.pages.flatMap((page) => page.items) ?? [];

  function onSearch(event: FormEvent) {
    event.preventDefault();
    setQ(qInput.trim());
  }

  return (
    <Card>
      <CardHeader className="space-y-3">
        <CardTitle className="text-base">历史文案</CardTitle>
        <form className="flex gap-2" onSubmit={onSearch}>
          <Input
            value={qInput}
            onChange={(event) => setQInput(event.target.value)}
            placeholder="搜索目的 / 风格 / 受众"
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
              <Skeleton key={key} className="h-16 w-full" />
            ))}
          </div>
        ) : null}

        {query.error ? (
          <ErrorState error={query.error} onRetry={() => query.refetch()} />
        ) : null}

        {!query.isPending && !query.error && items.length === 0 ? (
          <p className="py-6 text-center text-sm text-muted-foreground">
            {q ? "没有匹配的文案。" : "还没有生成过文案。"}
          </p>
        ) : null}

        <ul className="divide-y">
          {items.map((item) => (
            <li key={item.id}>
              <Link
                href={`/copywriting/${item.id}`}
                className="-mx-2 block rounded-md px-2 py-2.5 hover:bg-muted"
              >
                <p className="line-clamp-1 text-sm font-medium">
                  {item.purpose}
                </p>
                <p className="mt-0.5 text-xs text-muted-foreground">
                  {[item.style, item.audience].filter(Boolean).join(" · ") ||
                    "未指定风格/受众"}
                  {" · "}
                  {formatDateTime(item.createdAt)}
                </p>
                {(item.platforms ?? []).length > 0 ? (
                  <div className="mt-1 flex flex-wrap gap-1">
                    {(item.platforms ?? []).slice(0, 3).map((platform, index) => (
                      <Badge key={`${item.id}-${index}`} variant="outline">
                        {String(platform)}
                      </Badge>
                    ))}
                  </div>
                ) : null}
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
