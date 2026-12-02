"use client";

import { useState } from "react";
import { useForm } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import { Loader2, LogOut, ShieldCheck } from "lucide-react";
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
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Separator } from "@/components/ui/separator";
import { isApiError } from "@/lib/api/client";
import { useAuth } from "@/lib/auth/session";
import { roleLabel } from "@/lib/format";
import {
  changePasswordSchema,
  type ChangePasswordValues,
} from "@/lib/validators";

export function AccountPanel() {
  const { user, changePassword, logout } = useAuth();
  const [formError, setFormError] = useState<string | null>(null);
  const {
    register,
    handleSubmit,
    formState: { errors, isSubmitting },
  } = useForm<ChangePasswordValues>({
    resolver: zodResolver(changePasswordSchema),
    defaultValues: { oldPassword: "", newPassword: "", confirmPassword: "" },
  });

  if (!user) return null;

  async function onSubmit(values: ChangePasswordValues) {
    setFormError(null);
    try {
      await changePassword(values.oldPassword, values.newPassword);
      toast.success("密码已修改，请使用新密码重新登录");
    } catch (error) {
      if (isApiError(error)) {
        if (error.code === "invalid_credentials") {
          setFormError("当前密码错误");
          return;
        }
        setFormError(error.message);
        return;
      }
      setFormError("修改失败，请稍后重试");
    }
  }

  return (
    <div className="grid gap-4 lg:grid-cols-[1fr_1.1fr]">
      <Card>
        <CardHeader>
          <CardTitle className="flex items-center gap-2 text-base">
            <ShieldCheck className="size-4 text-muted-foreground" />
            账号信息
          </CardTitle>
          <CardDescription>账号由管理员创建，暂无自助注册与找回密码。</CardDescription>
        </CardHeader>
        <CardContent className="space-y-4">
          <div>
            <p className="text-xs text-muted-foreground">用户名</p>
            <p className="text-sm font-medium">{user.username}</p>
          </div>
          <div>
            <p className="text-xs text-muted-foreground">角色</p>
            <Badge variant="secondary">{roleLabel(user.role)}</Badge>
          </div>
          <div>
            <p className="mb-1 text-xs text-muted-foreground">权限范围</p>
            <div className="flex flex-wrap gap-1">
              {user.scopes.map((scope) => (
                <Badge key={scope} variant="outline" className="font-mono">
                  {scope}
                </Badge>
              ))}
            </div>
          </div>
          <Separator />
          <Button
            variant="outline"
            onClick={() => {
              void logout();
            }}
          >
            <LogOut className="size-4" />
            退出登录
          </Button>
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle className="text-base">修改密码</CardTitle>
          <CardDescription>
            修改成功后，所有设备的刷新令牌都会失效，需要重新登录。API Key 不受影响。
          </CardDescription>
        </CardHeader>
        <CardContent>
          <form className="space-y-4" onSubmit={handleSubmit(onSubmit)}>
            <div>
              <Label htmlFor="oldPassword" className="mb-1.5">
                当前密码
              </Label>
              <Input
                id="oldPassword"
                type="password"
                autoComplete="current-password"
                {...register("oldPassword")}
              />
              {errors.oldPassword ? (
                <p className="mt-1 text-xs text-destructive">
                  {errors.oldPassword.message}
                </p>
              ) : null}
            </div>
            <div>
              <Label htmlFor="newPassword" className="mb-1.5">
                新密码
              </Label>
              <Input
                id="newPassword"
                type="password"
                autoComplete="new-password"
                {...register("newPassword")}
              />
              {errors.newPassword ? (
                <p className="mt-1 text-xs text-destructive">
                  {errors.newPassword.message}
                </p>
              ) : null}
            </div>
            <div>
              <Label htmlFor="confirmPassword" className="mb-1.5">
                确认新密码
              </Label>
              <Input
                id="confirmPassword"
                type="password"
                autoComplete="new-password"
                {...register("confirmPassword")}
              />
              {errors.confirmPassword ? (
                <p className="mt-1 text-xs text-destructive">
                  {errors.confirmPassword.message}
                </p>
              ) : null}
            </div>

            {formError ? (
              <p className="rounded-md border border-destructive/30 bg-destructive/5 px-3 py-2 text-sm text-destructive">
                {formError}
              </p>
            ) : null}

            <Button type="submit" disabled={isSubmitting}>
              {isSubmitting ? <Loader2 className="size-4 animate-spin" /> : null}
              {isSubmitting ? "提交中…" : "修改密码"}
            </Button>
          </form>
        </CardContent>
      </Card>
    </div>
  );
}
