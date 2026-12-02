"use client";

import { useEffect, useState, type ReactNode } from "react";
import { useForm, useWatch } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import { useQueryClient } from "@tanstack/react-query";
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
import { Textarea } from "@/components/ui/textarea";
import type { VisitPlan } from "@/lib/api/aliases";
import { isApiError } from "@/lib/api/client";
import {
  useCreateVisit,
  useCustomerNames,
  useUpdateVisit,
  visitValuesToCreate,
  visitValuesToUpdate,
} from "@/lib/api/queries";
import { toLocalInputValue } from "@/lib/format";
import { visitFormSchema, type VisitFormValues } from "@/lib/validators";
import { CustomerSelect } from "./customer-select";

function defaults(
  visit?: VisitPlan,
  defaultCustomerId?: string,
): VisitFormValues {
  return {
    customerId: visit?.customerId ?? defaultCustomerId ?? "",
    plannedAt: visit ? toLocalInputValue(visit.plannedAt) : "",
    location: visit?.location ?? "",
    purpose: visit?.purpose ?? "",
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

export function VisitFormDialog({
  open,
  onOpenChange,
  visit,
  defaultCustomerId,
  defaultCustomerName,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  visit?: VisitPlan;
  defaultCustomerId?: string;
  defaultCustomerName?: string;
}) {
  const isEdit = Boolean(visit);
  const create = useCreateVisit();
  const update = useUpdateVisit(visit?.id ?? "");
  const queryClient = useQueryClient();
  const [formError, setFormError] = useState<string | null>(null);
  const customerNames = useCustomerNames([visit?.customerId]);
  const fixedCustomerName =
    defaultCustomerName ??
    customerNames.data?.[visit?.customerId ?? ""]?.name ??
    visit?.customerId ??
    "";

  const {
    control,
    register,
    handleSubmit,
    reset,
    setValue,
    formState: { errors, isSubmitting },
  } = useForm<VisitFormValues>({
    resolver: zodResolver(visitFormSchema),
    defaultValues: defaults(visit, defaultCustomerId),
  });

  const customerId = useWatch({
    control,
    name: "customerId",
    defaultValue: "",
  });

  useEffect(() => {
    if (open) {
      reset(defaults(visit, defaultCustomerId));
    }
  }, [defaultCustomerId, open, reset, visit]);

  function handleOpenChange(next: boolean) {
    if (next) setFormError(null);
    onOpenChange(next);
  }

  async function onSubmit(values: VisitFormValues) {
    setFormError(null);
    try {
      if (visit) {
        await update.mutateAsync(visitValuesToUpdate(values, visit.version));
      } else {
        await create.mutateAsync(visitValuesToCreate(values));
      }
      onOpenChange(false);
    } catch (error) {
      if (isApiError(error)) {
        if (error.code === "version_conflict") {
          setFormError("该拜访计划已被修改，请关闭后刷新再试");
          void queryClient.invalidateQueries({ queryKey: ["visit", visit?.id] });
          return;
        }
        setFormError(error.message);
        return;
      }
      setFormError("保存失败，请稍后重试");
    }
  }

  const pending = create.isPending || update.isPending || isSubmitting;

  return (
    <Dialog open={open} onOpenChange={handleOpenChange}>
      <DialogContent className="sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>{isEdit ? "编辑拜访计划" : "新建拜访计划"}</DialogTitle>
          <DialogDescription>
            {isEdit
              ? "保存时会携带版本号，避免覆盖他人的修改。"
              : "选择客户并填写计划时间。"}
          </DialogDescription>
        </DialogHeader>

        <form className="space-y-4" onSubmit={handleSubmit(onSubmit)}>
          <Field id="customerId" label="客户 *" error={errors.customerId?.message}>
            {isEdit ? (
              <Input id="customerId" value={fixedCustomerName} disabled readOnly />
            ) : (
              <CustomerSelect
                id="customerId"
                value={customerId}
                onChange={(value) =>
                  setValue("customerId", value, { shouldValidate: true })
                }
              />
            )}
          </Field>

          <Field id="plannedAt" label="计划时间 *" error={errors.plannedAt?.message}>
            <Input id="plannedAt" type="datetime-local" {...register("plannedAt")} />
          </Field>

          <Field id="location" label="地点" error={errors.location?.message}>
            <Input id="location" placeholder="拜访地点" {...register("location")} />
          </Field>

          <Field id="purpose" label="目的" error={errors.purpose?.message}>
            <Textarea id="purpose" rows={3} placeholder="本次拜访的目标" {...register("purpose")} />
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
              {pending ? "保存中…" : "保存"}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
