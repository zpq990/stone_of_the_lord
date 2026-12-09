import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook } from "@testing-library/react";
import type { ReactNode } from "react";
import { describe, expect, it, vi } from "vitest";

import { uploadMedia } from "@/lib/api/uploads";
import { useOrchestrationSubmission } from "@/lib/hooks/use-orchestration-run";

const { post } = vi.hoisted(() => ({ post: vi.fn() }));

vi.mock("@/lib/auth/session", () => ({
  useAuth: () => ({ client: { post } }),
}));

vi.mock("@/lib/api/uploads", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/lib/api/uploads")>();
  return { ...actual, uploadMedia: vi.fn() };
});

function wrapperFor(queryClient: QueryClient) {
  return function Wrapper({ children }: { children: ReactNode }) {
    return (
      <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>
    );
  };
}

describe("useOrchestrationSubmission", () => {
  it("sends imageSource=generate with an empty image list", async () => {
    vi.mocked(uploadMedia).mockResolvedValue({
      imageMaterialIds: [],
      audioMaterialId: "upload-audio",
    });
    post.mockResolvedValue({ runId: "run-1", taskId: "task-1" });
    const queryClient = new QueryClient();
    const { result } = renderHook(() => useOrchestrationSubmission(), {
      wrapper: wrapperFor(queryClient),
    });

    await act(async () => {
      const created = await result.current.submit({
        brief: "12 月客户回访回顾",
        customerCardIds: ["card-1"],
        visitRecordIds: null,
        visitLimitPerCustomer: 5,
        images: [],
        audio: new File(["audio"], "voice.mp3", { type: "audio/mpeg" }),
        imageSource: "generate",
        subtitles: true,
      });
      expect(created).toEqual({ runId: "run-1", taskId: "task-1" });
    });

    expect(post).toHaveBeenCalledWith("/api/v1/agents/orchestration/runs", {
      brief: "12 月客户回访回顾",
      customerCardIds: ["card-1"],
      visitRecordIds: null,
      visitLimitPerCustomer: 5,
      imageSource: "generate",
      imageMaterialIds: [],
      audioMaterialId: "upload-audio",
      model: undefined,
      subtitles: true,
      tts: false,
      storyboard: false,
    });
  });

  it("passes the selected TTS voice and rate", async () => {
    vi.mocked(uploadMedia).mockResolvedValue({
      imageMaterialIds: ["upload-1"],
      audioMaterialId: undefined,
    });
    post.mockClear();
    post.mockResolvedValue({ runId: "run-voice", taskId: "task-voice" });
    const queryClient = new QueryClient();
    const { result } = renderHook(() => useOrchestrationSubmission(), {
      wrapper: wrapperFor(queryClient),
    });

    await act(async () => {
      await result.current.submit({
        brief: "TTS voice",
        customerCardIds: ["card-1"],
        visitRecordIds: null,
        visitLimitPerCustomer: 5,
        images: [new File(["image"], "local.png", { type: "image/png" })],
        audio: null,
        tts: true,
        ttsVoice: "zh-CN-YunjianNeural",
        ttsRate: "-10%",
      });
    });

    expect(post).toHaveBeenCalledWith("/api/v1/agents/orchestration/runs", {
      brief: "TTS voice",
      customerCardIds: ["card-1"],
      visitRecordIds: null,
      visitLimitPerCustomer: 5,
      imageSource: "library",
      imageMaterialIds: ["upload-1"],
      audioMaterialId: undefined,
      model: undefined,
      subtitles: false,
      tts: true,
      ttsVoice: "zh-CN-YunjianNeural",
      ttsRate: "-10%",
      storyboard: false,
    });
  });

  it("defaults to imageSource=library for library images", async () => {
    vi.mocked(uploadMedia).mockResolvedValue({
      imageMaterialIds: [],
      audioMaterialId: undefined,
    });
    post.mockClear();
    post.mockResolvedValue({ runId: "run-2", taskId: "task-2" });
    const queryClient = new QueryClient();
    const { result } = renderHook(() => useOrchestrationSubmission(), {
      wrapper: wrapperFor(queryClient),
    });

    await act(async () => {
      await result.current.submit({
        brief: "素材库",
        customerCardIds: ["card-1"],
        visitRecordIds: [],
        visitLimitPerCustomer: 5,
        images: [],
        audio: null,
        imageMaterialIds: ["library-1"],
      });
    });

    expect(post).toHaveBeenCalledWith("/api/v1/agents/orchestration/runs", {
      brief: "素材库",
      customerCardIds: ["card-1"],
      visitRecordIds: [],
      visitLimitPerCustomer: 5,
      imageSource: "library",
      imageMaterialIds: ["library-1"],
      audioMaterialId: undefined,
      model: undefined,
      subtitles: false,
      tts: false,
      storyboard: false,
    });
  });
});
