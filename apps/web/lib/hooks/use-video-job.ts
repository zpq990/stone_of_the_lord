"use client";

import { useCallback, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";

import type {
  FileMeta,
  VideoJobCreated,
  VideoJobDetail,
} from "@/lib/api/aliases";
import { isApiError } from "@/lib/api/client";
import { useAuth } from "@/lib/auth/session";

export type VideoSubmissionStage =
  | "idle"
  | "uploading-images"
  | "uploading-audio"
  | "creating";

export interface VideoSubmissionInput {
  brief: string;
  images: File[];
  audio: File | null;
  model?: string;
}

export interface VideoSubmissionError {
  code: string;
  message: string;
  retryable?: boolean;
}

function toSubmissionError(error: unknown): VideoSubmissionError {
  if (isApiError(error)) {
    let message = error.message;
    if (Array.isArray(error.details) && error.details.length > 0) {
      const first = error.details[0] as { message?: unknown };
      if (typeof first.message === "string") message = first.message;
    }
    return {
      code: error.code,
      message,
      retryable: error.code === "rate_limited" || error.code === "service_unavailable",
    };
  }
  return { code: "unknown_error", message: "提交失败，请稍后重试" };
}

function fileForm(file: File): FormData {
  const formData = new FormData();
  formData.append("file", file, file.name);
  return formData;
}

async function uploadOne(
  client: ReturnType<typeof useAuth>["client"],
  file: File,
): Promise<string> {
  const meta = await client.upload<FileMeta>("/api/v1/files", fileForm(file));
  return meta.id;
}

export function useVideoSubmission() {
  const { client } = useAuth();
  const queryClient = useQueryClient();
  const [stage, setStage] = useState<VideoSubmissionStage>("idle");
  const [error, setError] = useState<VideoSubmissionError | null>(null);

  const submit = useCallback(
    async (input: VideoSubmissionInput): Promise<VideoJobCreated | null> => {
      setError(null);
      try {
        const imageMaterialIds: string[] = [];
        setStage("uploading-images");
        for (const image of input.images) {
          imageMaterialIds.push(await uploadOne(client, image));
        }

        let audioMaterialId: string | undefined;
        if (input.audio) {
          setStage("uploading-audio");
          audioMaterialId = await uploadOne(client, input.audio);
        }

        setStage("creating");
        const created = await client.post<VideoJobCreated>(
          "/api/v1/agents/video/jobs",
          {
            brief: input.brief,
            imageMaterialIds,
            audioMaterialId,
            model: input.model || undefined,
          },
        );
        void queryClient.invalidateQueries({ queryKey: ["video"] });
        return created;
      } catch (caught) {
        setError(toSubmissionError(caught));
        return null;
      } finally {
        setStage("idle");
      }
    },
    [client, queryClient],
  );

  return {
    submit,
    stage,
    error,
    isSubmitting: stage !== "idle",
    resetError: () => setError(null),
  };
}

export function useVideoJob(id: string | undefined) {
  const { client } = useAuth();
  return useQuery({
    queryKey: ["video", "detail", id],
    queryFn: ({ signal }) =>
      client.get<VideoJobDetail>(`/api/v1/agents/video/jobs/${id}`, { signal }),
    enabled: Boolean(id),
    staleTime: 0,
    refetchInterval: (query) => {
      const status = query.state.data?.status;
      return status === "queued" || status === "running" ? 1500 : false;
    },
  });
}
