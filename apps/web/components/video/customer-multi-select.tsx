"use client";

import { useState } from "react";
import { Check, Search, X } from "lucide-react";

import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { useCardsInfinite } from "@/lib/api/queries";

export interface SelectedCustomer {
  id: string;
  name: string;
  company?: string | null;
}

export function CustomerMultiSelect({
  selected,
  onChange,
  max = 10,
  disabled,
}: {
  selected: SelectedCustomer[];
  onChange: (next: SelectedCustomer[]) => void;
  max?: number;
  disabled?: boolean;
}) {
  const [query, setQuery] = useState("");
  const cards = useCardsInfinite({ q: query, limit: 10 });
  const items = cards.data?.pages.flatMap((page) => page.items) ?? [];
  const selectedIds = new Set(selected.map((item) => item.id));

  function toggle(customer: SelectedCustomer) {
    if (selectedIds.has(customer.id)) {
      onChange(selected.filter((item) => item.id !== customer.id));
      return;
    }
    if (selected.length >= max) return;
    onChange([...selected, customer]);
  }

  return (
    <div className="space-y-2">
      <div className="flex items-center justify-between">
        <Label>客户资料（1–{max} 位）</Label>
        <span className="text-xs text-muted-foreground">
          已选 {selected.length} 位
        </span>
      </div>
      <div className="relative">
        <Search className="pointer-events-none absolute top-2.5 left-2.5 size-4 text-muted-foreground" />
        <Input
          value={query}
          onChange={(event) => setQuery(event.target.value)}
          placeholder="搜索客户姓名 / 公司"
          className="pl-8"
          disabled={disabled}
        />
      </div>
      {selected.length > 0 ? (
        <div className="flex flex-wrap gap-1.5">
          {selected.map((customer) => (
            <span
              key={customer.id}
              className="flex items-center gap-1 rounded-full border bg-muted/40 px-2 py-0.5 text-xs"
            >
              {customer.name}
              {customer.company ? ` · ${customer.company}` : ""}
              <button
                type="button"
                aria-label={`移除 ${customer.name}`}
                disabled={disabled}
                onClick={() => toggle(customer)}
              >
                <X className="size-3" />
              </button>
            </span>
          ))}
        </div>
      ) : null}
      <ul className="max-h-56 space-y-1 overflow-auto rounded-md border p-1">
        {cards.isPending ? (
          <li className="px-2 py-1.5 text-xs text-muted-foreground">加载客户…</li>
        ) : items.length === 0 ? (
          <li className="px-2 py-1.5 text-xs text-muted-foreground">没有匹配的客户</li>
        ) : (
          items.map((card) => {
            const checked = selectedIds.has(card.id);
            return (
              <li key={card.id}>
                <button
                  type="button"
                  disabled={disabled || (!checked && selected.length >= max)}
                  onClick={() =>
                    toggle({
                      id: card.id,
                      name: card.name,
                      company: card.company,
                    })
                  }
                  className="flex w-full items-center gap-2 rounded px-2 py-1.5 text-left text-sm hover:bg-muted/60 disabled:opacity-50"
                >
                  <span
                    className={`flex size-4 items-center justify-center rounded border ${
                      checked ? "bg-primary text-primary-foreground" : ""
                    }`}
                  >
                    {checked ? <Check className="size-3" /> : null}
                  </span>
                  <span className="min-w-0 flex-1 truncate">
                    {card.name}
                    {card.company ? ` · ${card.company}` : ""}
                  </span>
                </button>
              </li>
            );
          })
        )}
      </ul>
      {cards.data?.pages.some((page) => page.hasMore) ? (
        <button
          type="button"
          className="text-xs text-primary"
          disabled={cards.isFetchingNextPage}
          onClick={() => cards.fetchNextPage()}
        >
          {cards.isFetchingNextPage ? "加载中…" : "加载更多"}
        </button>
      ) : null}
    </div>
  );
}
