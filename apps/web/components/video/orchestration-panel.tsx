"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { useForm, useWatch } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import { Loader2, Users } from "lucide-react";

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
import { MediaSelectionFields } from "@/components/video/media-selection-fields";
import {
  VisitRecordPicker,
  type VisitMode,
} from "@/components/video/visit-record-picker";
import { useMediaSelection } from "@/lib/hooks/use-media-selection";
import { useOrchestrationSubmission } from "@/lib/hooks/use-orchestration-run";
import {
  orchestrationFormSchema,
  validateOrchestrationSelection,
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
  const [formError, setFormError] = useState<string | null>(null);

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
      setFormError(selectionError);
      return;
    }
    const mediaValidation = media.validate();
    if (mediaValidation) {
      media.setError(mediaValidation);
      return;
    }
    const created = await submission.submit({
      brief: values.brief.trim(),
      customerCardIds: customers.map((item) => item.id),
      visitRecordIds: visitMode === "auto" ? null : visitIds,
      visitLimitPerCustomer: values.visitLimitPerCustomer,
      ...media.toPayload(),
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

          <MediaSelectionFields selection={media} disabled={busy} />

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
