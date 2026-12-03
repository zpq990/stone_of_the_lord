"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useState } from "react";
import {
  ArrowLeft,
  CalendarClock,
  Clapperboard,
  Mail,
  MapPin,
  NotebookPen,
  Pencil,
  Phone,
  Plus,
  UserRound,
} from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { EmptyState } from "@/components/common/empty-state";
import { ErrorState } from "@/components/common/error-state";
import { PageHeader } from "@/components/common/page-header";
import { SourceBadge, VisitStatusBadge } from "@/components/common/status-badge";
import { CardFormDialog } from "@/components/sales/card-form";
import { RecordFormDialog } from "@/components/sales/record-form";
import { VisitFormDialog } from "@/components/sales/visit-form";
import {
  useCard,
  useRecordsInfinite,
  useVisitsInfinite,
} from "@/lib/api/queries";
import { formatDateTime, truncate } from "@/lib/format";

function InfoItem({
  icon: Icon,
  label,
  value,
}: {
  icon: typeof Phone;
  label: string;
  value?: string | null;
}) {
  return (
    <div className="flex items-start gap-2.5">
      <Icon className="mt-0.5 size-4 text-muted-foreground" />
      <div className="min-w-0">
        <p className="text-xs text-muted-foreground">{label}</p>
        <p className="break-words text-sm">{value || "—"}</p>
      </div>
    </div>
  );
}

