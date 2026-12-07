"use client";

import { useState } from "react";

import type { FileMeta, FileMetaPage } from "@/lib/api/aliases";
import { pickRecentMaterials } from "@/lib/api/uploads";
import { useAuth } from "@/lib/auth/session";
import {
  AUTO_SELECT_IMAGE_COUNT,
  MAX_VIDEO_IMAGES,
  validateMediaSelection,
  validateVideoFiles,
} from "@/lib/validators";

export interface MediaSelectionOptions {
  maxImages?: number;
  autoSelectCount?: number;
}

export interface MediaSelectionPayload {
  images: File[];
  audio: File | null;
  imageMaterialIds: string[];
  audioMaterialId?: string;
}

export interface MediaSelectionController {
  images: File[];
  audio: File | null;
  libraryImages: FileMeta[];
  libraryAudio: FileMeta | null;
  imagePickerOpen: boolean;
  audioPickerOpen: boolean;
  autoSelecting: boolean;
  error: string | null;
  totalImages: number;
  remainingImages: number;
  maxImages: number;
  autoSelectCount: number;
  setImagePickerOpen: (open: boolean) => void;
  setAudioPickerOpen: (open: boolean) => void;
  setError: (message: string | null) => void;
  onPickImages: (files: FileList | null) => void;
  onPickAudio: (files: FileList | null) => void;
  onConfirmLibraryImages: (items: FileMeta[]) => void;
  onConfirmLibraryAudio: (items: FileMeta[]) => void;
  removeImage: (index: number) => void;
  removeLibraryImage: (id: string) => void;
  clearImages: () => void;
  clearAudio: () => void;
  autoSelectRecentImages: () => Promise<void>;
  validate: () => string | null;
  toPayload: () => MediaSelectionPayload;
}

export function useMediaSelection({
  maxImages = MAX_VIDEO_IMAGES,
  autoSelectCount = AUTO_SELECT_IMAGE_COUNT,
}: MediaSelectionOptions = {}): MediaSelectionController {
  const { client } = useAuth();
  const [images, setImages] = useState<File[]>([]);
  const [audio, setAudio] = useState<File | null>(null);
  const [libraryImages, setLibraryImages] = useState<FileMeta[]>([]);
  const [libraryAudio, setLibraryAudio] = useState<FileMeta | null>(null);
  const [imagePickerOpen, setImagePickerOpen] = useState(false);
  const [audioPickerOpen, setAudioPickerOpen] = useState(false);
  const [autoSelecting, setAutoSelecting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const totalImages = libraryImages.length + images.length;
  const remainingImages = Math.max(0, maxImages - totalImages);

  function onPickImages(files: FileList | null) {
    if (!files) return;
    const room = maxImages - libraryImages.length - images.length;
    if (room <= 0) {
      setError(`最多选择 ${maxImages} 张图片`);
      return;
    }
    const incoming = Array.from(files);
    setError(
      incoming.length > room ? `最多还能添加 ${room} 张图片，已自动截断` : null,
    );
    setImages((current) => {
      const uploadRoom = Math.max(
        0,
        maxImages - libraryImages.length - current.length,
      );
      return [...current, ...incoming.slice(0, uploadRoom)].slice(
        0,
        Math.max(0, maxImages - libraryImages.length),
      );
    });
  }

  function onPickAudio(files: FileList | null) {
    if (!files || files.length === 0) return;
    setError(null);
    setAudio(files[0]);
    setLibraryAudio(null);
  }

  function onConfirmLibraryImages(items: FileMeta[]) {
    setLibraryImages(items.slice(0, Math.max(0, maxImages - images.length)));
    setError(null);
  }

  function onConfirmLibraryAudio(items: FileMeta[]) {
    setLibraryAudio(items[0] ?? null);
    setAudio(null);
    setError(null);
  }

  function removeImage(index: number) {
    setImages((current) => current.filter((_, item) => item !== index));
  }

  function removeLibraryImage(id: string) {
    setLibraryImages((current) =>
      current.filter((selected) => selected.id !== id),
    );
  }

  function clearImages() {
    setImages([]);
    setLibraryImages([]);
    setImagePickerOpen(false);
  }

  function clearAudio() {
    setAudio(null);
    setLibraryAudio(null);
  }

  async function autoSelectRecentImages() {
    const room = maxImages - libraryImages.length - images.length;
    if (room <= 0) {
      setError(`最多选择 ${maxImages} 张图片`);
      return;
    }
    const wanted = Math.min(autoSelectCount, room);
    setAutoSelecting(true);
    setError(null);
    try {
      const page = await client.get<FileMetaPage>("/api/v1/files", {
        query: { type: "image", limit: maxImages },
      });
      const picks = pickRecentMaterials(
        page.items,
        libraryImages.map((item) => item.id),
        wanted,
      );
      if (picks.length === 0) {
        setError("素材库没有更多可用图片");
        return;
      }
      setLibraryImages((current) =>
        [...current, ...picks].slice(0, maxImages),
      );
    } catch {
      setError("读取素材库失败，请稍后重试");
    } finally {
      setAutoSelecting(false);
    }
  }

  function validate(): string | null {
    const fileError = validateVideoFiles(images, audio, {
      requireImages: false,
    });
    if (fileError) return fileError;
    return validateMediaSelection(totalImages, maxImages);
  }

  function toPayload(): MediaSelectionPayload {
    return {
      images,
      audio,
      imageMaterialIds: libraryImages.map((item) => item.id),
      audioMaterialId: libraryAudio?.id,
    };
  }

  return {
    images,
    audio,
    libraryImages,
    libraryAudio,
    imagePickerOpen,
    audioPickerOpen,
    autoSelecting,
    error,
    totalImages,
    remainingImages,
    maxImages,
    autoSelectCount,
    setImagePickerOpen,
    setAudioPickerOpen,
    setError,
    onPickImages,
    onPickAudio,
    onConfirmLibraryImages,
    onConfirmLibraryAudio,
    removeImage,
    removeLibraryImage,
    clearImages,
    clearAudio,
    autoSelectRecentImages,
    validate,
    toPayload,
  };
}
