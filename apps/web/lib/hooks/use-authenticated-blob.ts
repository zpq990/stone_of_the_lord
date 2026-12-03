"use client";

import { useEffect, useState } from "react";

import { useAuth } from "@/lib/auth/session";

interface BlobState {
  path: string;
  url?: string;
  error?: unknown;
}

export function useAuthenticatedBlobUrl(path?: string | null) {
  const { client } = useAuth();
  const [state, setState] = useState<BlobState | null>(null);

  useEffect(() => {
    if (!path) return;
    let active = true;
    let objectUrl: string | undefined;
    const controller = new AbortController();

    void client
      .blob(path, { signal: controller.signal })
      .then((blob) => {
        if (!active) return;
        objectUrl = URL.createObjectURL(blob);
        setState({ path, url: objectUrl });
      })
      .catch((caught: unknown) => {
        if (!active) return;
        if (caught instanceof Error && caught.name === "AbortError") return;
        setState({ path, error: caught });
      });

    return () => {
      active = false;
      controller.abort();
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [client, path]);

  const current = state && state.path === path ? state : null;
  return { url: current?.url, error: current?.error ?? null };
}
