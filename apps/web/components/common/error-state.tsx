"use client";

import { AlertTriangle, RotateCw } from "lucide-react";

import { Button } from "@/components/ui/button";
import { isApiError } from "@/lib/api/client";
import { cn } from "@/lib/utils";

function describeError(error: unknown): { message: string; traceId?: string } {
  if (isApiError(error)) {
    return { message: error.message, traceId: error.traceId };
  }
  if (error instanceof Error) {
    return { message: error.message };
  }
  return { message: "请求失败，请稍后重试" };
}

export function ErrorState({
  error,
  onRetry,
  className,
}: {
  error: unknown;
  onRetry?: () => void;
  className?: string;
}) {
  const { message, traceId } = describeError(error);

  return (
    <div
      className={cn(
        "flex flex-col items-start gap-3 rounded-xl border border-destructive/30 bg-destructive/5 p-5",
        className,
      )}
    >
      <div className="flex items-start gap-3">
        <AlertTriangle className="mt-0.5 size-4 text-destructive" />
        <div className="space-y-1">
          <p className="text-sm font-medium">加载失败</p>
          <p className="text-sm text-muted-foreground">{message}</p>
          {traceId ? (
            <p className="font-mono text-xs text-muted-foreground/70">
              trace: {traceId}
            </p>
          ) : null}
        </div>
      </div>
      {onRetry ? (
        <Button variant="outline" size="sm" onClick={onRetry}>
          <RotateCw className="size-3.5" />
          重试
        </Button>
      ) : null}
    </div>
  );
}
