"use client";

import { useEffect, useState, type ReactNode } from "react";
import { useForm, useWatch } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import { Loader2 } from "lucide-react";

import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Textarea } from "@/components/ui/textarea";
import { isApiError } from "@/lib/api/client";
import {
  useCreateRecord,
  useVisitsInfinite,
  recordValuesToCreate,
} from "@/lib/api/queries";
import { formatDateTime, toLocalInputValue } from "@/lib/format";
import { recordFormSchema, type RecordFormValues } from "@/lib/validators";
import { CustomerSelect } from "./customer-select";

function defaults(defaultCustomerId?: string): RecordFormValues {
  return {
    customerId: defaultCustomerId ?? "",
    planId: "",
    visitedAt: toLocalInputValue(new Date().toISOString()),
    content: "",
    result: "",
    nextActions: "",
  };
}

function Field({
  id,
  label,
  error,
  children,
}: {
  id: string;
  label: string;
  error?: string;
  children: ReactNode;
}) {
  return (
    <div>
      <Label htmlFor={id} className="mb-1.5">
        {label}
      </Label>
      {children}
      {error ? <p className="mt-1 text-xs text-destructive">{error}</p> : null}
    </div>
  );
}

export function RecordFormDialog({
  open,
  onOpenChange,
  defaultCustomerId,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  defaultCustomerId?: string;
}) {
  const create = useCreateRecord();
  const [formError, setFormError] = useState<string | null>(null);
  const {
    control,
    register,
    handleSubmit,
    reset,
    setValue,
    formState: { errors, isSubmitting },
  } = useForm<RecordFormValues>({
    resolver: zodResolver(recordFormSchema),
    defaultValues: defaults(defaultCustomerId),
  });

  const customerId = useWatch({
    control,
    name: "customerId",
    defaultValue: "",
  });
  const planId = useWatch({ control, name: "planId", defaultValue: "" });
  const visits = useVisitsInfinite({
    customerId,
    limit: 100,
    enabled: Boolean(customerId),
  });
  const visitOptions = visits.data?.pages[0]?.items ?? [];

  useEffect(() => {
    if (open) {
      reset(defaults(defaultCustomerId));
    }
  }, [defaultCustomerId, open, reset]);

  function handleOpenChange(next: boolean) {
    if (next) setFormError(null);
    onOpenChange(next);
  }

  useEffect(() => {
    if (!customerId && planId) {
      setValue("planId", "");
    }
  }, [customerId, planId, setValue]);

  async function onSubmit(values: RecordFormValues) {
    setFormError(null);
    try {
      await create.mutateAsync(recordValuesToCreate(values));
      onOpenChange(false);
    } catch (error) {
      if (isApiError(error)) {
        setFormError(error.message);
        return;
      }
      setFormError("保存失败，请稍后重试");
    }
  }

  const pending = create.isPending || isSubmitting;

  return (
    <Dialog open={open} onOpenChange={handleOpenChange}>
      <DialogContent className="max-h-[90vh] overflow-y-auto sm:max-w-xl">
        <DialogHeader>
          <DialogTitle>记录拜访</DialogTitle>
          <DialogDescription>
            记录本次拜访内容；可关联该客户的拜访计划。保存后不可编辑。
          </DialogDescription>
        </DialogHeader>

        <form className="space-y-4" onSubmit={handleSubmit(onSubmit)}>
          <Field id="customerId" label="客户 *" error={errors.customerId?.message}>
            <CustomerSelect
              id="customerId"
              value={customerId}
              onChange={(value) => {
                setValue("customerId", value, { shouldValidate: true });
                setValue("planId", "");
              }}
            />
          </Field>

          <Field id="planId" label="关联拜访计划" error={errors.planId?.message}>
            <Select
              value={planId || "__none__"}
              onValueChange={(value) =>
                setValue("planId", value === "__none__" ? "" : value)
              }
              disabled={!customerId || visits.isPending}
            >
              <SelectTrigger id="planId" className="w-full">
                <SelectValue placeholder={visits.isPending ? "加载计划…" : "不关联计划"} />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="__none__">不关联计划</SelectItem>
                {visitOptions.map((visit) => (
                  <SelectItem key={visit.id} value={visit.id}>
                    {formatDateTime(visit.plannedAt)}
                    {visit.purpose ? ` · ${visit.purpose}` : ""}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </Field>

          <Field id="visitedAt" label="拜访时间" error={errors.visitedAt?.message}>
            <Input id="visitedAt" type="datetime-local" {...register("visitedAt")} />
          </Field>

          <Field id="content" label="拜访内容 *" error={errors.content?.message}>
            <Textarea
              id="content"
              rows={4}
              placeholder="沟通内容、客户反馈等"
              {...register("content")}
            />
          </Field>

          <Field id="result" label="结果" error={errors.result?.message}>
            <Textarea id="result" rows={2} placeholder="本次拜访的结果" {...register("result")} />
          </Field>

          <Field
            id="nextActions"
            label="后续行动"
            error={errors.nextActions?.message}
          >
            <Textarea
              id="nextActions"
              rows={3}
              placeholder="每行一条，例如：下周发送报价单"
              {...register("nextActions")}
            />
          </Field>

          {formError ? (
            <p className="rounded-md border border-destructive/30 bg-destructive/5 px-3 py-2 text-sm text-destructive">
              {formError}
            </p>
          ) : null}

          <DialogFooter>
            <Button
              type="button"
              variant="outline"
              disabled={pending}
              onClick={() => onOpenChange(false)}
            >
              取消
            </Button>
            <Button type="submit" disabled={pending}>
              {pending ? <Loader2 className="size-4 animate-spin" /> : null}
              {pending ? "保存中…" : "保存记录"}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
