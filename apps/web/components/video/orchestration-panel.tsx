"use client";

import { useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { useForm, useWatch } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import {
  Images,
  ImagePlus,
  Loader2,
  Music,
  Sparkles,
  Users,
  X,
} from "lucide-react";

import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { ModelSelect } from "@/components/generation/model-select";
import { AuthenticatedImage } from "@/components/video/authenticated-media";
import {
  CustomerMultiSelect,
  type SelectedCustomer,
} from "@/components/video/customer-multi-select";
import { MaterialPicker } from "@/components/video/material-picker";
import {
  VisitRecordPicker,
  type VisitMode,
} from "@/components/video/visit-record-picker";
import type { FileMeta, FileMetaPage } from "@/lib/api/aliases";
import { useAuth } from "@/lib/auth/session";
import { useOrchestrationSubmission } from "@/lib/hooks/use-orchestration-run";
import {
  orchestrationFormSchema,
  validateMediaSelection,
  validateOrchestrationSelection,
  validateVideoFiles,
  type OrchestrationFormValues,
} from "@/lib/validators";

const MAX_IMAGES = 10;
const AUTO_SELECT_COUNT = 5;

export function OrchestrationPanel({
  initialCustomers = [],
}: {
  initialCustomers?: SelectedCustomer[];
}) {
  const router = useRouter();
  const { client } = useAuth();
  const submission = useOrchestrationSubmission();
  const [customers, setCustomers] =
    useState<SelectedCustomer[]>(initialCustomers);
  const [visitMode, setVisitMode] = useState<VisitMode>("auto");
  const [visitIds, setVisitIds] = useState<string[]>([]);
  const [existingImages, setExistingImages] = useState<FileMeta[]>([]);
  const [existingAudio, setExistingAudio] = useState<FileMeta | null>(null);
  const [images, setImages] = useState<File[]>([]);
  const [audio, setAudio] = useState<File | null>(null);
  const [imagePickerOpen, setImagePickerOpen] = useState(false);
  const [audioPickerOpen, setAudioPickerOpen] = useState(false);
  const [autoSelecting, setAutoSelecting] = useState(false);
  const [fileError, setFileError] = useState<string | null>(null);
  const imageInputRef = useRef<HTMLInputElement>(null);
  const audioInputRef = useRef<HTMLInputElement>(null);

  const {
    control,
    register,
    handleSubmit,
    setValue,
    formState: { errors },
  } = useForm<OrchestrationFormValues>({
    resolver: zodResolver(orchestrationFormSchema),
    defaultValues: { brief: "", visitLimitPerCustomer: 5, model: "" },
  });
  const model = useWatch({ control, name: "model", defaultValue: "" });
  const visitLimit = useWatch({
    control,
    name: "visitLimitPerCustomer",
    defaultValue: 5,
  });

  function onPickImages(files: FileList | null) {
    if (!files) return;
    const room = MAX_IMAGES - existingImages.length - images.length;
    if (room <= 0) {
      setFileError(`最多选择 ${MAX_IMAGES} 张图片`);
      if (imageInputRef.current) imageInputRef.current.value = "";
      return;
    }
    const incoming = Array.from(files);
    setFileError(
      incoming.length > room ? `最多还能添加 ${room} 张图片，已自动截断` : null,
    );
    setImages((current) => {
      const uploadRoom = Math.max(
        0,
        MAX_IMAGES - existingImages.length - current.length,
      );
      return [...current, ...incoming.slice(0, uploadRoom)].slice(
        0,
        Math.max(0, MAX_IMAGES - existingImages.length),
      );
    });
    if (imageInputRef.current) imageInputRef.current.value = "";
  }

  function onPickAudio(files: FileList | null) {
    if (!files || files.length === 0) return;
    setFileError(null);
    setAudio(files[0]);
    setExistingAudio(null);
    if (audioInputRef.current) audioInputRef.current.value = "";
  }

  async function autoSelectRecentImages() {
    const room = MAX_IMAGES - existingImages.length - images.length;
    if (room <= 0) {
      setFileError(`最多选择 ${MAX_IMAGES} 张图片`);
      return;
    }
    const wanted = Math.min(AUTO_SELECT_COUNT, room);
    setAutoSelecting(true);
    setFileError(null);
    try {
      const page = await client.get<FileMetaPage>("/api/v1/files", {
        query: { type: "image", limit: MAX_IMAGES },
      });
      const chosenIds = new Set(existingImages.map((item) => item.id));
      const picks = page.items
        .filter((item) => !chosenIds.has(item.id))
        .slice(0, wanted);
      if (picks.length === 0) {
        setFileError("素材库没有更多可用图片");
        return;
      }
      setExistingImages((current) => [...current, ...picks].slice(0, MAX_IMAGES));
    } catch {
      setFileError("读取素材库失败，请稍后重试");
    } finally {
      setAutoSelecting(false);
    }
  }

  function onCustomersChange(next: SelectedCustomer[]) {
    setCustomers(next);
    const ids = new Set(next.map((item) => item.id));
    setVisitIds((current) => current.filter((id) => ids.has(id)));
  }

  async function onSubmit(values: OrchestrationFormValues) {
    const selectionError = validateOrchestrationSelection(
      customers.map((item) => item.id),
      visitMode === "manual" ? visitIds : null,
    );
    if (selectionError) {
      setFileError(selectionError);
      return;
    }
    const fileValidation = validateVideoFiles(images, audio, {
      requireImages: false,
    });
    if (fileValidation) {
      setFileError(fileValidation);
      return;
    }
    const mediaValidation = validateMediaSelection(
      existingImages.length + images.length,
      MAX_IMAGES,
    );
    if (mediaValidation) {
      setFileError(mediaValidation);
      return;
    }
    const created = await submission.submit({
      brief: values.brief.trim(),
      customerCardIds: customers.map((item) => item.id),
      visitRecordIds: visitMode === "auto" ? null : visitIds,
      visitLimitPerCustomer: values.visitLimitPerCustomer,
      images,
      audio,
      imageMaterialIds: existingImages.map((item) => item.id),
      audioMaterialId: existingAudio?.id,
      model: values.model || undefined,
    });
    if (created) router.push(`/video/runs/${created.runId}`);
  }

  const busy = submission.isSubmitting;

  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2 text-base">
          <Users className="size-4 text-muted-foreground" />
          用客户数据生成口播视频
        </CardTitle>
        <CardDescription>
          选择客户与拜访记录，系统读取资料写入脚本，再结合素材库或上传图片合成成片。
        </CardDescription>
      </CardHeader>
      <CardContent>
        <form className="space-y-4" onSubmit={handleSubmit(onSubmit)}>
          <div>
            <Label htmlFor="orchestration-brief" className="mb-1.5">
              视频主题 / 要求（可选）
            </Label>
            <Textarea
              id="orchestration-brief"
              rows={3}
              maxLength={2000}
              placeholder="例如：根据本周拜访记录做一段客户回访口播，语气亲切"
              disabled={busy}
              aria-invalid={Boolean(errors.brief)}
              {...register("brief")}
            />
          </div>

          <CustomerMultiSelect
            selected={customers}
            onChange={onCustomersChange}
            disabled={busy}
          />

          <VisitRecordPicker
            customers={customers}
            mode={visitMode}
            onModeChange={setVisitMode}
            limit={visitLimit}
            onLimitChange={(value) => setValue("visitLimitPerCustomer", value)}
            selectedIds={visitIds}
            onChange={setVisitIds}
            disabled={busy}
          />

          <div className="space-y-2">
            <div className="flex items-center justify-between">
              <Label>图片素材（1–10 张）</Label>
              <span className="text-xs text-muted-foreground">
                已选 {existingImages.length + images.length} / {MAX_IMAGES} ·
                首图决定成片尺寸
              </span>
            </div>
            <input
              ref={imageInputRef}
              type="file"
              accept="image/png,image/jpeg,image/webp"
              multiple
              className="hidden"
              onChange={(event) => onPickImages(event.target.files)}
            />
            <div className="flex flex-wrap gap-2">
              <Button
                type="button"
                variant="outline"
                size="sm"
                disabled={busy}
                onClick={() => imageInputRef.current?.click()}
              >
                <ImagePlus className="size-4" />
                添加图片
              </Button>
              <Button
                type="button"
                variant="outline"
                size="sm"
                disabled={busy}
                onClick={() => setImagePickerOpen(true)}
              >
                <Images className="size-4" />
                从素材库选择
              </Button>
              <Button
                type="button"
                variant="ghost"
                size="sm"
                disabled={
                  busy ||
                  autoSelecting ||
                  existingImages.length + images.length >= MAX_IMAGES
                }
                onClick={() => void autoSelectRecentImages()}
              >
                {autoSelecting ? (
                  <Loader2 className="size-4 animate-spin" />
                ) : (
                  <Sparkles className="size-4" />
                )}
                自动选最近{" "}
                {Math.min(
                  AUTO_SELECT_COUNT,
                  MAX_IMAGES - existingImages.length - images.length,
                )}{" "}
                张
              </Button>
            </div>
            {existingImages.length > 0 ? (
              <ul className="space-y-1.5">
                {existingImages.map((item, index) => (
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
                      disabled={busy}
                      onClick={() =>
                        setExistingImages((current) =>
                          current.filter((selected) => selected.id !== item.id),
                        )
                      }
                    >
                      <X className="size-4 text-muted-foreground" />
                    </button>
                  </li>
                ))}
              </ul>
            ) : null}
            {images.length > 0 ? (
              <ul className="space-y-1.5">
                {images.map((image, index) => (
                  <li
                    key={`${image.name}-${index}`}
                    className="flex items-center gap-2 rounded-md border px-2.5 py-1.5 text-sm"
                  >
                    <span className="text-xs text-muted-foreground">
                      {existingImages.length + index === 0 ? "首图" : "上传"}
                    </span>
                    <span className="min-w-0 flex-1 truncate">{image.name}</span>
                    <button
                      type="button"
                      aria-label={`移除 ${image.name}`}
                      disabled={busy}
                      onClick={() =>
                        setImages((current) =>
                          current.filter((_, item) => item !== index),
                        )
                      }
                    >
                      <X className="size-4 text-muted-foreground" />
                    </button>
                  </li>
                ))}
              </ul>
            ) : null}
          </div>

          <div className="space-y-2">
            <Label>配音音频（可选）</Label>
            <input
              ref={audioInputRef}
              type="file"
              accept="audio/mpeg,audio/wav,audio/x-wav,audio/mp4,audio/ogg,audio/flac,audio/aac"
              className="hidden"
              onChange={(event) => onPickAudio(event.target.files)}
            />
            <div className="flex flex-wrap items-center gap-2">
              <Button
                type="button"
                variant="outline"
                size="sm"
                disabled={busy}
                onClick={() => audioInputRef.current?.click()}
              >
                <Music className="size-4" />
                添加音频
              </Button>
              <Button
                type="button"
                variant="outline"
                size="sm"
                disabled={busy}
                onClick={() => setAudioPickerOpen(true)}
              >
                <Images className="size-4" />
                从素材库选择
              </Button>
              {audio ? (
                <span className="flex items-center gap-2 rounded-md border px-2.5 py-1.5 text-sm">
                  <span className="max-w-48 truncate">{audio.name}</span>
                  <button
                    type="button"
                    aria-label="移除音频"
                    disabled={busy}
                    onClick={() => setAudio(null)}
                  >
                    <X className="size-4 text-muted-foreground" />
                  </button>
                </span>
              ) : existingAudio ? (
                <span className="flex items-center gap-2 rounded-md border px-2.5 py-1.5 text-sm">
                  <Music className="size-4 shrink-0 text-muted-foreground" />
                  <span className="max-w-48 truncate">
                    {existingAudio.filename ?? "未命名音频"}
                  </span>
                  <button
                    type="button"
                    aria-label="移除音频"
                    disabled={busy}
                    onClick={() => setExistingAudio(null)}
                  >
                    <X className="size-4 text-muted-foreground" />
                  </button>
                </span>
              ) : (
                <span className="text-xs text-muted-foreground">
                  无音频时每张图 3 秒、静音
                </span>
              )}
            </div>
          </div>

          <div>
            <Label htmlFor="orchestration-model" className="mb-1.5">
              脚本模型
            </Label>
            <ModelSelect
              intent="video"
              value={model ?? ""}
              onChange={(value) => setValue("model", value)}
              disabled={busy}
            />
          </div>

          {fileError ? <p className="text-xs text-destructive">{fileError}</p> : null}
          {submission.error ? (
            <p className="text-xs text-destructive">{submission.error.message}</p>
          ) : null}

          <Button type="submit" disabled={busy}>
            {busy ? (
              <Loader2 className="size-4 animate-spin" />
            ) : (
              <Users className="size-4" />
            )}
            {submission.stage === "uploading-images"
              ? "上传图片中…"
              : submission.stage === "uploading-audio"
                ? "上传音频中…"
                : submission.stage === "creating"
                  ? "创建编排任务中…"
                  : "创建编排任务"}
          </Button>
        </form>
      </CardContent>
      {imagePickerOpen ? (
        <MaterialPicker
          kind="image"
          open={imagePickerOpen}
          onOpenChange={setImagePickerOpen}
          selected={existingImages}
          maxSelectable={MAX_IMAGES - images.length}
          onConfirm={setExistingImages}
          disabled={busy}
        />
      ) : null}
      {audioPickerOpen ? (
        <MaterialPicker
          kind="audio"
          open={audioPickerOpen}
          onOpenChange={setAudioPickerOpen}
          selected={existingAudio ? [existingAudio] : []}
          maxSelectable={1}
          onConfirm={(items) => {
            setExistingAudio(items[0] ?? null);
            setAudio(null);
          }}
          disabled={busy}
        />
      ) : null}
    </Card>
  );
}
