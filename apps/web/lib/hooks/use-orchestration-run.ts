"use client";

import { useCallback, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { newIdempotencyKey } from "@/lib/api/client";
import type {
  OrchestrationRun,
  OrchestrationRunCreated,
  OrchestrationRunDetail,
} from "@/lib/api/aliases";
import { mergeMediaSelection, uploadMedia } from "@/lib/api/uploads";
import { useAuth } from "@/lib/auth/session";
import {
  toSubmissionError,
  type VideoSubmissionError,
} from "@/lib/hooks/use-video-job";

export type OrchestrationStage =
  | "idle"
  | "uploading-images"
  | "uploading-audio"
  | "creating";

export interface OrchestrationSubmissionInput {
  brief: string;
  customerCardIds: string[];
  visitRecordIds: string[] | null;
  visitLimitPerCustomer: number;
  images: File[];
  audio: File | null;
  imageMaterialIds?: string[];
  audioMaterialId?: string;
  imageSource?: "library" | "generate";
  model?: string;
  subtitles?: boolean;
  tts?: boolean;
  ttsVoice?: string;
  ttsRate?: string;
  storyboard?: boolean;
}

export function useOrchestrationSubmission() {
  const { client } = useAuth();
  const queryClient = useQueryClient();
  const [stage, setStage] = useState<OrchestrationStage>("idle");
  const [error, setError] = useState<VideoSubmissionError | null>(null);

  const submit = useCallback(
    async (
      input: OrchestrationSubmissionInput,
    ): Promise<OrchestrationRunCreated | null> => {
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
        const created = await client.post<OrchestrationRunCreated>(
          "/api/v1/agents/orchestration/runs",
          {
            brief: input.brief,
            customerCardIds: input.customerCardIds,
            visitRecordIds: input.visitRecordIds,
            visitLimitPerCustomer: input.visitLimitPerCustomer,
            imageSource: input.imageSource ?? "library",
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
        void queryClient.invalidateQueries({ queryKey: ["orchestration"] });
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

export function useOrchestrationRun(id: string | undefined) {
  const { client } = useAuth();
  return useQuery({
    queryKey: ["orchestration", "detail", id],
    queryFn: ({ signal }) =>
      client.get<OrchestrationRunDetail>(
        `/api/v1/agents/orchestration/runs/${id}`,
        { signal },
      ),
    enabled: Boolean(id),
    staleTime: 0,
    refetchInterval: (query) => {
      const status = query.state.data?.status;
      return status === "queued" || status === "running" ? 1500 : false;
    },
  });
}

export function useCancelOrchestrationRun(id: string | undefined) {
  const { client } = useAuth();
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: () =>
      client.post<OrchestrationRun>(
        `/api/v1/agents/orchestration/runs/${id}/cancel`,
        {},
      ),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["orchestration"] });
    },
  });
}

export function useRetryOrchestrationRun(id: string | undefined) {
  const { client } = useAuth();
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: () =>
      client.post<OrchestrationRunCreated>(
        `/api/v1/agents/orchestration/runs/${id}/retry`,
        {},
        { idempotencyKey: newIdempotencyKey() },
      ),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["orchestration"] });
    },
  });
}
