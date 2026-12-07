"use client";

import { useForm, useWatch } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import { FilePenLine, Loader2 } from "lucide-react";

import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Checkbox } from "@/components/ui/checkbox";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { GenerationOutput } from "@/components/generation/generation-output";
import { ModelSelect } from "@/components/generation/model-select";
import { useGeneration } from "@/lib/hooks/use-generation";
import {
  copywritingFormSchema,
  splitPlatforms,
  type CopywritingFormValues,
} from "@/lib/validators";

export function CopywritingGenerationPanel() {
  const generation = useGeneration("copywriting");
  const {
    control,
    register,
    handleSubmit,
    setValue,
    formState: { errors },
  } = useForm<CopywritingFormValues>({
    resolver: zodResolver(copywritingFormSchema),
    defaultValues: {
      purpose: "",
      style: "",
      audience: "",
      platforms: "",
      model: "",
      useSearch: true,
    },
  });

  const model = useWatch({ control, name: "model", defaultValue: "" });
  const useSearch = useWatch({
    control,
    name: "useSearch",
    defaultValue: true,
  });

  function onSubmit(values: CopywritingFormValues) {
    void generation.start({
      purpose: values.purpose.trim(),
      style: values.style || undefined,
      audience: values.audience || undefined,
      platforms: splitPlatforms(values.platforms),
      model: values.model || undefined,
      useSearch: values.useSearch,
    });
  }

  const busy = generation.isBusy;

  return (
    <div className="space-y-4">
      <Card>
        <CardHeader>
          <CardTitle className="flex items-center gap-2 text-base">
            <FilePenLine className="size-4 text-muted-foreground" />
            生成营销文案
          </CardTitle>
          <CardDescription>
            描述目的、风格与受众；可指定最多 5 个投放平台。
          </CardDescription>
        </CardHeader>
        <CardContent>
          <form className="space-y-4" onSubmit={handleSubmit(onSubmit)}>
            <div>
              <Label htmlFor="purpose" className="mb-1.5">
                文案目的 *
              </Label>
              <Input
                id="purpose"
                maxLength={64}
                placeholder="例如：朋友圈新品推广"
                disabled={busy}
                aria-invalid={Boolean(errors.purpose)}
                {...register("purpose")}
              />
              {errors.purpose ? (
                <p className="mt-1 text-xs text-destructive">
                  {errors.purpose.message}
                </p>
              ) : null}
            </div>

            <div className="grid gap-4 sm:grid-cols-2">
              <div>
                <Label htmlFor="style" className="mb-1.5">
                  风格
                </Label>
                <Input
                  id="style"
                  maxLength={64}
                  placeholder="例如：轻松、专业"
                  disabled={busy}
                  {...register("style")}
                />
                {errors.style ? (
                  <p className="mt-1 text-xs text-destructive">
                    {errors.style.message}
                  </p>
                ) : null}
              </div>
              <div>
                <Label htmlFor="audience" className="mb-1.5">
                  受众
                </Label>
                <Input
                  id="audience"
                  maxLength={128}
                  placeholder="例如：老客户、年轻宝妈"
                  disabled={busy}
                  {...register("audience")}
                />
                {errors.audience ? (
                  <p className="mt-1 text-xs text-destructive">
                    {errors.audience.message}
                  </p>
                ) : null}
              </div>
            </div>

            <div>
              <Label htmlFor="platforms" className="mb-1.5">
                投放平台
              </Label>
              <Input
                id="platforms"
                maxLength={200}
                placeholder="用逗号分隔，例如：朋友圈，小红书，抖音"
                disabled={busy}
                {...register("platforms")}
              />
              <p className="mt-1 text-xs text-muted-foreground">
                最多 5 个平台；留空则不限定。
              </p>
              {errors.platforms ? (
                <p className="mt-1 text-xs text-destructive">
                  {errors.platforms.message}
                </p>
              ) : null}
            </div>

            <div className="grid gap-4 sm:grid-cols-2">
              <div>
                <Label htmlFor="copywriting-model" className="mb-1.5">
                  模型
                </Label>
                <ModelSelect
                  intent="copywriting"
                  value={model ?? ""}
                  onChange={(value) => setValue("model", value)}
                  disabled={busy}
                />
                <p className="mt-1 text-xs text-muted-foreground">
                  留空使用服务端默认模型。
                </p>
              </div>

              <div className="flex items-end pb-1">
                <div className="flex items-center gap-2">
                  <Checkbox
                    id="copywriting-useSearch"
                    checked={useSearch}
                    disabled={busy}
                    onCheckedChange={(checked) =>
                      setValue("useSearch", Boolean(checked))
                    }
                  />
                  <Label
                    htmlFor="copywriting-useSearch"
                    className="text-sm font-normal"
                  >
                    使用搜索增强
                  </Label>
                </div>
              </div>
            </div>

            <Button type="submit" disabled={busy}>
              {busy ? (
                <Loader2 className="size-4 animate-spin" />
              ) : (
                <FilePenLine className="size-4" />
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
        intent="copywriting"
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
