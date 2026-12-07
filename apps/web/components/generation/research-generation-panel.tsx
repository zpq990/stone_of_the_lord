"use client";

import { useForm, useWatch } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import { Loader2, Sparkles } from "lucide-react";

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
import { GenerationOutput } from "@/components/generation/generation-output";
import { ModelSelect } from "@/components/generation/model-select";
import { useGeneration } from "@/lib/hooks/use-generation";
import {
  researchFormSchema,
  type ResearchFormValues,
} from "@/lib/validators";

export function ResearchGenerationPanel() {
  const generation = useGeneration("research");
  const {
    control,
    register,
    handleSubmit,
    setValue,
    formState: { errors },
  } = useForm<ResearchFormValues>({
    resolver: zodResolver(researchFormSchema),
    defaultValues: { topic: "", model: "", useSearch: true, depth: "standard" },
  });

  const model = useWatch({ control, name: "model", defaultValue: "" });
  const useSearch = useWatch({
    control,
    name: "useSearch",
    defaultValue: true,
  });
  const depth = useWatch({
    control,
    name: "depth",
    defaultValue: "standard",
  });

  function onSubmit(values: ResearchFormValues) {
    void generation.start({
      topic: values.topic.trim(),
      model: values.model || undefined,
      useSearch: values.useSearch,
      depth: values.depth,
    });
  }

  const busy = generation.isBusy;

  return (
    <div className="space-y-4">
      <Card>
        <CardHeader>
          <CardTitle className="flex items-center gap-2 text-base">
            <Sparkles className="size-4 text-muted-foreground" />
            生成调研报告
          </CardTitle>
          <CardDescription>
            输入主题后逐字流式生成；完成后自动保存，可在右侧历史中查看。
          </CardDescription>
        </CardHeader>
        <CardContent>
          <form className="space-y-4" onSubmit={handleSubmit(onSubmit)}>
            <div>
              <Label htmlFor="topic" className="mb-1.5">
                调研主题
              </Label>
              <Textarea
                id="topic"
                rows={4}
                maxLength={2000}
                placeholder="例如：2026 年 AI Agent 行业趋势"
                disabled={busy}
                aria-invalid={Boolean(errors.topic)}
                {...register("topic")}
              />
              <div className="mt-1 flex items-center justify-between">
                {errors.topic ? (
                  <p className="text-xs text-destructive">
                    {errors.topic.message}
                  </p>
                ) : (
                  <span className="text-xs text-muted-foreground">
                    支持 1–2000 个字符
                  </span>
                )}
              </div>
            </div>

            <div className="grid gap-4 sm:grid-cols-2">
              <div>
                <Label htmlFor="research-model" className="mb-1.5">
                  模型
                </Label>
                <ModelSelect
                  intent="research"
                  value={model ?? ""}
                  onChange={(value) => setValue("model", value)}
                  disabled={busy}
                />
                <p className="mt-1 text-xs text-muted-foreground">
                  留空使用服务端默认模型。
                </p>
              </div>

              <div className="flex items-end pb-1">
                <div className="space-y-2">
                  <div className="flex items-center gap-2">
                    <Checkbox
                      id="useSearch"
                      checked={useSearch}
                      disabled={busy}
                      onCheckedChange={(checked) => {
                        const next = Boolean(checked);
                        setValue("useSearch", next);
                        if (!next) setValue("depth", "standard");
                      }}
                    />
                    <Label htmlFor="useSearch" className="text-sm font-normal">
                      使用搜索增强
                    </Label>
                  </div>
                  <div className="flex items-center gap-2">
                    <Checkbox
                      id="deepResearch"
                      checked={depth === "deep"}
                      disabled={busy}
                      onCheckedChange={(checked) => {
                        const next = Boolean(checked);
                        setValue("depth", next ? "deep" : "standard");
                        if (next) setValue("useSearch", true);
                      }}
                    />
                    <Label
                      htmlFor="deepResearch"
                      className="text-sm font-normal"
                    >
                      深度调研
                    </Label>
                  </div>
                </div>
              </div>
            </div>

            <p className="text-xs text-muted-foreground">
              深度调研会进行多轮检索与反思，耗时更长，并自动开启搜索增强。
            </p>

            <Button type="submit" disabled={busy}>
              {busy ? (
                <Loader2 className="size-4 animate-spin" />
              ) : (
                <Sparkles className="size-4" />
              )}
              {generation.background
                ? "后台生成中…"
                : generation.status === "streaming"
                  ? "生成中…"
                  : "开始生成"}
            </Button>
          </form>
        </CardContent>
      </Card>

      <GenerationOutput
        state={generation}
        intent="research"
        onCancel={generation.cancel}
        onCancelBackground={() => {
          void generation.cancelBackground();
        }}
        cancellingBackground={generation.cancellingBackground}
        onRetry={() => {
          void handleSubmit(onSubmit)();
        }}
      />
    </div>
  );
}
