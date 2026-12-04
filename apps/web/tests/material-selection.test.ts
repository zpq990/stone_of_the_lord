import { describe, expect, it } from "vitest";

import { mergeMediaSelection } from "@/lib/api/uploads";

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
});
