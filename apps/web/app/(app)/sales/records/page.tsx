"use client";

import Link from "next/link";
import { useState } from "react";
import { NotebookPen, Plus } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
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
import { CustomerSelect } from "@/components/sales/customer-select";
import { RecordFormDialog } from "@/components/sales/record-form";
import {
  useCustomerNames,
  useRecordsInfinite,
} from "@/lib/api/queries";
import { formatDateTime, toIsoFromInput, truncate } from "@/lib/format";

export default function RecordsPage() {
  const [createOpen, setCreateOpen] = useState(false);
  const [customerId, setCustomerId] = useState("");
  const [fromDate, setFromDate] = useState("");
  const [toDate, setToDate] = useState("");

  const visitedFrom = fromDate
    ? toIsoFromInput(`${fromDate}T00:00:00`)
    : undefined;
  const visitedTo = toDate ? toIsoFromInput(`${toDate}T23:59:59`) : undefined;

  const query = useRecordsInfinite({
    customerId: customerId || undefined,
    visitedFrom,
    visitedTo,
    limit: 20,
  });
  const items = query.data?.pages.flatMap((page) => page.items) ?? [];
  const customers = useCustomerNames(items.map((record) => record.customerId));

  function resetFilters() {
    setCustomerId("");
    setFromDate("");
    setToDate("");
  }

  return (
    <div className="space-y-4">
      <PageHeader
        title="拜访记录"
        description="记录客户沟通内容与后续行动；记录保存后不可编辑。"
        actions={
          <Button onClick={() => setCreateOpen(true)}>
            <Plus className="size-4" />
            记录拜访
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
          <Input
            type="date"
            value={fromDate}
            onChange={(event) => setFromDate(event.target.value)}
            className="w-full lg:w-40"
            aria-label="拜访开始日期"
          />
          <Input
            type="date"
            value={toDate}
            onChange={(event) => setToDate(event.target.value)}
            className="w-full lg:w-40"
            aria-label="拜访结束日期"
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
                <Skeleton key={key} className="h-14 w-full" />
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
                icon={NotebookPen}
                title="还没有拜访记录"
                description="记录一次客户拜访，沉淀沟通内容与下一步行动。"
                action={
                  <Button onClick={() => setCreateOpen(true)}>
                    <Plus className="size-4" />
                    记录拜访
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
                  <TableHead>拜访时间</TableHead>
                  <TableHead>内容</TableHead>
                  <TableHead>结果 / 后续</TableHead>
                  <TableHead className="text-right">操作</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {items.map((record) => {
                  const customer = customers.data?.[record.customerId];
                  return (
                    <TableRow key={record.id}>
                      <TableCell>
                        <Link
                          href={`/sales/cards/${record.customerId}`}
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
                        {formatDateTime(record.visitedAt)}
                      </TableCell>
                      <TableCell className="max-w-sm text-sm">
                        {truncate(record.content, 80)}
                      </TableCell>
                      <TableCell className="max-w-xs text-sm text-muted-foreground">
                        <p>{record.result ? truncate(record.result, 48) : "—"}</p>
                        {(record.nextActions ?? []).length > 0 ? (
                          <div className="mt-1 flex flex-wrap gap-1">
                            {(record.nextActions ?? []).slice(0, 3).map((action, index) => (
                              <Badge key={`${record.id}-${index}`} variant="outline">
                                {String(action)}
                              </Badge>
                            ))}
                          </div>
                        ) : null}
                      </TableCell>
                      <TableCell className="text-right">
                        <Button asChild variant="ghost" size="sm">
                          <Link href={`/sales/cards/${record.customerId}`}>
                            查看客户
                          </Link>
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

      <RecordFormDialog open={createOpen} onOpenChange={setCreateOpen} />
    </div>
  );
}
