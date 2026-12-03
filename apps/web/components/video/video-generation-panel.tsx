"use client";

import { useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { useForm, useWatch } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import { Clapperboard, ImagePlus, Loader2, Music, X } from "lucide-react";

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
import { useVideoSubmission } from "@/lib/hooks/use-video-job";
import {
  validateVideoFiles,
  videoFormSchema,
  type VideoFormValues,
} from "@/lib/validators";

export function VideoGenerationPanel() {
  const router = useRouter();
  const submission = useVideoSubmission();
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
  } = useForm<VideoFormValues>({
    resolver: zodResolver(videoFormSchema),
    defaultValues: { brief: "", model: "" },
  });
  const model = useWatch({ control, name: "model", defaultValue: "" });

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

  async function onSubmit(values: VideoFormValues) {
    const validation = validateVideoFiles(images, audio);
    if (validation) {
      setFileError(validation);
      return;
    }
    const created = await submission.submit({
      brief: values.brief.trim(),
      images,
      audio,
      model: values.model || undefined,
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
          上传图片（首张决定分辨率与方向），可选上传配音；系统生成口播脚本并合成 H.264 成片。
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

          <div className="space-y-2">
            <div className="flex items-center justify-between">
              <Label>图片素材（1–10 张）</Label>
              <span className="text-xs text-muted-foreground">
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

          {fileError ? (
            <p className="text-xs text-destructive">{fileError}</p>
          ) : null}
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
