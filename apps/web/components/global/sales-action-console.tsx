"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { CheckCircle2, Loader2, Sparkles } from "lucide-react";
import { toast } from "sonner";

import { ErrorState } from "@/components/common/error-state";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  useCancelSalesAction,
  useConfirmSalesAction,
  usePlanSalesAction,
} from "@/lib/api/queries";

function browserTimeZone(): string | undefined {
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone;
  } catch {
    return undefined;
  }
}

export function SalesActionConsole({ input }: { input: string }) {
  const plan = usePlanSalesAction();
  const confirm = useConfirmSalesAction();
  const cancel = useCancelSalesAction();
  const [cancelled, setCancelled] = useState(false);
  const startedFor = useRef<string | null>(null);

  function runPlan(customerId?: string) {
    setCancelled(false);
    plan.mutate({
      input,
      clientContext: { customerId, timeZone: browserTimeZone() },
    });
  }

  useEffect(() => {
    if (startedFor.current === input) return;
    startedFor.current = input;
    runPlan();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [input]);

  const result = plan.data;
  const created = confirm.data;
  const busy = plan.isPending || confirm.isPending || cancel.isPending;

  if (plan.error) {
    return (
      <ErrorState
        error={plan.error}
        onRetry={() => {
          plan.reset();
          runPlan();
        }}
      />
    );
  }

  if (plan.isPending) {
    return (
      <div className="flex items-center gap-2 rounded-xl border bg-background px-4 py-3 text-sm text-muted-foreground">
        <Loader2 className="size-4 animate-spin" />
        正在解析销售动作…
      </div>
    );
  }

  if (cancelled) {
    return (
      <div className="rounded-xl border border-dashed bg-background px-4 py-3 text-sm text-muted-foreground">
        已取消该操作，未写入任何数据。
      </div>
    );
  }

  if (created) {
    const links = created.links ?? {};
    return (
      <div className="space-y-3 rounded-xl border border-emerald-500/30 bg-emerald-500/5 p-4">
        <div className="flex items-center gap-2 text-sm font-medium">
          <CheckCircle2 className="size-4 text-emerald-600" />
          {created.message}
        </div>
        <div className="flex flex-wrap gap-2">
          {links.entityUrl ? (
            <Button asChild size="sm">
              <Link href={links.entityUrl}>查看详情</Link>
            </Button>
          ) : null}
          {links.customerUrl &&
          links.customerUrl !== links.entityUrl ? (
            <Button asChild variant="outline" size="sm">
              <Link href={links.customerUrl}>查看客户</Link>
            </Button>
          ) : null}
        </div>
      </div>
    );
  }

  if (!result) return null;

  if (result.status === "completed") {
    const items = result.items ?? [];
    return (
      <div className="space-y-3 rounded-xl border bg-background p-4">
        <div className="flex flex-wrap items-center gap-2">
          <Badge variant="outline">{result.actionLabel ?? "查询客户"}</Badge>
          <span className="text-sm text-muted-foreground">{result.message}</span>
        </div>
        {items.length > 0 ? (
          <ul className="divide-y rounded-lg border">
            {items.map((item) => (
              <li key={item.id} className="flex items-center gap-3 px-3 py-2">
                <Link
                  href={`/sales/cards/${item.id}`}
                  className="min-w-0 flex-1 truncate text-sm font-medium hover:underline"
                >
                  {item.name}
                </Link>
                <span className="min-w-0 flex-1 truncate text-xs text-muted-foreground">
                  {[item.company, item.title].filter(Boolean).join(" · ") || "—"}
                </span>
              </li>
            ))}
          </ul>
        ) : (
          <p className="text-sm text-muted-foreground">没有匹配的客户。</p>
        )}
      </div>
    );
  }

  if (result.status === "needs_clarification") {
    const questions = result.questions ?? [];
    const candidates = result.candidates ?? [];
    return (
      <div className="space-y-3 rounded-xl border border-amber-500/30 bg-amber-500/5 p-4">
        <p className="text-sm">{result.message ?? "还需要补充一些信息。"}</p>
        {questions.length > 0 ? (
          <ul className="list-disc pl-5 text-xs text-muted-foreground">
            {questions.map((question) => (
              <li key={question}>{question}</li>
            ))}
          </ul>
        ) : null}
        {candidates.length > 0 ? (
          <div className="flex flex-wrap gap-2">
            {candidates.map((candidate) => (
              <Button
                key={candidate.id}
                type="button"
                variant="outline"
                size="sm"
                disabled={busy}
                onClick={() => runPlan(candidate.id)}
              >
                {candidate.name}
                {candidate.company ? ` · ${candidate.company}` : ""}
                {candidate.title ? ` · ${candidate.title}` : ""}
              </Button>
            ))}
          </div>
        ) : (
          <p className="text-xs text-muted-foreground">
            请补充客户姓名、时间或具体内容后重新输入。
          </p>
        )}
      </div>
    );
  }

  if (result.status === "needs_confirmation" && result.pendingActionId) {
    const actionId = result.pendingActionId;
    const preview = result.preview ?? [];
    return (
      <div className="space-y-3 rounded-xl border bg-background p-4">
        <div className="flex flex-wrap items-center gap-2">
          <Badge>{result.actionLabel ?? "销售动作"}</Badge>
          <span className="text-sm text-muted-foreground">{result.summary}</span>
        </div>
        <dl className="divide-y rounded-lg border">
          {preview.map((item) => (
            <div
              key={`${item.label}-${item.value}`}
              className="grid grid-cols-[6rem_1fr] gap-2 px-3 py-2 text-sm"
            >
              <dt className="text-muted-foreground">{item.label}</dt>
              <dd className="min-w-0 break-words">{item.value}</dd>
            </div>
          ))}
        </dl>
        <p className="text-xs text-muted-foreground">
          确认后才会写入，约 10 分钟内有效。
        </p>
        <div className="flex flex-wrap gap-2">
          <Button
            type="button"
            size="sm"
            disabled={busy}
            onClick={() =>
              confirm.mutate(
                { actionId },
                {
                  onSuccess: (createdResult) =>
                    toast.success(createdResult.message),
                },
              )
            }
          >
            {confirm.isPending ? (
              <Loader2 className="size-4 animate-spin" />
            ) : (
              <Sparkles className="size-4" />
            )}
            确认创建
          </Button>
          <Button
            type="button"
            variant="outline"
            size="sm"
            disabled={busy}
            onClick={() =>
              cancel.mutate(
                { actionId },
                {
                  onSuccess: () => {
                    setCancelled(true);
                    plan.reset();
                    toast.success("已取消");
                  },
                },
              )
            }
          >
            取消
          </Button>
        </div>
        {confirm.error ? <ErrorState error={confirm.error} /> : null}
      </div>
    );
  }

  return null;
}
