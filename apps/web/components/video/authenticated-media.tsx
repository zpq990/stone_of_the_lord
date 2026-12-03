"use client";

/* eslint-disable @next/next/no-img-element */

import { useState } from "react";
import { Download, Loader2 } from "lucide-react";

import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { useAuthenticatedBlobUrl } from "@/lib/hooks/use-authenticated-blob";
import { useAuth } from "@/lib/auth/session";

export function AuthenticatedImage({
  path,
  alt,
  className,
}: {
  path: string;
  alt: string;
  className?: string;
}) {
  const { url } = useAuthenticatedBlobUrl(path);
  if (!url) return <Skeleton className={className ?? "h-24 w-full"} />;
  return <img src={url} alt={alt} className={className} />;
}

export function AuthenticatedVideo({ path }: { path: string }) {
  const { url } = useAuthenticatedBlobUrl(path);
  if (!url) return <Skeleton className="aspect-video w-full" />;
  return (
    <video
      controls
      src={url}
      className="w-full rounded-lg border bg-black"
    />
  );
}

export function AuthenticatedAudio({ path }: { path: string }) {
  const { url } = useAuthenticatedBlobUrl(path);
  if (!url) return <Skeleton className="h-10 w-full" />;
  return <audio controls src={url} className="w-full" />;
}

export function AuthenticatedDownload({
  path,
  filename,
}: {
  path: string;
  filename: string;
}) {
  const { client } = useAuth();
  const [busy, setBusy] = useState(false);

  async function download() {
    setBusy(true);
    try {
      const blob = await client.blob(path);
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement("a");
      anchor.href = url;
      anchor.download = filename;
      anchor.click();
      URL.revokeObjectURL(url);
    } finally {
      setBusy(false);
    }
  }

  return (
    <Button type="button" variant="outline" size="sm" onClick={() => void download()}>
      {busy ? (
        <Loader2 className="size-4 animate-spin" />
      ) : (
        <Download className="size-4" />
      )}
      下载成片
    </Button>
  );
}
