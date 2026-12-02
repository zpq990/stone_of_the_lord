"use client";

import { useEffect, useState } from "react";
import { useForm } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import {
  KeyRound,
  Loader2,
  Plus,
  RotateCw,
  Trash2,
} from "lucide-react";
import { toast } from "sonner";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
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
import { Skeleton } from "@/components/ui/skeleton";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { ConfirmDialog } from "@/components/common/confirm-dialog";
import { CopyButton } from "@/components/common/copy-button";
import { EmptyState } from "@/components/common/empty-state";
import { ErrorState } from "@/components/common/error-state";
import { ApiKeyStatusBadge } from "@/components/common/status-badge";
import type { ApiKeyCreated } from "@/lib/api/aliases";
import { isApiError } from "@/lib/api/client";
import {
  useApiKeys,
  useCreateApiKey,
  useRevokeApiKey,
  useRotateApiKey,
} from "@/lib/api/queries";
import { formatDateTime } from "@/lib/format";
import { apiKeyFormSchema, type ApiKeyFormValues } from "@/lib/validators";

function RevealDialog({
  keyInfo,
  open,
  onOpenChange,
}: {
  keyInfo: ApiKeyCreated | null;
  open: boolean;
  onOpenChange: (open: boolean) => void;
}) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>API Key 明文（仅显示一次）</DialogTitle>
          <DialogDescription>
            关闭后无法再次查看。请立即复制并保存到安全位置。
          </DialogDescription>
        </DialogHeader>
        {keyInfo ? (
          <div className="space-y-3">
            <div className="rounded-lg border bg-muted/40 p-3">
              <code className="block break-all font-mono text-xs">
                {keyInfo.plaintext}
              </code>
            </div>
            <div className="flex items-center justify-between gap-2 text-xs text-muted-foreground">
              <span>
                {keyInfo.keyPrefix} · 过期 {formatDateTime(keyInfo.expiresAt)}
              </span>
              <CopyButton value={keyInfo.plaintext} label="复制 Key" />
            </div>
          </div>
        ) : null}
        <DialogFooter>
          <Button onClick={() => onOpenChange(false)}>我已保存</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

