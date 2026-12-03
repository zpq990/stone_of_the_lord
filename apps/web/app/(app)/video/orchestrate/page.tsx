"use client";

import Link from "next/link";
import { Suspense } from "react";
import { useSearchParams } from "next/navigation";
import { ArrowLeft } from "lucide-react";

import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { PageHeader } from "@/components/common/page-header";
import { OrchestrationHistory } from "@/components/video/orchestration-history";
import { OrchestrationPanel } from "@/components/video/orchestration-panel";
import { useCardsByIds } from "@/lib/api/queries";

function OrchestrateContent() {
  const searchParams = useSearchParams();
  const initialCustomerIds = Array.from(
    new Set(
      searchParams
        .getAll("customerCardIds")
        .flatMap((value) => value.split(","))
        .map((value) => value.trim())
        .filter(Boolean),
    ),
  ).slice(0, 10);
  const cards = useCardsByIds(initialCustomerIds);
  const loading = cards.some((query) => query.isPending);
  const initialCustomers = cards.flatMap((query) =>
    query.data
      ? [
          {
            id: query.data.id,
            name: query.data.name,
            company: query.data.company,
          },
        ]
      : [],
  );

  return (
    <div className="grid items-start gap-4 xl:grid-cols-[1.5fr_1fr]">
      {loading && initialCustomerIds.length > 0 ? (
        <Skeleton className="h-[520px] w-full" />
      ) : (
        <OrchestrationPanel initialCustomers={initialCustomers} />
      )}
      <OrchestrationHistory />
    </div>
  );
}

export default function OrchestratePage() {
  return (
    <div className="space-y-4">
      <Button asChild variant="ghost" size="sm" className="-ml-2">
        <Link href="/video">
          <ArrowLeft className="size-4" />
          返回视频
        </Link>
      </Button>

      <PageHeader
        title="客户数据生成"
        description="选择客户与拜访记录，数据底层取数写入口播脚本，再上传图片合成汇总视频。"
      />

      <Suspense
        fallback={
          <div className="grid items-start gap-4 xl:grid-cols-[1.5fr_1fr]">
            <Skeleton className="h-[520px] w-full" />
            <Skeleton className="h-72 w-full" />
          </div>
        }
      >
        <OrchestrateContent />
      </Suspense>
    </div>
  );
}
