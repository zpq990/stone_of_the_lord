"use client";

import { useRouter } from "next/navigation";
import { useForm, useWatch } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import { Clapperboard, Loader2 } from "lucide-react";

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
import { MediaSelectionFields } from "@/components/video/media-selection-fields";
import { TTSVoiceFields } from "@/components/video/tts-voice-fields";
import { useMediaSelection } from "@/lib/hooks/use-media-selection";
import { useVideoSubmission } from "@/lib/hooks/use-video-job";
import {
  videoFormSchema,
  type VideoFormInput,
  type VideoFormValues,
} from "@/lib/validators";

export function VideoGenerationPanel() {
  const router = useRouter();
  const submission = useVideoSubmission();
  const selection = useMediaSelection();

  const {
    control,
    register,
    handleSubmit,
    setValue,
    formState: { errors },
  } = useForm<VideoFormInput, unknown, VideoFormValues>({
    resolver: zodResolver(videoFormSchema),
    defaultValues: {
      brief: "",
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
  const audioSelected = Boolean(selection.audio || selection.libraryAudio);

  async function onSubmit(values: VideoFormValues) {
    const validation = selection.validate();
    if (validation) {
      selection.setError(validation);
      return;
    }
    const created = await submission.submit({
      brief: values.brief.trim(),
      ...selection.toPayload(),
      model: values.model || undefined,
      subtitles: values.subtitles,
      tts: values.tts && !audioSelected,
      ttsVoice: values.tts && !audioSelected ? values.ttsVoice : undefined,
      ttsRate: values.tts && !audioSelected ? values.ttsRate : undefined,
      storyboard: values.storyboard,
    });
    if (created) router.push(`/video/${created.jobId}`);
  }

  const busy = submission.isSubmitting;

  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2 text-base">
          <Clapperboard className="size-4 text-muted-foreground" />
          创建口播视频
        </CardTitle>
        <CardDescription>
          上传或从素材库选择图片（首张决定分辨率与方向），可选配音；系统生成口播脚本并合成
          H.264 成片。
        </CardDescription>
      </CardHeader>
      <CardContent>
        <form className="space-y-4" onSubmit={handleSubmit(onSubmit)}>
          <div>
            <Label htmlFor="brief" className="mb-1.5">
              视频主题 / 要求
            </Label>
            <Textarea
              id="brief"
              rows={4}
              maxLength={2000}
              placeholder="例如：用这三张产品图做一段 10 秒口播，语气专业、有行动号召"
              disabled={busy}
              aria-invalid={Boolean(errors.brief)}
              {...register("brief")}
            />
            <div className="mt-1 flex items-center justify-between">
              {errors.brief ? (
                <p className="text-xs text-destructive">{errors.brief.message}</p>
              ) : (
                <span className="text-xs text-muted-foreground">
                  支持 1–2000 个字符
                </span>
              )}
            </div>
          </div>

          <MediaSelectionFields
            selection={selection}
            disabled={busy}
            tts={tts && !audioSelected}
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
              checked={storyboard}
              onCheckedChange={(checked) =>
                setValue("storyboard", checked === true)
              }
              disabled={busy}
            />
            <span>AI 分镜</span>
            <span className="text-xs text-muted-foreground">
              自动把脚本切成镜头，画面切换跟随句子节奏
            </span>
          </label>

          <div>
            <Label htmlFor="video-model" className="mb-1.5">
              脚本模型
            </Label>
            <ModelSelect
              intent="video"
              value={model ?? ""}
              onChange={(value) => setValue("model", value)}
              disabled={busy}
            />
            <p className="mt-1 text-xs text-muted-foreground">
              留空使用服务端默认模型。
            </p>
          </div>

          {submission.error ? (
            <p className="text-xs text-destructive">
              {submission.error.message}
            </p>
          ) : null}

          <Button type="submit" disabled={busy}>
            {busy ? (
              <Loader2 className="size-4 animate-spin" />
            ) : (
              <Clapperboard className="size-4" />
            )}
            {submission.stage === "uploading-images"
              ? "上传图片中…"
              : submission.stage === "uploading-audio"
                ? "上传音频中…"
                : submission.stage === "creating"
                  ? "创建任务中…"
                  : "创建视频任务"}
          </Button>
        </form>
      </CardContent>
    </Card>
  );
}
