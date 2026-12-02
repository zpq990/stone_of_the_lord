import {
  Bot,
  CalendarClock,
  Clapperboard,
  FilePenLine,
  Search,
  Users,
  type LucideIcon,
} from "lucide-react";

import { Badge } from "@/components/ui/badge";
import {
  Card,
  CardContent,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { cn } from "@/lib/utils";

interface AgentStatus {
  name: string;
  description: string;
  status: "active" | "planned";
  icon: LucideIcon;
}

const AGENTS: AgentStatus[] = [
  {
    name: "全局 Agent",
    description: "意图路由与数据总览",
    status: "active",
    icon: Bot,
  },
  {
    name: "销售 Agent",
    description: "名片、拜访计划、拜访记录",
    status: "active",
    icon: Users,
  },
  {
    name: "调研 Agent",
    description: "行业调研与引用",
    status: "planned",
    icon: Search,
  },
  {
    name: "文案 Agent",
    description: "营销文案生成",
    status: "planned",
    icon: FilePenLine,
  },
  {
    name: "视频 Agent",
    description: "口播视频剪辑",
    status: "planned",
    icon: Clapperboard,
  },
];

export function AgentStatusGrid() {
  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-base">Agent 状态</CardTitle>
      </CardHeader>
      <CardContent className="space-y-2">
        {AGENTS.map((agent) => {
          const Icon = agent.icon;
          const active = agent.status === "active";
          return (
            <div
              key={agent.name}
              className="flex items-center gap-3 rounded-lg border px-3 py-2"
            >
              <span
                className={cn(
                  "flex size-8 items-center justify-center rounded-lg",
                  active
                    ? "bg-emerald-500/10 text-emerald-600 dark:text-emerald-400"
                    : "bg-muted text-muted-foreground",
                )}
              >
                <Icon className="size-4" />
              </span>
              <div className="min-w-0 flex-1">
                <p className="text-sm font-medium">{agent.name}</p>
                <p className="truncate text-xs text-muted-foreground">
                  {agent.description}
                </p>
              </div>
              <Badge variant={active ? "secondary" : "outline"}>
                {active ? "可用" : "规划中"}
              </Badge>
            </div>
          );
        })}
        <p className="flex items-center gap-1.5 pt-1 text-[11px] text-muted-foreground">
          <CalendarClock className="size-3" />
          调研/文案/视频页面将在后续版本接入
        </p>
      </CardContent>
    </Card>
  );
}
