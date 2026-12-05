import { act, renderHook } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import type { FileMeta, FileMetaPage } from "@/lib/api/aliases";
import { useMediaSelection } from "@/lib/hooks/use-media-selection";

const { get } = vi.hoisted(() => ({ get: vi.fn() }));

vi.mock("@/lib/auth/session", () => ({
  useAuth: () => ({ client: { get } }),
}));

function imageFile(name: string): File {
  return new File(["image"], name, { type: "image/png" });
}

function audioFile(name = "voice.mp3"): File {
  return new File(["audio"], name, { type: "audio/mpeg" });
}

function fileList(files: File[]): FileList {
  return files as unknown as FileList;
}

function material(id: string, type: "image" | "audio" = "image"): FileMeta {
  return {
    id,
    type,
    filename: `${id}.${type === "image" ? "png" : "mp3"}`,
    mimeType: type === "image" ? "image/png" : "audio/mpeg",
    sizeBytes: 100,
    checksum: id,
    source: "user_upload",
    downloadUrl: `/api/v1/files/${id}`,
    createdAt: "2026-12-04T08:00:00Z",
  };
}

describe("useMediaSelection", () => {
  it("caps library images plus uploads at the shared limit", () => {
    const { result } = renderHook(() => useMediaSelection());
    const library = Array.from({ length: 8 }, (_, index) =>
      material(`library-${index}`),
    );

    act(() => result.current.onConfirmLibraryImages(library));
    act(() =>
      result.current.onPickImages(
        fileList([imageFile("a.png"), imageFile("b.png"), imageFile("c.png")]),
      ),
    );

    expect(result.current.libraryImages).toHaveLength(8);
    expect(result.current.images).toHaveLength(2);
    expect(result.current.totalImages).toBe(10);
    expect(result.current.remainingImages).toBe(0);
    expect(result.current.error).toContain("最多还能添加 2 张图片");
  });

  it("allows an empty selection and accepts library-only selection", () => {
    const { result } = renderHook(() => useMediaSelection());

    expect(result.current.validate()).toBeNull();
    expect(result.current.toPayload()).toEqual({
      images: [],
      audio: null,
      imageMaterialIds: [],
      audioMaterialId: undefined,
    });

    act(() => result.current.onConfirmLibraryImages([material("library-1")]));
    act(() =>
      result.current.onConfirmLibraryAudio([material("audio-1", "audio")]),
    );

    expect(result.current.validate()).toBeNull();
    expect(result.current.toPayload()).toEqual({
      images: [],
      audio: null,
      imageMaterialIds: ["library-1"],
      audioMaterialId: "audio-1",
    });
  });

  it("keeps local and library audio mutually exclusive", () => {
    const { result } = renderHook(() => useMediaSelection());

    act(() =>
      result.current.onConfirmLibraryAudio([material("audio-1", "audio")]),
    );
    expect(result.current.libraryAudio?.id).toBe("audio-1");

    act(() => result.current.onPickAudio(fileList([audioFile()])));
    expect(result.current.audio?.name).toBe("voice.mp3");
    expect(result.current.libraryAudio).toBeNull();

    act(() =>
      result.current.onConfirmLibraryAudio([material("audio-2", "audio")]),
    );
    expect(result.current.audio).toBeNull();
    expect(result.current.libraryAudio?.id).toBe("audio-2");

    act(() => result.current.clearAudio());
    expect(result.current.audio).toBeNull();
    expect(result.current.libraryAudio).toBeNull();
  });

  it("auto selects recent images without duplicates and respects the limit", async () => {
    const page: FileMetaPage = {
      items: Array.from({ length: 8 }, (_, index) =>
        material(`recent-${index}`),
      ),
      nextCursor: null,
      hasMore: false,
    };
    get.mockResolvedValue(page);
    const { result } = renderHook(() => useMediaSelection());

    act(() => result.current.onConfirmLibraryImages([material("recent-0")]));

    await act(async () => {
      await result.current.autoSelectRecentImages();
    });

    expect(get).toHaveBeenCalledWith("/api/v1/files", {
      query: { type: "image", limit: 10 },
    });
    expect(result.current.libraryImages.map((item) => item.id)).toEqual([
      "recent-0",
      "recent-1",
      "recent-2",
      "recent-3",
      "recent-4",
      "recent-5",
    ]);
    expect(result.current.error).toBeNull();
  });

  it("reports when the library has no more images to auto select", async () => {
    get.mockResolvedValue({
      items: [material("recent-0")],
      nextCursor: null,
      hasMore: false,
    } satisfies FileMetaPage);
    const { result } = renderHook(() => useMediaSelection());

    act(() => result.current.onConfirmLibraryImages([material("recent-0")]));

    await act(async () => {
      await result.current.autoSelectRecentImages();
    });

    expect(result.current.error).toBe("素材库没有更多可用图片");
  });
});
