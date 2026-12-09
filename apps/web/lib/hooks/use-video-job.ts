"use client";

import { useCallback, useState } from "react";
import {
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";

import type {
  VideoJob,
  VideoJobCreated,
  VideoJobDetail,
} from "@/lib/api/aliases";
import { isApiError } from "@/lib/api/client";
import { mergeMediaSelection, uploadMedia } from "@/lib/api/uploads";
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
  imageMaterialIds?: string[];
  audioMaterialId?: string;
  model?: string;
  subtitles?: boolean;
  tts?: boolean;
  ttsVoice?: string;
  ttsRate?: string;
  storyboard?: boolean;
}

export interface VideoSubmissionError {
  code: string;
  message: string;
  retryable?: boolean;
}

export function toSubmissionError(error: unknown): VideoSubmissionError {
  if (isApiError(error)) {
    let message = error.message;
    if (Array.isArray(error.details) && error.details.length > 0) {
      const first = error.details[0] as { message?: unknown };
      if (typeof first.message === "string") message = first.message;
    }
    const reason =
      error.details && typeof error.details === "object"
        ? (error.details as { reason?: unknown }).reason
        : undefined;
    if (reason === "no_image_materials") {
      message = "素材库没有可用图片，请先上传或选择图片";
    } else if (reason === "no_images") {
      message = "请至少选择或上传 1 张图片";
    } else if (reason === "storage_quota_exceeded") {
      message = "上传空间不足，请清理素材后重试";
    } else if (reason === "file_content_mismatch") {
      message = "文件内容与类型不匹配，请检查文件";
    } else if (reason === "empty_file") {
      message = "不能上传空文件";
    }
    return {
      code: error.code,
      message,
      retryable: error.code === "rate_limited" || error.code === "service_unavailable",
    };
  }
  return { code: "unknown_error", message: "提交失败，请稍后重试" };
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
        const uploaded = await uploadMedia(
          client,
          input.images,
          input.audio,
          (next) => setStage(next),
        );
        const { imageMaterialIds, audioMaterialId } = mergeMediaSelection({
          libraryImageIds: input.imageMaterialIds,
          uploadedImageIds: uploaded.imageMaterialIds,
          libraryAudioId: input.audioMaterialId,
          uploadedAudioId: uploaded.audioMaterialId,
        });

        setStage("creating");
        const ttsEnabled = input.tts ?? false;
        const created = await client.post<VideoJobCreated>(
          "/api/v1/agents/video/jobs",
          {
            brief: input.brief,
            imageMaterialIds,
            audioMaterialId,
            model: input.model || undefined,
            subtitles: input.subtitles ?? false,
            tts: ttsEnabled,
            ttsVoice: ttsEnabled ? input.ttsVoice || undefined : undefined,
            ttsRate: ttsEnabled ? input.ttsRate || undefined : undefined,
            storyboard: input.storyboard ?? false,
          },
        );
        void queryClient.invalidateQueries({ queryKey: ["video"] });
        return created;
      } catch (caught) {
        setError(toSubmissionError(caught));
        return null;
      } finally {
        if (input.images.length > 0 || input.audio) {
          void queryClient.invalidateQueries({ queryKey: ["materials"] });
        }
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

export function useCancelVideoJob() {
  const { client } = useAuth();
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (id: string) =>
      client.post<VideoJob>(`/api/v1/agents/video/jobs/${id}/cancel`, {}),
    onSuccess: (job) => {
      queryClient.setQueryData<VideoJobDetail>(
        ["video", "detail", job.id],
        (current) => (current ? { ...current, ...job } : current),
      );
      void queryClient.invalidateQueries({ queryKey: ["video"] });
    },
  });
}