export function ApiKeysPanel() {
  const keys = useApiKeys();
  const create = useCreateApiKey();
  const revoke = useRevokeApiKey();
  const rotate = useRotateApiKey();

  const [createOpen, setCreateOpen] = useState(false);
  const [revealOpen, setRevealOpen] = useState(false);
  const [revealed, setRevealed] = useState<ApiKeyCreated | null>(null);
  const [formError, setFormError] = useState<string | null>(null);

  const {
    register,
    handleSubmit,
    reset,
    formState: { errors, isSubmitting },
  } = useForm<ApiKeyFormValues>({
    resolver: zodResolver(apiKeyFormSchema),
    defaultValues: { name: "" },
  });

  useEffect(() => {
    if (createOpen) {
      reset({ name: "" });
    }
  }, [createOpen, reset]);

  function handleCreateOpenChange(next: boolean) {
    if (next) setFormError(null);
    setCreateOpen(next);
  }

  async function onCreate(values: ApiKeyFormValues) {
    setFormError(null);
    try {
      const created = await create.mutateAsync(values.name.trim());
      setCreateOpen(false);
      setRevealed(created);
      setRevealOpen(true);
    } catch (error) {
      setFormError(isApiError(error) ? error.message : "创建失败，请稍后重试");
    }
  }

  async function onRotate(id: string) {
    try {
      const rotated = await rotate.mutateAsync(id);
      setRevealed(rotated);
      setRevealOpen(true);
      toast.success("已重新生成，旧 Key 立即失效");
    } catch (error) {
      toast.error(isApiError(error) ? error.message : "重新生成失败");
    }
  }

  async function onRevoke(id: string) {
    try {
      await revoke.mutateAsync(id);
      toast.success("API Key 已作废");
    } catch (error) {
      toast.error(isApiError(error) ? error.message : "作废失败");
    }
  }

  const items = keys.data?.items ?? [];

  return (
    <Card>
      <CardHeader className="flex-row items-start justify-between space-y-0">
        <div>
          <CardTitle className="flex items-center gap-2 text-base">
            <KeyRound className="size-4 text-muted-foreground" />
            API Key
          </CardTitle>
          <CardDescription>
            供 CLI 使用；明文仅在创建或轮换时显示一次，有效期 7 天。
          </CardDescription>
        </div>
        <Button size="sm" onClick={() => setCreateOpen(true)}>
          <Plus className="size-4" />
          新建 Key
        </Button>
      </CardHeader>
      <CardContent className="p-0">
        {keys.isPending ? (
          <div className="space-y-2 p-4">
            {[0, 1, 2].map((key) => (
              <Skeleton key={key} className="h-12 w-full" />
            ))}
          </div>
        ) : null}

        {keys.error ? (
          <div className="p-4">
            <ErrorState error={keys.error} onRetry={() => keys.refetch()} />
          </div>
        ) : null}

        {!keys.isPending && !keys.error && items.length === 0 ? (
          <div className="p-4">
            <EmptyState
              icon={KeyRound}
              title="还没有 API Key"
              description="创建一个 Key，用于在 CLI 中访问 Stone Agent。"
              action={
                <Button onClick={() => setCreateOpen(true)}>
                  <Plus className="size-4" />
                  新建 Key
                </Button>
              }
            />
          </div>
        ) : null}

        {items.length > 0 ? (
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>名称</TableHead>
                <TableHead>Key</TableHead>
                <TableHead>状态</TableHead>
                <TableHead>作用域</TableHead>
                <TableHead>过期时间</TableHead>
                <TableHead>最近使用</TableHead>
                <TableHead className="text-right">操作</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {items.map((key) => (
                <TableRow key={key.id}>
                  <TableCell className="font-medium">{key.name}</TableCell>
                  <TableCell className="font-mono text-xs">
                    {key.keyPrefix}…
                  </TableCell>
                  <TableCell>
                    <ApiKeyStatusBadge status={key.status} />
                  </TableCell>
                  <TableCell>
                    <div className="flex flex-wrap gap-1">
                      {key.scopes.map((scope) => (
                        <Badge key={scope} variant="outline" className="font-mono">
                          {scope}
                        </Badge>
                      ))}
                    </div>
                  </TableCell>
                  <TableCell className="text-sm text-muted-foreground">
                    {formatDateTime(key.expiresAt)}
                  </TableCell>
                  <TableCell className="text-sm text-muted-foreground">
                    {key.lastUsedAt ? formatDateTime(key.lastUsedAt) : "从未使用"}
                  </TableCell>
                  <TableCell className="text-right">
                    <div className="flex justify-end gap-1">
                      <ConfirmDialog
                        trigger={
                          <Button
                            variant="ghost"
                            size="icon-sm"
                            aria-label="重新生成 API Key"
                          >
                            <RotateCw className="size-4" />
                          </Button>
                        }
                        title="重新生成 API Key？"
                        description="旧 Key 将立即失效，新明文只显示一次。"
                        confirmLabel="重新生成"
                        loading={rotate.isPending}
                        onConfirm={() => onRotate(key.id)}
                      />
                      <ConfirmDialog
                        trigger={
                          <Button
                            variant="ghost"
                            size="icon-sm"
                            aria-label="作废 API Key"
                          >
                            <Trash2 className="size-4 text-destructive" />
                          </Button>
                        }
                        title="作废该 API Key？"
                        description="作废后立即失效，且无法恢复。"
                        confirmLabel="作废"
                        destructive
                        loading={revoke.isPending}
                        onConfirm={() => onRevoke(key.id)}
                      />
                    </div>
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        ) : null}

        {keys.data?.hasMore ? (
          <p className="border-t px-4 py-2 text-xs text-muted-foreground">
            仅显示最近 100 个 Key。
          </p>
        ) : null}
      </CardContent>

      <Dialog open={createOpen} onOpenChange={handleCreateOpenChange}>
        <DialogContent className="sm:max-w-md">
          <DialogHeader>
            <DialogTitle>新建 API Key</DialogTitle>
            <DialogDescription>
              名称用于区分用途；Key 的权限沿用当前账号的 scope。
            </DialogDescription>
          </DialogHeader>
          <form className="space-y-4" onSubmit={handleSubmit(onCreate)}>
            <div>
              <Label htmlFor="keyName" className="mb-1.5">
                名称
              </Label>
              <Input
                id="keyName"
                placeholder="例如：本机 CLI"
                {...register("name")}
              />
              {errors.name ? (
                <p className="mt-1 text-xs text-destructive">{errors.name.message}</p>
              ) : null}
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
                onClick={() => setCreateOpen(false)}
              >
                取消
              </Button>
              <Button type="submit" disabled={create.isPending || isSubmitting}>
                {create.isPending ? (
                  <Loader2 className="size-4 animate-spin" />
                ) : null}
                {create.isPending ? "创建中…" : "创建"}
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>

      <RevealDialog
        keyInfo={revealed}
        open={revealOpen}
        onOpenChange={(open) => {
          setRevealOpen(open);
          if (!open) setRevealed(null);
        }}
      />
    </Card>
  );
}
