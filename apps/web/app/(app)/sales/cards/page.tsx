"use client";

import Link from "next/link";
import { useState } from "react";
import { Plus, Search, Users } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
} from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { EmptyState } from "@/components/common/empty-state";
import { ErrorState } from "@/components/common/error-state";
import { LoadMore } from "@/components/common/load-more";
import { PageHeader } from "@/components/common/page-header";
import { SourceBadge } from "@/components/common/status-badge";
import { CardFormDialog } from "@/components/sales/card-form";
import { useCardsInfinite } from "@/lib/api/queries";
import { formatDateTime } from "@/lib/format";

export default function CardsPage() {
  const [createOpen, setCreateOpen] = useState(false);
  const [qInput, setQInput] = useState("");
  const [tagInput, setTagInput] = useState("");
  const [q, setQ] = useState("");
  const [tag, setTag] = useState("");

  const query = useCardsInfinite({ q, tag, limit: 20 });
  const items = query.data?.pages.flatMap((page) => page.items) ?? [];

  function applyFilters(event: React.FormEvent) {
    event.preventDefault();
    setQ(qInput.trim());
    setTag(tagInput.trim());
  }

  function resetFilters() {
    setQInput("");
    setTagInput("");
    setQ("");
    setTag("");
  }

  return (
    <div className="space-y-4">
      <PageHeader
        title="客户名片"
        description="维护客户基础信息、标签与联系方式；编辑时使用版本号避免覆盖他人修改。"
        actions={
          <Button onClick={() => setCreateOpen(true)}>
            <Plus className="size-4" />
            新建名片
          </Button>
        }
      />

      <Card>
        <CardContent className="p-4">
          <form className="flex flex-wrap items-center gap-2" onSubmit={applyFilters}>
            <Input
              value={qInput}
              onChange={(event) => setQInput(event.target.value)}
              placeholder="搜索姓名 / 公司 / 职位 / 电话"
              className="w-full sm:w-72"
            />
            <Input
              value={tagInput}
              onChange={(event) => setTagInput(event.target.value)}
              placeholder="标签，例如 VIP"
              className="w-full sm:w-40"
            />
            <Button type="submit" variant="secondary">
              <Search className="size-4" />
              筛选
            </Button>
            <Button type="button" variant="ghost" onClick={resetFilters}>
              重置
            </Button>
          </form>
        </CardContent>
      </Card>

      <Card>
        <CardContent className="p-0">
          {query.isPending ? (
            <div className="space-y-2 p-4">
              {[0, 1, 2, 3].map((key) => (
                <Skeleton key={key} className="h-12 w-full" />
              ))}
            </div>
          ) : null}

          {query.error ? (
            <div className="p-4">
              <ErrorState error={query.error} onRetry={() => query.refetch()} />
            </div>
          ) : null}

          {!query.isPending && !query.error && items.length === 0 ? (
            <div className="p-4">
              <EmptyState
                icon={Users}
                title={q || tag ? "没有匹配的客户" : "还没有客户名片"}
                description={
                  q || tag
                    ? "换个关键词或清除筛选条件后再试。"
                    : "创建第一张客户名片，开始维护拜访计划与记录。"
                }
                action={
                  q || tag ? (
                    <Button variant="outline" onClick={resetFilters}>
                      清除筛选
                    </Button>
                  ) : (
                    <Button onClick={() => setCreateOpen(true)}>
                      <Plus className="size-4" />
                      新建名片
                    </Button>
                  )
                }
              />
            </div>
          ) : null}

          {items.length > 0 ? (
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>客户</TableHead>
                  <TableHead>职位</TableHead>
                  <TableHead>联系方式</TableHead>
                  <TableHead>标签</TableHead>
                  <TableHead>更新时间</TableHead>
                  <TableHead className="text-right">操作</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {items.map((card) => (
                  <TableRow key={card.id}>
                    <TableCell>
                      <Link
                        href={`/sales/cards/${card.id}`}
                        className="font-medium hover:underline"
                      >
                        {card.name}
                      </Link>
                      <div className="mt-0.5 flex items-center gap-2 text-xs text-muted-foreground">
                        <span>{card.company || "未填写公司"}</span>
                        <SourceBadge source={card.source} />
                      </div>
                    </TableCell>
                    <TableCell className="text-sm text-muted-foreground">
                      {card.title || "—"}
                    </TableCell>
                    <TableCell className="text-sm text-muted-foreground">
                      {card.phone || card.wechat || card.email || "—"}
                    </TableCell>
                    <TableCell>
                      <div className="flex flex-wrap gap-1">
                        {(card.tags ?? []).length === 0 ? (
                          <span className="text-xs text-muted-foreground">—</span>
                        ) : (
                          (card.tags ?? []).map((item) => (
                            <Badge key={item} variant="outline">
                              {item}
                            </Badge>
                          ))
                        )}
                      </div>
                    </TableCell>
                    <TableCell className="text-sm text-muted-foreground">
                      {formatDateTime(card.updatedAt)}
                    </TableCell>
                    <TableCell className="text-right">
                      <Button asChild variant="ghost" size="sm">
                        <Link href={`/sales/cards/${card.id}`}>查看</Link>
                      </Button>
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          ) : null}
        </CardContent>
      </Card>

      <LoadMore
        hasNextPage={Boolean(query.hasNextPage)}
        loading={query.isFetchingNextPage}
        onClick={() => {
          void query.fetchNextPage();
        }}
      />

      <CardFormDialog open={createOpen} onOpenChange={setCreateOpen} />
    </div>
  );
}
