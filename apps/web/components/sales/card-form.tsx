"use client";

import { useEffect, useState, type ReactNode } from "react";
import { useForm } from "react-hook-form";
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
import type { CustomerCard } from "@/lib/api/aliases";
import { isApiError } from "@/lib/api/client";
import {
  cardValuesToCreate,
  cardValuesToUpdate,
  useCreateCard,
  useUpdateCard,
} from "@/lib/api/queries";
import { cardFormSchema, type CardFormValues } from "@/lib/validators";

function defaults(card?: CustomerCard): CardFormValues {
  return {
    name: card?.name ?? "",
    company: card?.company ?? "",
    title: card?.title ?? "",
    phone: card?.phone ?? "",
    wechat: card?.wechat ?? "",
    email: card?.email ?? "",
    address: card?.address ?? "",
    tags: (card?.tags ?? []).join(", "),
    remark: card?.remark ?? "",
  };
}

function Field({
  id,
  label,
  error,
  children,
  className,
}: {
  id: string;
  label: string;
  error?: string;
  children: ReactNode;
  className?: string;
}) {
  return (
    <div className={className}>
      <Label htmlFor={id} className="mb-1.5">
        {label}
      </Label>
      {children}
      {error ? <p className="mt-1 text-xs text-destructive">{error}</p> : null}
    </div>
  );
}

export function CardFormDialog({
  open,
  onOpenChange,
  card,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  card?: CustomerCard;
}) {
  const isEdit = Boolean(card);
  const create = useCreateCard();
  const update = useUpdateCard(card?.id ?? "");
  const queryClient = useQueryClient();
  const [formError, setFormError] = useState<string | null>(null);

  const {
    register,
    handleSubmit,
    reset,
    formState: { errors, isSubmitting },
  } = useForm<CardFormValues>({
    resolver: zodResolver(cardFormSchema),
    defaultValues: defaults(card),
  });

  useEffect(() => {
    if (open) {
      reset(defaults(card));
    }
  }, [card, open, reset]);

  function handleOpenChange(next: boolean) {
    if (next) setFormError(null);
    onOpenChange(next);
  }

  async function onSubmit(values: CardFormValues) {
    setFormError(null);
    try {
      if (card) {
        await update.mutateAsync(cardValuesToUpdate(values, card.version));
      } else {
        await create.mutateAsync(cardValuesToCreate(values));
      }
      onOpenChange(false);
    } catch (error) {
      if (isApiError(error)) {
        if (error.code === "version_conflict") {
          setFormError("该名片已被修改，请关闭后刷新再试");
          void queryClient.invalidateQueries({ queryKey: ["card", card?.id] });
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
      <DialogContent className="max-h-[90vh] overflow-y-auto sm:max-w-2xl">
        <DialogHeader>
          <DialogTitle>{isEdit ? "编辑名片" : "新建名片"}</DialogTitle>
          <DialogDescription>
            {isEdit
              ? "保存时会携带版本号；如果他人已修改，会提示刷新后重试。"
              : "姓名必填，其它信息可稍后补充。"}
          </DialogDescription>
        </DialogHeader>

        <form className="space-y-4" onSubmit={handleSubmit(onSubmit)}>
          <div className="grid gap-4 sm:grid-cols-2">
            <Field id="name" label="姓名 *" error={errors.name?.message}>
              <Input id="name" placeholder="客户姓名" {...register("name")} />
            </Field>
            <Field id="company" label="公司" error={errors.company?.message}>
              <Input id="company" placeholder="公司名称" {...register("company")} />
            </Field>
            <Field id="title" label="职位" error={errors.title?.message}>
              <Input id="title" placeholder="职位" {...register("title")} />
            </Field>
            <Field id="phone" label="电话" error={errors.phone?.message}>
              <Input id="phone" placeholder="手机号" {...register("phone")} />
            </Field>
            <Field id="wechat" label="微信" error={errors.wechat?.message}>
              <Input id="wechat" placeholder="微信号" {...register("wechat")} />
            </Field>
            <Field id="email" label="邮箱" error={errors.email?.message}>
              <Input id="email" type="email" placeholder="name@example.com" {...register("email")} />
            </Field>
            <Field
              id="address"
              label="地址"
              error={errors.address?.message}
              className="sm:col-span-2"
            >
              <Input id="address" placeholder="联系地址" {...register("address")} />
            </Field>
            <Field
              id="tags"
              label="标签"
              error={errors.tags?.message}
              className="sm:col-span-2"
            >
              <Input
                id="tags"
                placeholder="用逗号或空格分隔，例如：VIP 老客户"
                {...register("tags")}
              />
            </Field>
            <Field
              id="remark"
              label="备注"
              error={errors.remark?.message}
              className="sm:col-span-2"
            >
              <Textarea id="remark" rows={3} placeholder="补充信息" {...register("remark")} />
            </Field>
          </div>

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