export default function CardDetailPage() {
  const params = useParams<{ id: string }>();
  const id = params.id;
  const card = useCard(id);
  const visits = useVisitsInfinite({ customerId: id, limit: 5 });
  const records = useRecordsInfinite({ customerId: id, limit: 5 });

  const [editOpen, setEditOpen] = useState(false);
  const [visitOpen, setVisitOpen] = useState(false);
  const [recordOpen, setRecordOpen] = useState(false);

  if (card.isPending) {
    return (
      <div className="space-y-4">
        <Skeleton className="h-8 w-48" />
        <Skeleton className="h-64 w-full" />
      </div>
    );
  }

  if (card.error || !card.data) {
    return (
      <div className="space-y-4">
        <Button asChild variant="ghost" size="sm">
          <Link href="/sales/cards">
            <ArrowLeft className="size-4" />
            返回名片列表
          </Link>
        </Button>
        <ErrorState error={card.error ?? new Error("名片不存在")} onRetry={() => card.refetch()} />
      </div>
    );
  }

  const data = card.data;
  const visitItems = visits.data?.pages.flatMap((page) => page.items) ?? [];
  const recordItems = records.data?.pages.flatMap((page) => page.items) ?? [];

  return (
    <div className="space-y-4">
      <div>
        <Button asChild variant="ghost" size="sm" className="-ml-2 mb-2">
          <Link href="/sales/cards">
            <ArrowLeft className="size-4" />
            返回名片列表
          </Link>
        </Button>
        <PageHeader
          title={data.name}
          description={[data.company, data.title].filter(Boolean).join(" · ") || "客户名片"}
          actions={
            <>
              <Button variant="outline" onClick={() => setEditOpen(true)}>
                <Pencil className="size-4" />
                编辑
              </Button>
              <Button variant="outline" onClick={() => setRecordOpen(true)}>
                <NotebookPen className="size-4" />
                记录拜访
              </Button>
              <Button asChild variant="outline">
                <Link href={`/video/orchestrate?customerCardIds=${data.id}`}>
                  <Clapperboard className="size-4" />
                  生成客户视频
                </Link>
              </Button>
              <Button onClick={() => setVisitOpen(true)}>
                <Plus className="size-4" />
                新建拜访计划
              </Button>
            </>
          }
        />
      </div>

      <div className="grid items-start gap-4 lg:grid-cols-[1.3fr_1fr]">
        <Card>
          <CardHeader className="flex-row items-center justify-between space-y-0">
            <CardTitle className="text-base">基本信息</CardTitle>
            <div className="flex items-center gap-2">
              <SourceBadge source={data.source} />
              <Badge variant="outline">v{data.version}</Badge>
            </div>
          </CardHeader>
          <CardContent className="grid gap-4 sm:grid-cols-2">
            <InfoItem icon={Phone} label="电话" value={data.phone} />
            <InfoItem icon={Mail} label="邮箱" value={data.email} />
            <InfoItem icon={UserRound} label="微信" value={data.wechat} />
            <InfoItem icon={MapPin} label="地址" value={data.address} />
            <div className="sm:col-span-2">
              <p className="text-xs text-muted-foreground">标签</p>
              <div className="mt-1 flex flex-wrap gap-1">
                {(data.tags ?? []).length === 0 ? (
                  <span className="text-sm text-muted-foreground">—</span>
                ) : (
                  (data.tags ?? []).map((tag) => (
                    <Badge key={tag} variant="outline">
                      {tag}
                    </Badge>
                  ))
                )}
              </div>
            </div>
            <div className="sm:col-span-2">
              <p className="text-xs text-muted-foreground">备注</p>
              <p className="mt-1 whitespace-pre-wrap text-sm">
                {data.remark || "—"}
              </p>
            </div>
            <div className="sm:col-span-2 flex flex-wrap gap-x-6 gap-y-1 border-t pt-3 text-xs text-muted-foreground">
              <span>创建：{formatDateTime(data.createdAt)}</span>
              <span>更新：{formatDateTime(data.updatedAt)}</span>
            </div>
          </CardContent>
        </Card>

        <div className="space-y-4">
          <Card>
            <CardHeader className="flex-row items-center justify-between space-y-0">
              <CardTitle className="flex items-center gap-2 text-base">
                <CalendarClock className="size-4 text-muted-foreground" />
                拜访计划
              </CardTitle>
              <Link
                href="/sales/visits"
                className="text-xs text-muted-foreground hover:text-foreground"
              >
                查看全部
              </Link>
            </CardHeader>
            <CardContent>
              {visits.isPending ? <Skeleton className="h-16 w-full" /> : null}
              {visits.error ? <ErrorState error={visits.error} /> : null}
              {!visits.isPending && visitItems.length === 0 ? (
                <EmptyState
                  title="还没有拜访计划"
                  description="为该客户创建第一条拜访计划。"
                  action={
                    <Button size="sm" onClick={() => setVisitOpen(true)}>
                      <Plus className="size-4" />
                      新建计划
                    </Button>
                  }
                />
              ) : null}
              <ul className="divide-y">
                {visitItems.map((visit) => (
                  <li key={visit.id}>
                    <Link
                      href={`/sales/visits/${visit.id}`}
                      className="-mx-2 flex items-center justify-between gap-3 rounded-md px-2 py-2 hover:bg-muted"
                    >
                      <div className="min-w-0">
                        <p className="text-sm">{formatDateTime(visit.plannedAt)}</p>
                        <p className="truncate text-xs text-muted-foreground">
                          {visit.purpose || visit.location || "未填写目的"}
                        </p>
                      </div>
                      <VisitStatusBadge status={visit.status} />
                    </Link>
                  </li>
                ))}
              </ul>
            </CardContent>
          </Card>

          <Card>
            <CardHeader className="flex-row items-center justify-between space-y-0">
              <CardTitle className="flex items-center gap-2 text-base">
                <NotebookPen className="size-4 text-muted-foreground" />
                拜访记录
              </CardTitle>
              <Link
                href="/sales/records"
                className="text-xs text-muted-foreground hover:text-foreground"
              >
                查看全部
              </Link>
            </CardHeader>
            <CardContent>
              {records.isPending ? <Skeleton className="h-16 w-full" /> : null}
              {records.error ? <ErrorState error={records.error} /> : null}
              {!records.isPending && recordItems.length === 0 ? (
                <EmptyState
                  title="还没有拜访记录"
                  description="记录一次拜访，沉淀沟通内容。"
                  action={
                    <Button size="sm" onClick={() => setRecordOpen(true)}>
                      <NotebookPen className="size-4" />
                      记录拜访
                    </Button>
                  }
                />
              ) : null}
              <ul className="divide-y">
                {recordItems.map((record) => (
                  <li key={record.id} className="py-2">
                    <p className="text-sm">{truncate(record.content, 80)}</p>
                    <p className="mt-0.5 text-xs text-muted-foreground">
                      {formatDateTime(record.visitedAt)}
                      {record.result ? ` · ${record.result}` : ""}
                    </p>
                  </li>
                ))}
              </ul>
            </CardContent>
          </Card>
        </div>
      </div>

      <CardFormDialog
        open={editOpen}
        onOpenChange={setEditOpen}
        card={data}
      />
      <VisitFormDialog
        open={visitOpen}
        onOpenChange={setVisitOpen}
        defaultCustomerId={data.id}
        defaultCustomerName={data.name}
      />
      <RecordFormDialog
        open={recordOpen}
        onOpenChange={setRecordOpen}
        defaultCustomerId={data.id}
      />
    </div>
  );
}
