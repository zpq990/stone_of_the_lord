"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useState } from "react";
import { ArrowLeft, Check, Pencil, RotateCcw, X } from "lucide-react";
import { toast } from "sonner";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { ConfirmDialog } from "@/components/common/confirm-dialog";
import { ErrorState } from "@/components/common/error-state";
import { PageHeader } from "@/components/common/page-header";
import { VisitStatusBadge } from "@/components/common/status-badge";
import { VisitFormDialog } from "@/components/sales/visit-form";
import { isApiError } from "@/lib/api/client";
import {
  useCustomerNames,
  useUpdateVisit,
  useVisit,
} from "@/lib/api/queries";
import { formatDateTime } from "@/lib/format";

export default function VisitDetailPage() {
  const params = useParams<{ id: string }>();
  const id = params.id;
  const visit = useVisit(id);
  const update = useUpdateVisit(id);
  const [editOpen, setEditOpen] = useState(false);
  const customerNames = useCustomerNames([visit.data?.customerId]);

  if (visit.isPending) {
    return (
      <div className="space-y-4">
        <Skeleton className="h-8 w-48" />
        <Skeleton className="h-64 w-full" />
      </div>
    );
  }

  if (visit.error || !visit.data) {
    return (
      <div className="space-y-4">
        <Button asChild variant="ghost" size="sm">
          <Link href="/sales/visits">
            <ArrowLeft className="size-4" />
            返回拜访计划
          </Link>
        </Button>
        <ErrorState
          error={visit.error ?? new Error("拜访计划不存在")}
          onRetry={() => visit.refetch()}
        />
      </div>
    );
  }

  const data = visit.data;
  const customer = customerNames.data?.[data.customerId];

  async function changeStatus(next: "planned" | "visited" | "cancelled") {
    try {
      await update.mutateAsync({ version: data.version, status: next });
      toast.success("状态已更新");
    } catch (error) {
      if (isApiError(error) && error.code === "version_conflict") {
        toast.error("该计划已被修改，已为你刷新最新数据");
        void visit.refetch();
        return;
      }
      toast.error(error instanceof Error ? error.message : "更新失败");
    }
  }

  return (
    <div className="space-y-4">
      <div>
        <Button asChild variant="ghost" size="sm" className="-ml-2 mb-2">
          <Link href="/sales/visits">
            <ArrowLeft className="size-4" />
            返回拜访计划
          </Link>
        </Button>
        <PageHeader
          title="拜访详情"
          description={customer ? `${customer.name}${customer.company ? ` · ${customer.company}` : ""}` : "客户拜访计划"}
          actions={
            <>
              <Button variant="outline" onClick={() => setEditOpen(true)}>
                <Pencil className="size-4" />
                编辑
              </Button>
              {data.status !== "visited" ? (
                <ConfirmDialog
                  trigger={
                    <Button>
                      <Check className="size-4" />
                      标记已拜访
                    </Button>
                  }
                  title="确认标记为已拜访？"
                  description="标记后可在拜访记录中补充本次沟通内容。"
                  confirmLabel="标记已拜访"
                  loading={update.isPending}
                  onConfirm={() => changeStatus("visited")}
                />
              ) : null}
              {data.status !== "cancelled" ? (
                <ConfirmDialog
                  trigger={
                    <Button variant="outline">
                      <X className="size-4" />
                      取消计划
                    </Button>
                  }
                  title="确认取消该拜访计划？"
                  description="取消后仍可在详情页恢复为计划中。"
                  confirmLabel="取消计划"
                  destructive
                  loading={update.isPending}
                  onConfirm={() => changeStatus("cancelled")}
                />
              ) : (
                <Button variant="outline" onClick={() => void changeStatus("planned")}>
                  <RotateCcw className="size-4" />
                  恢复为计划中
                </Button>
              )}
            </>
          }
        />
      </div>

      <div className="grid gap-4 lg:grid-cols-[1.4fr_1fr]">
        <Card>
          <CardHeader className="flex-row items-center justify-between space-y-0">
            <CardTitle className="text-base">计划信息</CardTitle>
            <div className="flex items-center gap-2">
              <VisitStatusBadge status={data.status} />
              <Badge variant="outline">v{data.version}</Badge>
            </div>
          </CardHeader>
          <CardContent className="space-y-4">
            <div className="grid gap-4 sm:grid-cols-2">
              <div>
                <p className="text-xs text-muted-foreground">客户</p>
                <Link
                  href={`/sales/cards/${data.customerId}`}
                  className="text-sm font-medium hover:underline"
                >
                  {customer?.name ?? data.customerId}
                </Link>
              </div>
              <div>
                <p className="text-xs text-muted-foreground">计划时间</p>
                <p className="text-sm">{formatDateTime(data.plannedAt)}</p>
              </div>
              <div>
                <p className="text-xs text-muted-foreground">地点</p>
                <p className="text-sm">{data.location || "—"}</p>
              </div>
              <div>
                <p className="text-xs text-muted-foreground">状态</p>
                <p className="text-sm">{data.status}</p>
              </div>
              <div className="sm:col-span-2">
                <p className="text-xs text-muted-foreground">目的</p>
                <p className="whitespace-pre-wrap text-sm">
                  {data.purpose || "—"}
                </p>
              </div>
            </div>
            <div className="flex flex-wrap gap-x-6 gap-y-1 border-t pt-3 text-xs text-muted-foreground">
              <span>创建：{formatDateTime(data.createdAt)}</span>
              <span>更新：{formatDateTime(data.updatedAt)}</span>
            </div>
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle className="text-base">客户信息</CardTitle>
          </CardHeader>
          <CardContent className="space-y-2 text-sm">
            <p className="font-medium">{customer?.name ?? "未知客户"}</p>
            <p className="text-muted-foreground">
              {[customer?.company, customer?.title].filter(Boolean).join(" · ") ||
                "—"}
            </p>
            <p className="text-muted-foreground">
              {customer?.phone || customer?.wechat || customer?.email || "—"}
            </p>
            <Button asChild variant="outline" size="sm" className="mt-2">
              <Link href={`/sales/cards/${data.customerId}`}>查看名片</Link>
            </Button>
          </CardContent>
        </Card>
      </div>

      <VisitFormDialog
        open={editOpen}
        onOpenChange={setEditOpen}
        visit={data}
        defaultCustomerName={customer?.name}
      />
    </div>
  );
}
