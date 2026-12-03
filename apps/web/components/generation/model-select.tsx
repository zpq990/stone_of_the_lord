"use client";

import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { useModels } from "@/lib/api/queries";
import type { GenerationIntent } from "@/lib/hooks/use-generation";

const DEFAULT_MODEL = "__default__";

export function ModelSelect({
  intent,
  value,
  onChange,
  disabled,
}: {
  intent: GenerationIntent | "video";
  value: string;
  onChange: (value: string) => void;
  disabled?: boolean;
}) {
  const models = useModels();
  const options = models.data ?? [];
  const preferred = options.filter((model) =>
    (model.defaultFor ?? []).includes(intent),
  );
  const visible = preferred.length > 0 ? preferred : options;

  return (
    <Select
      value={value || DEFAULT_MODEL}
      onValueChange={(next) => onChange(next === DEFAULT_MODEL ? "" : next)}
      disabled={disabled}
    >
      <SelectTrigger className="w-full">
        <SelectValue
          placeholder={models.isPending ? "加载模型…" : "默认模型"}
        />
      </SelectTrigger>
      <SelectContent>
        <SelectItem value={DEFAULT_MODEL}>默认模型（服务端选择）</SelectItem>
        {visible.map((model) => (
          <SelectItem key={model.id} value={model.id}>
            {model.id}
            {model.default ? " · 全局默认" : ""}
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  );
}
