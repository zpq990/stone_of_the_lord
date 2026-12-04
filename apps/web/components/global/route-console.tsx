"use client";

import Link from "next/link";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import {
  ArrowRight,
  Bot,
  CalendarClock,
  Clapperboard,
  FilePenLine,
  Loader2,
  Search,
  Sparkles,
  Users,
} from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Textarea } from "@/components/ui/textarea";
import { ErrorState } from "@/components/common/error-state";
import { AggregatePrompt } from "@/components/global/aggregate-prompt";
import { SalesActionConsole } from "@/components/global/sales-action-console";
import { useRoute } from "@/lib/api/queries";
import {
  confidenceLabel,
  intentDescription,
  intentLabel,
  layerLabel,
} from "@/lib/format";
import {
  routeInputSchema,
  type RouteInputValues,
} from "@/lib/validators";

const EXAMPLES = [
  "帮我安排下周拜访客户",
  "查一下最近的拜访记录",
  "写一条朋友圈新品文案",
  "用客户拜访记录做一段口播视频",
  "调研 AI CRM 趋势并写一条朋友圈文案",
];

export function RouteConsole() {
  const [lastInput, setLastInput] = useState("");
  const [submissionSeq, setSubmissionSeq] = useState(0);
  const route = useRoute();
  const {
    register,
    handleSubmit,
    setValue,
    formState: { errors },
  } = useForm<RouteInputValues>({
    resolver: zodResolver(routeInputSchema),
    defaultValues: { input: "" },
  });

  function onSubmit(values: RouteInputValues) {
    setLastInput(values.input.trim());
    setSubmissionSeq((current) => current + 1);
    route.mutate({ input: values.input.trim() });
  }

  const result = route.data;
  const currentResult = !route.isPending && !route.error;
  const intents = currentResult ? (result?.intents ?? []) : [];
  const isMulti = intents.length > 1;

  return (
    <Card>
      <CardHeader>
        <div className="flex items-center gap-2">
          <span className="flex size-8 items-center justify-center rounded-lg bg-primary/10 text-primary">
            <Bot className="size-4" />
          </span>
          <div>
            <CardTitle className="text-base">指令路由</CardTitle>
            <CardDescription>
              输入一句话，全局 Agent 会判断意图并指向对应子 Agent。
            </CardDescription>
          </div>
        </div>
      </CardHeader>
      <CardContent className="space-y-4">
        <form className="space-y-3" onSubmit={handleSubmit(onSubmit)}>
          <Textarea
            rows={3}
            placeholder="例如：帮我安排下周拜访客户"
            aria-invalid={Boolean(errors.input)}
            {...register("input")}
          />
          {errors.input ? (
            <p className="text-xs text-destructive">{errors.input.message}</p>
          ) : null}
          <div className="flex flex-wrap items-center gap-2">
            <Button type="submit" disabled={route.isPending}>
              {route.isPending ? (
                <Loader2 className="size-4 animate-spin" />
              ) : (
                <Sparkles className="size-4" />
              )}
              {route.isPending ? "识别中…" : "识别意图"}
            </Button>
            {EXAMPLES.map((example) => (
              <Button
                key={example}
                type="button"
                variant="outline"
                size="xs"
                onClick={() => setValue("input", example)}
              >
                {example}
              </Button>
            ))}
          </div>
        </form>

        {route.error ? (
          <ErrorState error={route.error} onRetry={() => route.reset()} />
        ) : null}

        {result ? (
          <div className="space-y-4 rounded-xl border bg-muted/20 p-4">
            <div className="flex flex-wrap items-center gap-2">
              {isMulti ? (
                <>
                  <Badge>并行意图</Badge>
                  {intents.map((intent) => (
                    <Badge key={intent} variant="outline">
                      {intentLabel(intent)}
                    </Badge>
                  ))}
                  <Badge variant="outline">{layerLabel(result.layer)}</Badge>
                </>
              ) : (
                <>
                  <Badge>{intentLabel(result.intent)}</Badge>
                  <Badge variant="outline">{layerLabel(result.layer)}</Badge>
                  <Badge variant="secondary">
                    置信度 {confidenceLabel(result.confidence)}
                  </Badge>
                  {result.matched ? (
                    <Badge variant="outline">命中：{result.matched}</Badge>
                  ) : null}
                </>
              )}
            </div>
            <div className="space-y-1">
              <p className="text-sm font-medium">
                “{lastInput}” → {isMulti ? "调研 + 文案" : intentLabel(result.intent)}
              </p>
              <p className="text-sm text-muted-foreground">
                {isMulti
                  ? "检测到同时需要调研与文案，可点击下方一次并行生成。"
                  : intentDescription(result.intent)}
              </p>
            </div>
            {!isMulti && result.intent === "sales" ? (
              <div className="space-y-2 border-t pt-3">
                <p className="text-xs font-medium text-muted-foreground">
                  直接执行（写入前需确认）
                </p>
                <SalesActionConsole
                  key={`${submissionSeq}-${lastInput}`}
                  input={lastInput}
                />
                <p className="text-xs text-muted-foreground">或手动录入：</p>
              </div>
            ) : null}
            {isMulti ? (
              <AggregatePrompt
                key={`${submissionSeq}-${lastInput}`}
                input={lastInput}
                intents={intents}
                disabled={route.isPending}
              />
            ) : null}
            <IntentActions intent={result.intent} intents={intents} />
          </div>
        ) : null}
      </CardContent>
    </Card>
  );
}

