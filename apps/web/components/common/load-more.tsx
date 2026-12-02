"use client";

import { Loader2 } from "lucide-react";

import { Button } from "@/components/ui/button";

export function LoadMore({
  hasNextPage,
  loading,
  onClick,
}: {
  hasNextPage: boolean;
  loading: boolean;
  onClick: () => void;
}) {
  if (!hasNextPage) return null;
  return (
    <div className="flex justify-center pt-2">
      <Button variant="outline" size="sm" disabled={loading} onClick={onClick}>
        {loading ? <Loader2 className="size-3.5 animate-spin" /> : null}
        {loading ? "加载中…" : "加载更多"}
      </Button>
    </div>
  );
}
