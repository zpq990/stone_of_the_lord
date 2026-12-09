"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { useForm, useWatch } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import { Loader2, FileText, Images, Users } from "lucide-react";

import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Checkbox } from "@/components/ui/checkbox";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { ModelSelect } from "@/components/generation/model-select";
import {
  CustomerMultiSelect,
  type SelectedCustomer,
} from "@/components/video/customer-multi-select";
import { MediaSelectionFields } from "@/components/video/media-selection-fields";
import { TTSVoiceFields } from "@/components/video/tts-voice-fields";
import {
  VisitRecordPicker,
  type VisitMode,
} from "@/components/video/visit-record-picker";
import { useMediaSelection } from "@/lib/hooks/use-media-selection";
import { useOrchestrationSubmission } from "@/lib/hooks/use-orchestration-run";
import {
  orchestrationFormSchema,
  validateOrchestrationSelection,
  type OrchestrationFormInput,
  type OrchestrationFormValues,
} from "@/lib/validators";

export function OrchestrationPanel({
  initialCustomers = [],
}: {
  initialCustomers?: SelectedCustomer[];
}) {
  const router = useRouter();
  const submission = useOrchestrationSubmission();
  const media = useMediaSelection();
  const [customers, setCustomers] =
    useState<SelectedCustomer[]>(initialCustomers);
  const [visitMode, setVisitMode] = useState<VisitMode>("auto");
  const [visitIds, setVisitIds] = useState<string[]>([]);
  const [imageSource, setImageSource] = useState<"library" | "generate">(
    "library",
  );
  const [formError, setFormError] = useState<string | null>(null);

  const {
    control,
    register,
    handleSubmit,
    setValue,
    formState: { errors },
  } = useForm<OrchestrationFormInput, unknown, OrchestrationFormValues>({
    resolver: zodResolver(orchestrationFormSchema),
    defaultValues: {
      brief: "",
      visitLimitPerCustomer: 5,
      model: "",
      subtitles: false,
      tts: false,
      ttsVoice: "",
      ttsRate: "",
      storyboard: false,
    },
  });
  const model = useWatch({ control, name: "model", defaultValue: "" });
  const subtitles = useWatch({
    control,
    name: "subtitles",
    defaultValue: false,
  });
  const tts = useWatch({ control, name: "tts", defaultValue: false });
  const ttsVoice = useWatch({
    control,
    name: "ttsVoice",
    defaultValue: "",
  });
  const ttsRate = useWatch({ control, name: "ttsRate", defaultValue: "" });
  const storyboard = useWatch({
    control,
    name: "storyboard",
    defaultValue: false,
  });
  const audioSelected = Boolean(media.audio || media.libraryAudio);
  const visitLimit = useWatch({
    control,
    name: "visitLimitPerCustomer",
    defaultValue: 5,
  });

  function onCustomersChange(next: SelectedCustomer[]) {
    setCustomers(next);
    const ids = new Set(next.map((item) => item.id));
    setVisitIds((current) => current.filter((id) => ids.has(id)));
  }

  function onImageSourceChange(next: "library" | "generate") {
    setImageSource(next);
    if (next === "generate") {
      media.clearImages();
      media.setError(null);
      setValue("storyboard", false);
    }
  }

  async function onSubmit(values: OrchestrationFormValues) {
    const selectionError = validateOrchestrationSelection(
      customers.map((item) => item.id),
      visitMode === "manual" ? visitIds : null,
    );
    if (selectionError) {
      setFormError(selectionError);
      return;
    }
    const mediaValidation = media.validate();
    if (mediaValidation) {
      media.setError(mediaValidation);
      return;
    }
    const mediaPayload = media.toPayload();
    const created = await submission.submit({
      brief: values.brief.trim(),
      customerCardIds: customers.map((item) => item.id),
      visitRecordIds: visitMode === "auto" ? null : visitIds,
      visitLimitPerCustomer: values.visitLimitPerCustomer,
      images: imageSource === "generate" ? [] : mediaPayload.images,
      audio: mediaPayload.audio,
      imageMaterialIds:
        imageSource === "generate" ? [] : mediaPayload.imageMaterialIds,
      audioMaterialId: mediaPayload.audioMaterialId,
      imageSource,
      model: values.model || undefined,
      subtitles: values.subtitles,
      tts: values.tts && !audioSelected,
      ttsVoice: values.tts && !audioSelected ? values.ttsVoice : undefined,
      ttsRate: values.tts && !audioSelected ? values.ttsRate : undefined,
      storyboard: values.storyboard && imageSource !== "generate",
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
          选择客户与拜访记录，系统读取资料写入脚本，再结合素材库/上传图片或生成数据卡片合成成片。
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
            <Label>画面来源</Label>
            <div className="grid gap-2 sm:grid-cols-2">
              <button
                type="button"
                disabled={busy}
                onClick={() => onImageSourceChange("library")}
                className={`rounded-md border p-3 text-left transition-colors ${
                  imageSource === "library"
                    ? "border-sky-500 bg-sky-500/5"
                    : "hover:bg-muted/40"
                }`}
              >
                <span className="flex items-center gap-2 text-sm font-medium">
                  <Images className="size-4 text-muted-foreground" />
                  素材库图片
                </span>
                <span className="mt-1 block text-xs text-muted-foreground">
                  上传或从素材库选择图片，未选满时自动补齐
                </span>
              </button>
              <button
                type="button"
                disabled={busy}
                onClick={() => onImageSourceChange("generate")}
                className={`rounded-md border p-3 text-left transition-colors ${
                  imageSource === "generate"
                    ? "border-sky-500 bg-sky-500/5"
                    : "hover:bg-muted/40"
                }`}
              >
                <span className="flex items-center gap-2 text-sm font-medium">
                  <FileText className="size-4 text-muted-foreground" />
                  生成数据卡片
                </span>
                <span className="mt-1 block text-xs text-muted-foreground">
                  按客户资料生成封面、客户卡与汇总卡
                </span>
              </button>
            </div>
            {imageSource === "generate" ? (
              <p className="text-xs text-muted-foreground">
                将生成「封面 + 客户卡 + 汇总卡」，竖屏 1080×1920，不读取图片素材；仍可选择音频或使用 TTS。
              </p>
            ) : null}
          </div>

          <MediaSelectionFields
            selection={media}
            disabled={busy}
            tts={tts && !audioSelected}
            showImages={imageSource === "library"}
          />

          <label className="flex cursor-pointer items-center gap-2 text-sm">
            <Checkbox
              checked={tts && !audioSelected}
              onCheckedChange={(checked) =>
                setValue("tts", checked === true)
              }
              disabled={busy || audioSelected}
            />
            <span>自动配音（TTS）</span>
            <span className="text-xs text-muted-foreground">
              {audioSelected
                ? "已选择配音，TTS 自动关闭"
                : "无上传配音时按脚本生成语音"}
            </span>
          </label>

          {tts && !audioSelected ? (
            <TTSVoiceFields
              voice={ttsVoice ?? ""}
              rate={ttsRate ?? ""}
              onVoiceChange={(value) => setValue("ttsVoice", value)}
              onRateChange={(value) => setValue("ttsRate", value)}
              disabled={busy}
            />
          ) : null}

          <label className="flex cursor-pointer items-center gap-2 text-sm">
            <Checkbox
              checked={subtitles}
              onCheckedChange={(checked) =>
                setValue("subtitles", checked === true)
              }
              disabled={busy}
            />
            <span>烧录字幕</span>
            <span className="text-xs text-muted-foreground">
              按生成脚本逐句显示；有配音时按音频时长对齐
            </span>
          </label>

          <label className="flex cursor-pointer items-center gap-2 text-sm">
            <Checkbox
              checked={storyboard && imageSource !== "generate"}
              onCheckedChange={(checked) =>
                setValue("storyboard", checked === true)
              }
              disabled={busy || imageSource === "generate"}
            />
            <span>AI 分镜</span>
            <span className="text-xs text-muted-foreground">
              {imageSource === "generate"
                ? "数据卡片按均分节奏切换，无需分镜"
                : "自动把脚本切成镜头，画面切换跟随句子节奏"}
            </span>
          </label>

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

          {formError ? (
            <p className="text-xs text-destructive">{formError}</p>
          ) : null}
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
