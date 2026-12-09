import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook } from "@testing-library/react";
import type { ReactNode } from "react";
import { describe, expect, it, vi } from "vitest";

import { uploadMedia } from "@/lib/api/uploads";
import { ApiError } from "@/lib/api/client";
import { toSubmissionError, useCancelVideoJob, useVideoSubmission } from "@/lib/hooks/use-video-job";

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

describe("useVideoSubmission", () => {
  it("merges library materials before uploaded material ids", async () => {
    vi.mocked(uploadMedia).mockResolvedValue({
      imageMaterialIds: ["upload-1"],
      audioMaterialId: "upload-audio",
    });
    post.mockResolvedValue({ jobId: "job-1", taskId: "task-1" });
    const queryClient = new QueryClient();
    const invalidate = vi.spyOn(queryClient, "invalidateQueries");
    const { result } = renderHook(() => useVideoSubmission(), {
      wrapper: wrapperFor(queryClient),
    });

    await act(async () => {
      const created = await result.current.submit({
        brief: "素材库复用",
        images: [new File(["image"], "local.png", { type: "image/png" })],
        audio: new File(["audio"], "local.mp3", { type: "audio/mpeg" }),
        imageMaterialIds: ["library-1", "library-2"],
        audioMaterialId: "library-audio",
      });
      expect(created).toEqual({ jobId: "job-1", taskId: "task-1" });
    });

    expect(post).toHaveBeenCalledWith("/api/v1/agents/video/jobs", {
      brief: "素材库复用",
      imageMaterialIds: ["library-1", "library-2", "upload-1"],
      audioMaterialId: "library-audio",
      model: undefined,
      subtitles: false,
      tts: false,
      storyboard: false,
    });
    expect(invalidate).toHaveBeenCalledWith({ queryKey: ["materials"] });
  });

  it("passes the tts toggle to the create endpoint", async () => {
    vi.mocked(uploadMedia).mockResolvedValue({
      imageMaterialIds: ["upload-1"],
      audioMaterialId: undefined,
    });
    post.mockClear();
    post.mockResolvedValue({ jobId: "job-2", taskId: "task-2" });
    const queryClient = new QueryClient();
    const { result } = renderHook(() => useVideoSubmission(), {
      wrapper: wrapperFor(queryClient),
    });

    await act(async () => {
      await result.current.submit({
        brief: "TTS",
        images: [new File(["image"], "local.png", { type: "image/png" })],
        audio: null,
        tts: true,
        storyboard: true,
      });
    });

    expect(post).toHaveBeenCalledWith("/api/v1/agents/video/jobs", {
      brief: "TTS",
      imageMaterialIds: ["upload-1"],
      audioMaterialId: undefined,
      model: undefined,
      subtitles: false,
      tts: true,
      storyboard: true,
    });
  });

  it("passes the selected TTS voice and rate", async () => {
    vi.mocked(uploadMedia).mockResolvedValue({
      imageMaterialIds: ["upload-1"],
      audioMaterialId: undefined,
    });
    post.mockClear();
    post.mockResolvedValue({ jobId: "job-voice", taskId: "task-voice" });
    const queryClient = new QueryClient();
    const { result } = renderHook(() => useVideoSubmission(), {
      wrapper: wrapperFor(queryClient),
    });

    await act(async () => {
      await result.current.submit({
        brief: "TTS voice",
        images: [new File(["image"], "local.png", { type: "image/png" })],
        audio: null,
        tts: true,
        ttsVoice: "zh-CN-YunxiNeural",
        ttsRate: "+10%",
      });
    });

    expect(post).toHaveBeenCalledWith("/api/v1/agents/video/jobs", {
      brief: "TTS voice",
      imageMaterialIds: ["upload-1"],
      audioMaterialId: undefined,
      model: undefined,
      subtitles: false,
      tts: true,
      ttsVoice: "zh-CN-YunxiNeural",
      ttsRate: "+10%",
      storyboard: false,
    });
  });

  it("submits an empty image list so the server can auto-select", async () => {
    vi.mocked(uploadMedia).mockResolvedValue({
      imageMaterialIds: [],
      audioMaterialId: undefined,
    });
    post.mockClear();
    post.mockResolvedValue({ jobId: "job-3", taskId: "task-3" });
    const queryClient = new QueryClient();
    const invalidate = vi.spyOn(queryClient, "invalidateQueries");
    const { result } = renderHook(() => useVideoSubmission(), {
      wrapper: wrapperFor(queryClient),
    });

    await act(async () => {
      await result.current.submit({
        brief: "自动素材",
        images: [],
        audio: null,
      });
    });

    expect(post).toHaveBeenCalledWith("/api/v1/agents/video/jobs", {
      brief: "自动素材",
      imageMaterialIds: [],
      audioMaterialId: undefined,
      model: undefined,
      subtitles: false,
      tts: false,
      storyboard: false,
    });
    expect(invalidate).not.toHaveBeenCalledWith({ queryKey: ["materials"] });
  });
});

describe("useCancelVideoJob", () => {
  it("posts the cancel endpoint and invalidates video queries", async () => {
    post.mockClear();
    post.mockResolvedValue({ id: "job-1", status: "failed" });
    const queryClient = new QueryClient();
    const invalidate = vi.spyOn(queryClient, "invalidateQueries");
    const { result } = renderHook(() => useCancelVideoJob(), {
      wrapper: wrapperFor(queryClient),
    });

    await act(async () => {
      const job = await result.current.mutateAsync("job-1");
      expect(job.status).toBe("failed");
    });

    expect(post).toHaveBeenCalledWith(
      "/api/v1/agents/video/jobs/job-1/cancel",
      {},
    );
    expect(invalidate).toHaveBeenCalledWith({ queryKey: ["video"] });
  });
});

describe("toSubmissionError", () => {
  it("maps the no_image_materials reason to a Chinese message", () => {
    const error = new ApiError(400, "validation_error", "No usable image", {
      details: { reason: "no_image_materials" },
    });

    expect(toSubmissionError(error).message).toBe(
      "素材库没有可用图片，请先上传或选择图片",
    );
  });

  it("maps upload quota and content errors to Chinese messages", () => {
    const quota = new ApiError(413, "file_too_large", "quota", {
      details: { reason: "storage_quota_exceeded" },
    });
    const mismatch = new ApiError(400, "validation_error", "mismatch", {
      details: { reason: "file_content_mismatch" },
    });
    const empty = new ApiError(400, "validation_error", "empty", {
      details: { reason: "empty_file" },
    });

    expect(toSubmissionError(quota).message).toBe(
      "上传空间不足，请清理素材后重试",
    );
    expect(toSubmissionError(mismatch).message).toBe(
      "文件内容与类型不匹配，请检查文件",
    );
    expect(toSubmissionError(empty).message).toBe("不能上传空文件");
  });
});
