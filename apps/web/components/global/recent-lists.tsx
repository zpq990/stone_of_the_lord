"use client";

import Link from "next/link";
import { ArrowRight, CalendarClock, NotebookPen, Users } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import {
  Card,
  CardContent,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { ErrorState } from "@/components/common/error-state";
import { VisitStatusBadge } from "@/components/common/status-badge";
import {
  useCustomerNames,
  useRecentCards,
  useRecentRecords,
  useRecentVisits,
} from "@/lib/api/queries";
import { formatDateTime, truncate } from "@/lib/format";

function ListShell({
  title,
  icon: Icon,
  href,
  hasMore,
  children,
}: {
  title: string;
  icon: typeof Users;
  href: string;
  hasMore?: boolean;
  children: React.ReactNode;
}) {
  return (
    <Card className="flex flex-col">
      <CardHeader className="flex-row items-center justify-between space-y-0 pb-3">
        <CardTitle className="flex items-center gap-2 text-sm">
          <Icon className="size-4 text-muted-foreground" />
          {title}
        </CardTitle>
        <Link
          href={href}
          className="inline-flex items-center gap-1 text-xs text-muted-foreground hover:text-foreground"
        >
          查看全部
          <ArrowRight className="size-3" />
        </Link>
      </CardHeader>
      <CardContent className="flex-1">
        {children}
        {hasMore ? (
          <p className="pt-2 text-[11px] text-muted-foreground">还有更多数据</p>
        ) : null}
      </CardContent>
    </Card>
  );
}

function LoadingRows() {
  return (
    <div className="space-y-2">
      {[0, 1, 2].map((key) => (
        <Skeleton key={key} className="h-10 w-full" />
      ))}
    </div>
  );
}

export function RecentLists() {
  const cards = useRecentCards();
  const visits = useRecentVisits();
  const records = useRecentRecords();

  const customerIds = [
    ...(visits.data?.items.map((visit) => visit.customerId) ?? []),
    ...(records.data?.items.map((record) => record.customerId) ?? []),
  ];
  const customers = useCustomerNames(customerIds);

  function customerName(id: string): string {
    return customers.data?.[id]?.name ?? "未知客户";
  }

  return (
    <div className="grid gap-4 xl:grid-cols-3">
      <ListShell
        title="最近名片"
        icon={Users}
        href="/sales/cards"
        hasMore={cards.data?.hasMore}
      >
        {cards.isPending ? <LoadingRows /> : null}
        {cards.error ? <ErrorState error={cards.error} /> : null}
        {cards.data?.items.length === 0 ? (
          <p className="text-sm text-muted-foreground">还没有客户名片。</p>
        ) : null}
        <ul className="divide-y">
          {cards.data?.items.map((card) => (
            <li key={card.id}>
              <Link
                href={`/sales/cards/${card.id}`}
                className="-mx-2 flex items-center justify-between gap-3 rounded-md px-2 py-2 hover:bg-muted"
              >
                <div className="min-w-0">
                  <p className="truncate text-sm font-medium">{card.name}</p>
                  <p className="truncate text-xs text-muted-foreground">
                    {[card.company, card.title].filter(Boolean).join(" · ") || "—"}
                  </p>
                </div>
                <span className="shrink-0 text-[11px] text-muted-foreground">
                  {formatDateTime(card.updatedAt)}
                </span>
              </Link>
            </li>
          ))}
        </ul>
      </ListShell>

      <ListShell
        title="最近拜访计划"
        icon={CalendarClock}
        href="/sales/visits"
        hasMore={visits.data?.hasMore}
      >
        {visits.isPending ? <LoadingRows /> : null}
        {visits.error ? <ErrorState error={visits.error} /> : null}
        {visits.data?.items.length === 0 ? (
          <p className="text-sm text-muted-foreground">还没有拜访计划。</p>
        ) : null}
        <ul className="divide-y">
          {visits.data?.items.map((visit) => (
            <li key={visit.id}>
              <Link
                href={`/sales/visits/${visit.id}`}
                className="-mx-2 flex items-center justify-between gap-3 rounded-md px-2 py-2 hover:bg-muted"
              >
                <div className="min-w-0">
                  <p className="truncate text-sm font-medium">
                    {customerName(visit.customerId)}
                  </p>
                  <p className="truncate text-xs text-muted-foreground">
                    {formatDateTime(visit.plannedAt)}
                  </p>
                </div>
                <VisitStatusBadge status={visit.status} />
              </Link>
            </li>
          ))}
        </ul>
      </ListShell>

      <ListShell
        title="最近拜访记录"
        icon={NotebookPen}
        href="/sales/records"
        hasMore={records.data?.hasMore}
      >
        {records.isPending ? <LoadingRows /> : null}
        {records.error ? <ErrorState error={records.error} /> : null}
        {records.data?.items.length === 0 ? (
          <p className="text-sm text-muted-foreground">还没有拜访记录。</p>
        ) : null}
        <ul className="divide-y">
          {records.data?.items.map((record) => (
            <li key={record.id}>
              <Link
                href={`/sales/cards/${record.customerId}`}
                className="-mx-2 flex items-start justify-between gap-3 rounded-md px-2 py-2 hover:bg-muted"
              >
                <div className="min-w-0">
                  <p className="truncate text-sm font-medium">
                    {customerName(record.customerId)}
                  </p>
                  <p className="truncate text-xs text-muted-foreground">
                    {truncate(record.content, 42)}
                  </p>
                </div>
                <Badge variant="outline" className="shrink-0">
                  {formatDateTime(record.visitedAt)}
                </Badge>
              </Link>
            </li>
          ))}
        </ul>
      </ListShell>
    </div>
  );
}
