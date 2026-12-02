"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { useForm } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import { Bot, Loader2, LockKeyhole, UserRound } from "lucide-react";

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
import { useAuth } from "@/lib/auth/session";
import { isApiError } from "@/lib/api/client";
import { loginSchema, type LoginValues } from "@/lib/validators";

export default function LoginPage() {
  const router = useRouter();
  const { status, login } = useAuth();
  const [formError, setFormError] = useState<string | null>(null);
  const {
    register,
    handleSubmit,
    formState: { errors, isSubmitting },
  } = useForm<LoginValues>({
    resolver: zodResolver(loginSchema),
    defaultValues: { username: "", password: "" },
  });

  useEffect(() => {
    if (status === "authenticated") {
      router.replace("/");
    }
  }, [router, status]);

  async function onSubmit(values: LoginValues) {
    setFormError(null);
    try {
      await login(values.username, values.password);
      router.replace("/");
    } catch (error) {
      if (isApiError(error)) {
        if (error.code === "invalid_credentials") {
          setFormError("用户名或密码错误");
          return;
        }
        if (error.code === "rate_limited") {
          setFormError("登录尝试过于频繁，请稍后再试");
          return;
        }
        setFormError(error.message);
        return;
      }
      setFormError("登录失败，请检查后端服务是否可用");
    }
  }

  if (status === "loading") {
    return (
      <div className="flex min-h-screen items-center justify-center bg-muted/30">
        <Loader2 className="size-5 animate-spin text-muted-foreground" />
      </div>
    );
  }

  return (
    <div className="grid min-h-screen lg:grid-cols-[1.1fr_1fr]">
      <section className="relative hidden overflow-hidden bg-zinc-950 p-12 text-zinc-100 lg:flex lg:flex-col lg:justify-between">
        <div className="absolute inset-0 bg-[radial-gradient(circle_at_20%_20%,rgba(45,212,191,0.18),transparent_45%),radial-gradient(circle_at_80%_70%,rgba(59,130,246,0.14),transparent_40%)]" />
        <div className="relative flex items-center gap-3">
          <span className="flex size-10 items-center justify-center rounded-xl bg-teal-400/15 text-teal-300 ring-1 ring-teal-400/30">
            <Bot className="size-5" />
          </span>
          <div>
            <p className="text-base font-semibold tracking-tight">Stone Agent</p>
            <p className="text-xs text-zinc-400">多系统 Agent 交互工作台</p>
          </div>
        </div>

        <div className="relative max-w-lg space-y-5">
          <p className="text-xs font-medium uppercase tracking-[0.2em] text-teal-300/80">
            Global workspace
          </p>
          <h1 className="text-4xl font-semibold leading-tight tracking-tight">
            一套身份，
            <br />
            连接全局与销售 Agent。
          </h1>
          <p className="text-sm leading-6 text-zinc-400">
            全局 Agent 负责意图识别与调度，销售 Agent 负责客户名片、拜访计划与拜访记录。
            调研、文案、视频等子 Agent 将在后续版本接入。
          </p>
        </div>

        <div className="relative grid grid-cols-3 gap-3 text-xs text-zinc-400">
          <div className="rounded-lg border border-white/10 bg-white/[0.03] p-3">
            <p className="text-sm font-medium text-zinc-200">统一账号</p>
            <p className="mt-1">Web 与 CLI 共用一套身份</p>
          </div>
          <div className="rounded-lg border border-white/10 bg-white/[0.03] p-3">
            <p className="text-sm font-medium text-zinc-200">数据隔离</p>
            <p className="mt-1">按用户强制过滤</p>
          </div>
          <div className="rounded-lg border border-white/10 bg-white/[0.03] p-3">
            <p className="text-sm font-medium text-zinc-200">可追溯</p>
            <p className="mt-1">链路 trace 与审计</p>
          </div>
        </div>
      </section>

      <section className="flex items-center justify-center bg-muted/30 px-4 py-12">
        <Card className="w-full max-w-md shadow-sm">
          <CardHeader className="space-y-1">
            <div className="mb-2 flex items-center gap-2 lg:hidden">
              <span className="flex size-8 items-center justify-center rounded-lg bg-primary text-primary-foreground">
                <Bot className="size-4" />
              </span>
              <span className="font-semibold">Stone Agent</span>
            </div>
            <CardTitle className="text-xl">登录工作台</CardTitle>
            <CardDescription>
              使用管理员创建的账号登录。暂无自助注册与找回密码。
            </CardDescription>
          </CardHeader>
          <CardContent>
            <form className="space-y-4" onSubmit={handleSubmit(onSubmit)}>
              <div className="space-y-2">
                <Label htmlFor="username">用户名</Label>
                <div className="relative">
                  <UserRound className="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" />
                  <Input
                    id="username"
                    autoComplete="username"
                    className="pl-9"
                    placeholder="请输入用户名"
                    aria-invalid={Boolean(errors.username)}
                    {...register("username")}
                  />
                </div>
                {errors.username ? (
                  <p className="text-xs text-destructive">{errors.username.message}</p>
                ) : null}
              </div>

              <div className="space-y-2">
                <Label htmlFor="password">密码</Label>
                <div className="relative">
                  <LockKeyhole className="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" />
                  <Input
                    id="password"
                    type="password"
                    autoComplete="current-password"
                    className="pl-9"
                    placeholder="请输入密码"
                    aria-invalid={Boolean(errors.password)}
                    {...register("password")}
                  />
                </div>
                {errors.password ? (
                  <p className="text-xs text-destructive">{errors.password.message}</p>
                ) : null}
              </div>

              {formError ? (
                <p className="rounded-md border border-destructive/30 bg-destructive/5 px-3 py-2 text-sm text-destructive">
                  {formError}
                </p>
              ) : null}

              <Button type="submit" className="w-full" disabled={isSubmitting}>
                {isSubmitting ? (
                  <Loader2 className="size-4 animate-spin" />
                ) : null}
                {isSubmitting ? "登录中…" : "登录"}
              </Button>
            </form>
          </CardContent>
        </Card>
      </section>
    </div>
  );
}
