"use client";

import { useState } from "react";
import { Check, ImageIcon, Loader2, Music } from "lucide-react";

import { AuthenticatedImage } from "@/components/video/authenticated-media";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import type { FileMeta } from "@/lib/api/aliases";
import { useMaterialsInfinite } from "@/lib/api/queries";
import { formatBytes, formatDate, formatDateTime } from "@/lib/format";
import { cn } from "@/lib/utils";

const PAGE_SIZE = 24;

function sourceLabel(source: string): string {
  return source === "agent_generated" ? "生成" : "上传";
}

export function MaterialPicker({
  kind,
  open,
  onOpenChange,
  selected,
  maxSelectable,
  onConfirm,
  disabled = false,
}: {
  kind: "image" | "audio";
  open: boolean;
  onOpenChange: (open: boolean) => void;
  selected: FileMeta[];
  maxSelectable: number;
  onConfirm: (items: FileMeta[]) => void;
  disabled?: boolean;
}) {
  const materials = useMaterialsInfinite(kind, PAGE_SIZE, open);
  const [draft, setDraft] = useState<FileMeta[]>(() =>
    selected.slice(0, maxSelectable),
  );

  const items = materials.data?.pages.flatMap((page) => page.items) ?? [];
  const title = kind === "image" ? "从素材库选择图片" : "从素材库选择音频";
  const description =
    kind === "image"
      ? `可多选，最多 ${maxSelectable} 张；顺序即成片画面顺序。`
      : "音频为可选，单选；与本地音频二选一。";

  function toggle(item: FileMeta) {
    if (disabled) return;
    setDraft((current) => {
      if (current.some((selectedItem) => selectedItem.id === item.id)) {
        return current.filter((selectedItem) => selectedItem.id !== item.id);
      }
      if (kind === "audio") return [item];
      if (current.length >= maxSelectable) return current;
      return [...current, item];
    });
  }

  function confirm() {
    onConfirm(draft);
    onOpenChange(false);
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-3xl">
        <DialogHeader>
          <DialogTitle>{title}</DialogTitle>
          <DialogDescription>{description}</DialogDescription>
        </DialogHeader>

        <div className="max-h-[60vh] overflow-y-auto pr-1">
          {materials.isPending ? (
            <div className="flex items-center gap-2 py-10 text-sm text-muted-foreground">
              <Loader2 className="size-4 animate-spin" />
              加载素材…
            </div>
          ) : materials.isError ? (
            <p className="py-10 text-sm text-destructive">
              素材加载失败，请稍后重试。
            </p>
          ) : items.length === 0 ? (
            <div className="flex flex-col items-center gap-2 py-10 text-sm text-muted-foreground">
              {kind === "image" ? (
                <ImageIcon className="size-8" />
              ) : (
                <Music className="size-8" />
              )}
              <p>素材库还没有{kind === "image" ? "图片" : "音频"}</p>
              <p className="text-xs">先关闭弹窗，用上方按钮上传即可。</p>
            </div>
          ) : kind === "image" ? (
            <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
              {items.map((item) => {
                const checked = draft.some(
                  (selectedItem) => selectedItem.id === item.id,
                );
                const blocked = !checked && draft.length >= maxSelectable;
                return (
                  <button
                    key={item.id}
                    type="button"
                    aria-pressed={checked}
                    disabled={disabled || blocked}
                    onClick={() => toggle(item)}
                    className={cn(
                      "group relative aspect-video overflow-hidden rounded-md border bg-muted text-left disabled:cursor-not-allowed disabled:opacity-50",
                      checked && "ring-2 ring-primary ring-offset-1",
                    )}
                  >
                    <AuthenticatedImage
                      path={item.downloadUrl}
                      alt={item.filename ?? "素材图片"}
                      className="size-full object-cover"
                    />
                    <span className="absolute top-1 left-1 rounded bg-black/55 px-1 py-0.5 text-[10px] text-white">
                      {sourceLabel(item.source)}
                    </span>
                    <span className="absolute inset-x-0 bottom-0 bg-black/55 px-1.5 py-1 text-[11px] text-white">
                      <span className="block truncate">
                        {item.filename ?? "未命名图片"}
                      </span>
                      <span className="block truncate text-white/70">
                        {formatDate(item.createdAt)}
                      </span>
                    </span>
                    {checked ? (
                      <span className="absolute top-1 right-1 flex size-5 items-center justify-center rounded-full bg-primary text-primary-foreground">
                        <Check className="size-3" />
                      </span>
                    ) : null}
                  </button>
                );
              })}
            </div>
          ) : (
            <ul className="space-y-1.5">
              {items.map((item) => {
                const checked = draft.some(
                  (selectedItem) => selectedItem.id === item.id,
                );
                return (
                  <li key={item.id}>
                    <button
                      type="button"
                      aria-pressed={checked}
                      disabled={disabled}
                      onClick={() => toggle(item)}
                      className={cn(
                        "flex w-full items-center gap-2 rounded-md border px-3 py-2 text-left text-sm hover:bg-muted/60",
                        checked && "border-primary bg-primary/5",
                      )}
                    >
                      <span
                        className={cn(
                          "flex size-4 shrink-0 items-center justify-center rounded border",
                          checked
                            ? "bg-primary text-primary-foreground"
                            : "border-muted-foreground/40",
                        )}
                      >
                        {checked ? <Check className="size-3" /> : null}
                      </span>
                      <Music className="size-4 shrink-0 text-muted-foreground" />
                      <span className="min-w-0 flex-1">
                        <span className="block truncate">
                          {item.filename ?? "未命名音频"}
                        </span>
                        <span className="block text-[11px] text-muted-foreground">
                          {sourceLabel(item.source)} · {formatDateTime(item.createdAt)}
                        </span>
                      </span>
                      <span className="shrink-0 text-xs text-muted-foreground">
                        {formatBytes(item.sizeBytes)}
                      </span>
                    </button>
                  </li>
                );
              })}
            </ul>
          )}

          {materials.hasNextPage ? (
            <button
              type="button"
              className="mt-3 text-xs text-primary disabled:opacity-50"
              disabled={materials.isFetchingNextPage}
              onClick={() => materials.fetchNextPage()}
            >
              {materials.isFetchingNextPage ? "加载中…" : "加载更多"}
            </button>
          ) : null}
        </div>

        <DialogFooter>
          <span className="mr-auto self-center text-xs text-muted-foreground">
            已选 {draft.length}
            {kind === "image" ? ` / ${maxSelectable}` : ""}
          </span>
          <Button
            type="button"
            variant="outline"
            disabled={disabled}
            onClick={() => onOpenChange(false)}
          >
            取消
          </Button>
          <Button type="button" disabled={disabled} onClick={confirm}>
            确认选择
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