function IntentActions({
  intent,
  intents = [],
}: {
  intent: string;
  intents?: string[];
}) {
  if (intents.length > 1) {
    return (
      <div className="flex flex-wrap gap-2">
        <Button asChild size="sm">
          <Link href="/research">
            <Search className="size-4" />
            打开调研 Agent
          </Link>
        </Button>
        <Button asChild variant="outline" size="sm">
          <Link href="/copywriting">
            <FilePenLine className="size-4" />
            打开文案 Agent
          </Link>
        </Button>
      </div>
    );
  }

  if (intent === "sales") {
    return (
      <div className="flex flex-wrap gap-2">
        <Button asChild size="sm">
          <Link href="/sales/cards">
            <Users className="size-4" />
            客户名片
          </Link>
        </Button>
        <Button asChild variant="outline" size="sm">
          <Link href="/sales/visits">
            <CalendarClock className="size-4" />
            新建/查看拜访计划
          </Link>
        </Button>
        <Button asChild variant="outline" size="sm">
          <Link href="/sales/records">
            <Search className="size-4" />
            拜访记录
          </Link>
        </Button>
      </div>
    );
  }

  if (intent === "research") {
    return (
      <div className="flex flex-wrap gap-2">
        <Button asChild size="sm">
          <Link href="/research">
            <Search className="size-4" />
            打开调研 Agent
          </Link>
        </Button>
        <Button asChild variant="outline" size="sm">
          <Link href="/research">
            查看历史报告
            <ArrowRight className="size-4" />
          </Link>
        </Button>
      </div>
    );
  }

  if (intent === "copywriting") {
    return (
      <div className="flex flex-wrap gap-2">
        <Button asChild size="sm">
          <Link href="/copywriting">
            <FilePenLine className="size-4" />
            打开文案 Agent
          </Link>
        </Button>
        <Button asChild variant="outline" size="sm">
          <Link href="/copywriting">
            查看历史文案
            <ArrowRight className="size-4" />
          </Link>
        </Button>
      </div>
    );
  }

  if (intent === "orchestration") {
    return (
      <div className="flex flex-wrap gap-2">
        <Button asChild size="sm">
          <Link href="/video/orchestrate">
            <Users className="size-4" />
            客户数据生成
          </Link>
        </Button>
        <Button asChild variant="outline" size="sm">
          <Link href="/video">
            查看视频任务
            <ArrowRight className="size-4" />
          </Link>
        </Button>
      </div>
    );
  }

  if (intent === "video") {
    return (
      <div className="flex flex-wrap gap-2">
        <Button asChild size="sm">
          <Link href="/video">
            <Clapperboard className="size-4" />
            打开视频 Agent
          </Link>
        </Button>
        <Button asChild variant="outline" size="sm">
          <Link href="/video">
            查看视频任务
            <ArrowRight className="size-4" />
          </Link>
        </Button>
      </div>
    );
  }

  if (intent === "query" || intent === "general") {
    return (
      <div className="flex flex-wrap gap-2">
        <Button asChild variant="outline" size="sm">
          <Link href="/sales/cards">
            查看销售数据
            <ArrowRight className="size-4" />
          </Link>
        </Button>
      </div>
    );
  }

  return (
    <div className="rounded-lg border border-dashed bg-background px-3 py-2 text-sm text-muted-foreground">
      该子 Agent 尚未接入 Web，后续版本会开放。
    </div>
  );
}
