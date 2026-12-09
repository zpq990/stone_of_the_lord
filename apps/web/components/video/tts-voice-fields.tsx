"use client";

import { Label } from "@/components/ui/label";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { useTTSOptions } from "@/lib/api/queries";

const DEFAULT_OPTION = "__default__";

function rateLabel(rate: string): string {
  if (rate === "+0%") return "+0%（正常语速）";
  return rate.startsWith("-") ? `${rate}（更慢）` : `${rate}（更快）`;
}

export function TTSVoiceFields({
  voice,
  rate,
  onVoiceChange,
  onRateChange,
  disabled,
}: {
  voice: string;
  rate: string;
  onVoiceChange: (value: string) => void;
  onRateChange: (value: string) => void;
  disabled?: boolean;
}) {
  const options = useTTSOptions();
  const voices = options.data?.voices ?? [];
  const rates = options.data?.rates ?? [];

  return (
    <div className="grid gap-3 sm:grid-cols-2">
      <div>
        <Label className="mb-1.5">配音音色</Label>
        <Select
          value={voice || DEFAULT_OPTION}
          onValueChange={(next) =>
            onVoiceChange(next === DEFAULT_OPTION ? "" : next)
          }
          disabled={disabled || options.isPending}
        >
          <SelectTrigger className="w-full">
            <SelectValue
              placeholder={options.isPending ? "加载音色…" : "服务端默认音色"}
            />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value={DEFAULT_OPTION}>服务端默认音色</SelectItem>
            {voices.map((item) => (
              <SelectItem key={item.id} value={item.id}>
                {item.label}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      </div>

      <div>
        <Label className="mb-1.5">语速</Label>
        <Select
          value={rate || DEFAULT_OPTION}
          onValueChange={(next) =>
            onRateChange(next === DEFAULT_OPTION ? "" : next)
          }
          disabled={disabled || options.isPending}
        >
          <SelectTrigger className="w-full">
            <SelectValue
              placeholder={options.isPending ? "加载语速…" : "服务端默认语速"}
            />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value={DEFAULT_OPTION}>服务端默认语速</SelectItem>
            {rates.map((item) => (
              <SelectItem key={item} value={item}>
                {rateLabel(item)}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      </div>

      {options.isError ? (
        <p className="text-xs text-destructive sm:col-span-2">
          音色列表加载失败，将使用服务端默认配音设置。
        </p>
      ) : null}
    </div>
  );
}
