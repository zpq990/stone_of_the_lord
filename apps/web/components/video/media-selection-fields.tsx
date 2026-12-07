"use client";

import { useRef } from "react";
import {
  Images,
  ImagePlus,
  Loader2,
  Music,
  Sparkles,
  X,
} from "lucide-react";

import { Button } from "@/components/ui/button";
import { Label } from "@/components/ui/label";
import { AuthenticatedImage } from "@/components/video/authenticated-media";
import { MaterialPicker } from "@/components/video/material-picker";
import type { MediaSelectionController } from "@/lib/hooks/use-media-selection";

export function MediaSelectionFields({
  selection,
  disabled = false,
  tts = false,
  showImages = true,
}: {
  selection: MediaSelectionController;
  disabled?: boolean;
  tts?: boolean;
  showImages?: boolean;
}) {
  const imageInputRef = useRef<HTMLInputElement>(null);
  const audioInputRef = useRef<HTMLInputElement>(null);
  const autoCount = Math.min(
    selection.autoSelectCount,
    selection.remainingImages,
  );

  return (
    <>
      {showImages ? (
        <div className="space-y-2">
        <div className="flex items-center justify-between gap-2">
          <Label>图片素材（0–{selection.maxImages} 张，可留空）</Label>
          <span className="text-xs text-muted-foreground">
            {selection.totalImages === 0
              ? "未选图片时自动挑选，首张自动图决定成片尺寸"
              : `已选 ${selection.totalImages} / ${selection.maxImages} · 首图决定成片尺寸`}
          </span>
        </div>
        <input
          ref={imageInputRef}
          type="file"
          accept="image/png,image/jpeg,image/webp"
          multiple
          className="hidden"
          onChange={(event) => {
            selection.onPickImages(event.target.files);
            event.target.value = "";
          }}
        />
        <div className="flex flex-wrap items-center gap-2">
          <Button
            type="button"
            variant="outline"
            size="sm"
            disabled={disabled}
            onClick={() => imageInputRef.current?.click()}
          >
            <ImagePlus className="size-4" />
            添加图片
          </Button>
          <Button
            type="button"
            variant="outline"
            size="sm"
            disabled={disabled || selection.remainingImages <= 0}
            onClick={() => selection.setImagePickerOpen(true)}
          >
            <Images className="size-4" />
            从素材库选择
          </Button>
          <Button
            type="button"
            variant="ghost"
            size="sm"
            disabled={
              disabled || selection.autoSelecting || selection.remainingImages <= 0
            }
            onClick={() => void selection.autoSelectRecentImages()}
          >
            {selection.autoSelecting ? (
              <Loader2 className="size-4 animate-spin" />
            ) : (
              <Sparkles className="size-4" />
            )}
            {selection.remainingImages > 0
              ? `自动选最近 ${autoCount} 张`
              : "已选满"}
          </Button>
        </div>
        {selection.libraryImages.length > 0 && selection.images.length > 0 ? (
          <p className="text-xs text-muted-foreground">
            素材库图片按选择顺序排在本地图片之前。
          </p>
        ) : null}
        <p className="text-xs text-muted-foreground">
          未选满时，系统会在脚本生成后按脚本内容从素材库挑选并排序；用户选择的图片始终排在前面。
        </p>
        {selection.libraryImages.length > 0 ? (
          <ul className="space-y-1.5">
            {selection.libraryImages.map((item, index) => (
              <li
                key={item.id}
                className="flex items-center gap-2 rounded-md border px-2.5 py-1.5 text-sm"
              >
                <span className="text-xs text-muted-foreground">
                  {index === 0 ? "首图" : "素材"}
                </span>
                <AuthenticatedImage
                  path={item.downloadUrl}
                  alt={item.filename ?? "素材图片"}
                  className="h-8 w-12 shrink-0 rounded object-cover"
                />
                <span className="min-w-0 flex-1 truncate">
                  {item.filename ?? "未命名图片"}
                </span>
                <button
                  type="button"
                  aria-label={`移除 ${item.filename ?? "素材图片"}`}
                  disabled={disabled}
                  onClick={() => selection.removeLibraryImage(item.id)}
                >
                  <X className="size-4 text-muted-foreground" />
                </button>
              </li>
            ))}
          </ul>
        ) : null}
        {selection.images.length > 0 ? (
          <ul className="space-y-1.5">
            {selection.images.map((image, index) => (
              <li
                key={`${image.name}-${index}`}
                className="flex items-center gap-2 rounded-md border px-2.5 py-1.5 text-sm"
              >
                <span className="text-xs text-muted-foreground">
                  {selection.libraryImages.length + index === 0
                    ? "首图"
                    : "上传"}
                </span>
                <span className="min-w-0 flex-1 truncate">{image.name}</span>
                <button
                  type="button"
                  aria-label={`移除 ${image.name}`}
                  disabled={disabled}
                  onClick={() => selection.removeImage(index)}
                >
                  <X className="size-4 text-muted-foreground" />
                </button>
              </li>
            ))}
          </ul>
        ) : null}
      </div>
      ) : null}

      <div className="space-y-2">
        <Label>配音音频（可选）</Label>
        <input
          ref={audioInputRef}
          type="file"
          accept="audio/mpeg,audio/wav,audio/x-wav,audio/mp4,audio/ogg,audio/flac,audio/aac"
          className="hidden"
          onChange={(event) => {
            selection.onPickAudio(event.target.files);
            event.target.value = "";
          }}
        />
        <div className="flex flex-wrap items-center gap-2">
          <Button
            type="button"
            variant="outline"
            size="sm"
            disabled={disabled}
            onClick={() => audioInputRef.current?.click()}
          >
            <Music className="size-4" />
            添加音频
          </Button>
          <Button
            type="button"
            variant="outline"
            size="sm"
            disabled={disabled}
            onClick={() => selection.setAudioPickerOpen(true)}
          >
            <Images className="size-4" />
            从素材库选择
          </Button>
          {selection.audio ? (
            <span className="flex items-center gap-2 rounded-md border px-2.5 py-1.5 text-sm">
              <span className="max-w-48 truncate">{selection.audio.name}</span>
              <button
                type="button"
                aria-label="移除音频"
                disabled={disabled}
                onClick={selection.clearAudio}
              >
                <X className="size-4 text-muted-foreground" />
              </button>
            </span>
          ) : selection.libraryAudio ? (
            <span className="flex items-center gap-2 rounded-md border px-2.5 py-1.5 text-sm">
              <Music className="size-4 shrink-0 text-muted-foreground" />
              <span className="max-w-48 truncate">
                {selection.libraryAudio.filename ?? "未命名音频"}
              </span>
              <button
                type="button"
                aria-label="移除音频"
                disabled={disabled}
                onClick={selection.clearAudio}
              >
                <X className="size-4 text-muted-foreground" />
              </button>
            </span>
          ) : (
            <span className="text-xs text-muted-foreground">
              {tts
                ? "未上传配音，将按脚本自动生成 TTS 配音"
                : "无音频时每张图 3 秒、静音"}
            </span>
          )}
        </div>
      </div>

      {selection.error ? (
        <p className="text-xs text-destructive">{selection.error}</p>
      ) : null}

      {showImages && selection.imagePickerOpen ? (
        <MaterialPicker
          kind="image"
          open={selection.imagePickerOpen}
          onOpenChange={selection.setImagePickerOpen}
          selected={selection.libraryImages}
          maxSelectable={Math.max(
            0,
            selection.maxImages - selection.images.length,
          )}
          onConfirm={selection.onConfirmLibraryImages}
          disabled={disabled}
        />
      ) : null}
      {selection.audioPickerOpen ? (
        <MaterialPicker
          kind="audio"
          open={selection.audioPickerOpen}
          onOpenChange={selection.setAudioPickerOpen}
          selected={selection.libraryAudio ? [selection.libraryAudio] : []}
          maxSelectable={1}
          onConfirm={selection.onConfirmLibraryAudio}
          disabled={disabled}
        />
      ) : null}
    </>
  );
}
