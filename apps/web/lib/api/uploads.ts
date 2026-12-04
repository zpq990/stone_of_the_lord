import type { FileMeta } from "@/lib/api/aliases";
import type { ApiClient } from "@/lib/api/client";

export type MediaUploadStage = "uploading-images" | "uploading-audio";

function formFor(file: File): FormData {
  const formData = new FormData();
  formData.append("file", file, file.name);
  return formData;
}

export async function uploadFile(client: ApiClient, file: File): Promise<string> {
  const meta = await client.upload<FileMeta>("/api/v1/files", formFor(file));
  return meta.id;
}

export function mergeMediaSelection({
  libraryImageIds = [],
  uploadedImageIds = [],
  libraryAudioId,
  uploadedAudioId,
}: {
  libraryImageIds?: string[];
  uploadedImageIds?: string[];
  libraryAudioId?: string;
  uploadedAudioId?: string;
}): { imageMaterialIds: string[]; audioMaterialId?: string } {
  return {
    imageMaterialIds: [...libraryImageIds, ...uploadedImageIds].slice(0, 10),
    audioMaterialId: libraryAudioId ?? uploadedAudioId,
  };
}

export function pickRecentMaterials(
  items: FileMeta[],
  excludedIds: Iterable<string>,
  wanted: number,
): FileMeta[] {
  if (wanted <= 0) return [];
  const excluded = new Set(excludedIds);
  return items
    .filter((item) => !excluded.has(item.id))
    .slice(0, wanted);
}

export async function uploadMedia(
  client: ApiClient,
  images: File[],
  audio: File | null,
  onStage: (stage: MediaUploadStage) => void,
): Promise<{ imageMaterialIds: string[]; audioMaterialId?: string }> {
  const imageMaterialIds: string[] = [];
  if (images.length > 0) {
    onStage("uploading-images");
    for (const image of images) {
      imageMaterialIds.push(await uploadFile(client, image));
    }
  }
  let audioMaterialId: string | undefined;
  if (audio) {
    onStage("uploading-audio");
    audioMaterialId = await uploadFile(client, audio);
  }
  return { imageMaterialIds, audioMaterialId };
}
