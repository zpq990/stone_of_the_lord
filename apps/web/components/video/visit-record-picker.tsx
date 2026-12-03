"use client";

import { Check, Loader2 } from "lucide-react";

import { Label } from "@/components/ui/label";
import { useRecordsForCustomers } from "@/lib/api/queries";
import type { SelectedCustomer } from "@/components/video/customer-multi-select";

export type VisitMode = "auto" | "manual";

export function VisitRecordPicker({
  customers,
  mode,
  onModeChange,
  limit,
  onLimitChange,
  selectedIds,
  onChange,
  disabled,
}: {
  customers: SelectedCustomer[];
  mode: VisitMode;
  onModeChange: (mode: VisitMode) => void;
  limit: number;
  onLimitChange: (limit: number) => void;
  selectedIds: string[];
  onChange: (ids: string[]) => void;
  disabled?: boolean;
}) {
  const queries = useRecordsForCustomers(customers.map((item) => item.id), 20);
  const selected = new Set(selectedIds);
  const records = queries.flatMap((query, index) =>
    (query.data?.items ?? []).map((record) => ({
      record,
      customerName: customers[index]?.name ?? "",
    })),
  );
  const loading = queries.some((query) => query.isPending);

  function toggle(id: string) {
    if (selected.has(id)) {
      onChange(selectedIds.filter((item) => item !== id));
      return;
    }
    if (selectedIds.length >= 50) return;
    onChange([...selectedIds, id]);
  }

  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <Label>拜访记录</Label>
        <div className="flex items-center gap-1 rounded-md border p-0.5 text-xs">
          <button
            type="button"
            className={`rounded px-2 py-1 ${mode === "auto" ? "bg-muted font-medium" : ""}`}
            disabled={disabled}
            onClick={() => onModeChange("auto")}
          >
            自动取最近 N 条
          </button>
          <button
            type="button"
            className={`rounded px-2 py-1 ${mode === "manual" ? "bg-muted font-medium" : ""}`}
            disabled={disabled}
            onClick={() => onModeChange("manual")}
          >
            手动选择
          </button>
        </div>
      </div>

      {mode === "auto" ? (
        <div className="flex items-center gap-2">
          <span className="text-xs text-muted-foreground">每位客户最近</span>
          {[0, 3, 5, 10].map((value) => (
            <button
              key={value}
              type="button"
              className={`rounded-md border px-2 py-1 text-xs ${
                limit === value ? "border-primary text-primary" : ""
              }`}
              disabled={disabled}
              onClick={() => onLimitChange(value)}
            >
              {value} 条
            </button>
          ))}
        </div>
      ) : customers.length === 0 ? (
        <p className="text-xs text-muted-foreground">请先选择客户。</p>
      ) : loading ? (
        <p className="flex items-center gap-1 text-xs text-muted-foreground">
          <Loader2 className="size-3 animate-spin" />
          加载拜访记录…
        </p>
      ) : records.length === 0 ? (
        <p className="text-xs text-muted-foreground">所选客户暂无拜访记录。</p>
      ) : (
        <div className="max-h-56 space-y-2 overflow-auto rounded-md border p-2">
          {customers.map((customer, index) => {
            const items = queries[index]?.data?.items ?? [];
            if (items.length === 0) return null;
            return (
              <div key={customer.id} className="space-y-1">
                <p className="text-xs font-medium">{customer.name}</p>
                {items.map((record) => {
                  const checked = selected.has(record.id);
                  return (
                    <button
                      key={record.id}
                      type="button"
                      disabled={disabled || (!checked && selectedIds.length >= 50)}
                      onClick={() => toggle(record.id)}
                      className="flex w-full items-start gap-2 rounded px-1.5 py-1 text-left text-xs hover:bg-muted/60 disabled:opacity-50"
                    >
                      <span
                        className={`mt-0.5 flex size-3.5 shrink-0 items-center justify-center rounded border ${
                          checked ? "bg-primary text-primary-foreground" : ""
                        }`}
                      >
                        {checked ? <Check className="size-2.5" /> : null}
                      </span>
                      <span className="min-w-0 flex-1">
                        <span className="line-clamp-2">
                          {record.visitedAt?.slice(0, 10)} · {record.content}
                        </span>
                        {record.result ? (
                          <span className="text-muted-foreground"> · {record.result}</span>
                        ) : null}
                      </span>
                    </button>
                  );
                })}
              </div>
            );
          })}
        </div>
      )}
      {mode === "manual" ? (
        <p className="text-xs text-muted-foreground">
          已选 {selectedIds.length} 条（最多 50 条）；每位客户最多展示最近 20 条。
        </p>
      ) : null}
    </div>
  );
}
