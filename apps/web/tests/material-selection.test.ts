import { describe, expect, it } from "vitest";

import type { FileMeta } from "@/lib/api/aliases";
import { mergeMediaSelection, pickRecentMaterials } from "@/lib/api/uploads";

function material(id: string): FileMeta {
  return {
    id,
    type: "image",
    filename: `${id}.png`,
    mimeType: "image/png",
    sizeBytes: 100,
    checksum: id,
    source: "user_upload",
    downloadUrl: `/api/v1/files/${id}`,
    createdAt: "2026-12-04T08:00:00Z",
  };
}

describe("mergeMediaSelection", () => {
  it("keeps library images first and appends uploads", () => {
    expect(
      mergeMediaSelection({
        libraryImageIds: ["library-1", "library-2"],
        uploadedImageIds: ["upload-1"],
      }),
    ).toEqual({
      imageMaterialIds: ["library-1", "library-2", "upload-1"],
      audioMaterialId: undefined,
    });
  });

  it("caps the combined image count at ten", () => {
    const library = Array.from({ length: 7 }, (_, index) => `library-${index}`);
    const uploads = Array.from({ length: 5 }, (_, index) => `upload-${index}`);
    expect(
      mergeMediaSelection({
        libraryImageIds: library,
        uploadedImageIds: uploads,
      }).imageMaterialIds,
    ).toHaveLength(10);
  });

  it("prefers library audio over an upload", () => {
    expect(
      mergeMediaSelection({
        libraryAudioId: "library-audio",
        uploadedAudioId: "uploaded-audio",
      }).audioMaterialId,
    ).toBe("library-audio");
    expect(
      mergeMediaSelection({ uploadedAudioId: "uploaded-audio" }).audioMaterialId,
    ).toBe("uploaded-audio");
  });

  it("passes library-only selections through unchanged", () => {
    expect(
      mergeMediaSelection({
        libraryImageIds: ["library-1", "library-2"],
        libraryAudioId: "library-audio",
      }),
    ).toEqual({
      imageMaterialIds: ["library-1", "library-2"],
      audioMaterialId: "library-audio",
    });
  });
});

describe("pickRecentMaterials", () => {
  const items = ["recent-1", "recent-2", "recent-3", "recent-4"].map(material);

  it("excludes already selected ids and keeps server order", () => {
    expect(
      pickRecentMaterials(items, ["recent-2"], 3).map((item) => item.id),
    ).toEqual(["recent-1", "recent-3", "recent-4"]);
  });

  it("caps the picks at the wanted count", () => {
    expect(pickRecentMaterials(items, [], 2)).toHaveLength(2);
  });

  it("returns nothing when there is no room or nothing left", () => {
    expect(pickRecentMaterials(items, [], 0)).toEqual([]);
    expect(
      pickRecentMaterials(items, items.map((item) => item.id), 5),
    ).toEqual([]);
  });
});
