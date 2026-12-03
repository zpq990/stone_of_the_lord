"use client";

import { useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { useForm, useWatch } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import { ImagePlus, Loader2, Music, Users, X } from "lucide-react";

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
import {
  CustomerMultiSelect,
  type SelectedCustomer,
} from "@/components/video/customer-multi-select";
import {
  VisitRecordPicker,
  type VisitMode,
} from "@/components/video/visit-record-picker";
import { useOrchestrationSubmission } from "@/lib/hooks/use-orchestration-run";
import {
  orchestrationFormSchema,
  validateOrchestrationSelection,
  validateVideoFiles,
  type OrchestrationFormValues,
} from "@/lib/validators";

export function OrchestrationPanel({
  initialCustomers = [],
}: {
  initialCustomers?: SelectedCustomer[];
}) {
  const router = useRouter();
  const submission = useOrchestrationSubmission();
  const [customers, setCustomers] =
    useState<SelectedCustomer[]>(initialCustomers);
  const [visitMode, setVisitMode] = useState<VisitMode>("auto");
  const [visitIds, setVisitIds] = useState<string[]>([]);
  const [images, setImages] = useState<File[]>([]);
  const [audio, setAudio] = useState<File | null>(null);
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
    setFileError(null);
    setImages((current) => [...current, ...Array.from(files)].slice(0, 10));
    if (imageInputRef.current) imageInputRef.current.value = "";
  }

  function onPickAudio(files: FileList | null) {
    if (!files || files.length === 0) return;
    setFileError(null);
    setAudio(files[0]);
    if (audioInputRef.current) audioInputRef.current.value = "";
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
    const fileValidation = validateVideoFiles(images, audio);
    if (fileValidation) {
      setFileError(fileValidation);
      return;
    }
    const created = await submission.submit({
      brief: values.brief.trim(),
      customerCardIds: customers.map((item) => item.id),
      visitRecordIds: visitMode === "auto" ? null : visitIds,
      visitLimitPerCustomer: values.visitLimitPerCustomer,
      images,
      audio,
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
          选择客户与拜访记录，系统读取资料写入脚本，再结合上传图片合成成片。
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
              <span className="text-xs text-muted-foreground">首图决定成片尺寸</span>
            </div>
            <input
              ref={imageInputRef}
              type="file"
              accept="image/png,image/jpeg,image/webp"
              multiple
              className="hidden"
              onChange={(event) => onPickImages(event.target.files)}
            />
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
            {images.length > 0 ? (
              <ul className="space-y-1.5">
                {images.map((image, index) => (
                  <li
                    key={`${image.name}-${index}`}
                    className="flex items-center gap-2 rounded-md border px-2.5 py-1.5 text-sm"
                  >
                    <span className="text-xs text-muted-foreground">
                      {index === 0 ? "首图" : `${index + 1}`}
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
    </Card>
  );
}
