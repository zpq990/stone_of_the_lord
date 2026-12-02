"use client";

import Link from "next/link";
import { useState } from "react";
import { CalendarClock, Plus } from "lucide-react";

import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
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
import { VisitStatusBadge } from "@/components/common/status-badge";
import { CustomerSelect } from "@/components/sales/customer-select";
import { VisitFormDialog } from "@/components/sales/visit-form";
import {
  useCustomerNames,
  useVisitsInfinite,
} from "@/lib/api/queries";
import { formatDateTime, toIsoFromInput, truncate } from "@/lib/format";

export default function VisitsPage() {
  const [createOpen, setCreateOpen] = useState(false);
  const [customerId, setCustomerId] = useState("");
  const [status, setStatus] = useState("all");
  const [fromDate, setFromDate] = useState("");
  const [toDate, setToDate] = useState("");

  const plannedFrom = fromDate
    ? toIsoFromInput(`${fromDate}T00:00:00`)
    : undefined;
  const plannedTo = toDate ? toIsoFromInput(`${toDate}T23:59:59`) : undefined;

  const query = useVisitsInfinite({
    customerId: customerId || undefined,
    status: status === "all" ? undefined : status,
    plannedFrom,
    plannedTo,
    limit: 20,
  });
  const items = query.data?.pages.flatMap((page) => page.items) ?? [];
  const customers = useCustomerNames(items.map((visit) => visit.customerId));

  function resetFilters() {
    setCustomerId("");
    setStatus("all");
    setFromDate("");
    setToDate("");
  }

  return (
    <div className="space-y-4">
      <PageHeader
        title="拜访计划"
        description="按客户、状态与时间筛选拜访计划；在详情页更新为已拜访或已取消。"
        actions={
          <Button onClick={() => setCreateOpen(true)}>
            <Plus className="size-4" />
            新建计划
          </Button>
        }
      />

      <Card>
        <CardContent className="grid gap-2 p-4 sm:grid-cols-2 lg:flex lg:flex-wrap lg:items-center">
          <div className="w-full lg:w-56">
            <CustomerSelect
              value={customerId}
              onChange={setCustomerId}
              allowEmpty
              placeholder="全部客户"
            />
          </div>
          <Select value={status} onValueChange={setStatus}>
            <SelectTrigger className="w-full lg:w-36">
              <SelectValue placeholder="状态" />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="all">全部状态</SelectItem>
              <SelectItem value="planned">计划中</SelectItem>
              <SelectItem value="visited">已拜访</SelectItem>
              <SelectItem value="cancelled">已取消</SelectItem>
            </SelectContent>
          </Select>
          <Input
            type="date"
            value={fromDate}
            onChange={(event) => setFromDate(event.target.value)}
            className="w-full lg:w-40"
            aria-label="计划开始日期"
          />
          <Input
            type="date"
            value={toDate}
            onChange={(event) => setToDate(event.target.value)}
            className="w-full lg:w-40"
            aria-label="计划结束日期"
          />
          <Button type="button" variant="ghost" onClick={resetFilters}>
            重置
          </Button>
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
                icon={CalendarClock}
                title="还没有拜访计划"
                description="为已创建的客户安排一次拜访。"
                action={
                  <Button onClick={() => setCreateOpen(true)}>
                    <Plus className="size-4" />
                    新建计划
                  </Button>
                }
              />
            </div>
          ) : null}

          {items.length > 0 ? (
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>客户</TableHead>
                  <TableHead>计划时间</TableHead>
                  <TableHead>地点 / 目的</TableHead>
                  <TableHead>状态</TableHead>
                  <TableHead className="text-right">操作</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {items.map((visit) => {
                  const customer = customers.data?.[visit.customerId];
                  return (
                    <TableRow key={visit.id}>
                      <TableCell>
                        <Link
                          href={`/sales/cards/${visit.customerId}`}
                          className="font-medium hover:underline"
                        >
                          {customer?.name ?? "未知客户"}
                        </Link>
                        {customer?.company ? (
                          <p className="text-xs text-muted-foreground">
                            {customer.company}
                          </p>
                        ) : null}
                      </TableCell>
                      <TableCell className="text-sm text-muted-foreground">
                        {formatDateTime(visit.plannedAt)}
                      </TableCell>
                      <TableCell className="max-w-xs text-sm text-muted-foreground">
                        <p>{visit.location || "—"}</p>
                        <p className="truncate">
                          {visit.purpose ? truncate(visit.purpose, 48) : ""}
                        </p>
                      </TableCell>
                      <TableCell>
                        <VisitStatusBadge status={visit.status} />
                      </TableCell>
                      <TableCell className="text-right">
                        <Button asChild variant="ghost" size="sm">
                          <Link href={`/sales/visits/${visit.id}`}>查看</Link>
                        </Button>
                      </TableCell>
                    </TableRow>
                  );
                })}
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

      <VisitFormDialog open={createOpen} onOpenChange={setCreateOpen} />
    </div>
  );
}
