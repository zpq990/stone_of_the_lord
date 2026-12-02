"use client";

import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { useCustomerOptions } from "@/lib/api/queries";

const NONE = "__none__";

export function CustomerSelect({
  id,
  value,
  onChange,
  disabled,
  allowEmpty = false,
  placeholder = "选择客户",
}: {
  id?: string;
  value: string;
  onChange: (value: string) => void;
  disabled?: boolean;
  allowEmpty?: boolean;
  placeholder?: string;
}) {
  const customers = useCustomerOptions();
  const items = customers.data?.items ?? [];

  return (
    <Select
      value={value || NONE}
      onValueChange={(next) => onChange(next === NONE ? "" : next)}
      disabled={disabled || customers.isPending}
    >
      <SelectTrigger id={id} className="w-full">
        <SelectValue
          placeholder={customers.isPending ? "加载客户…" : placeholder}
        />
      </SelectTrigger>
      <SelectContent>
        {allowEmpty ? <SelectItem value={NONE}>全部客户</SelectItem> : null}
        {!allowEmpty ? <SelectItem value={NONE}>请选择客户</SelectItem> : null}
        {items.map((card) => (
          <SelectItem key={card.id} value={card.id}>
            {card.company ? `${card.name} · ${card.company}` : card.name}
          </SelectItem>
        ))}
        {customers.data?.hasMore ? (
          <SelectItem value="__more__" disabled>
            仅显示前 100 位客户，请用列表搜索
          </SelectItem>
        ) : null}
      </SelectContent>
    </Select>
  );
}
