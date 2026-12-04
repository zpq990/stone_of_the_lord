import { PageHeader } from "@/components/common/page-header";
import { AgentStatusGrid } from "@/components/global/agent-status";
import { AggregateConsole } from "@/components/global/aggregate-console";
import { RecentGenerations } from "@/components/global/recent-generations";
import { RecentLists } from "@/components/global/recent-lists";
import { RouteConsole } from "@/components/global/route-console";

export default function GlobalAgentPage() {
  return (
    <div className="space-y-6">
      <PageHeader
        title="全局 Agent"
        description="输入一句话识别意图；销售、调研、文案、视频 Agent 均已可用，也支持调研 + 文案并行生成。"
      />

      <div className="grid items-start gap-4 xl:grid-cols-[1.6fr_1fr]">
        <RouteConsole />
        <AgentStatusGrid />
      </div>

      <section className="space-y-3">
        <div>
          <h2 className="text-sm font-medium">并行生成</h2>
          <p className="text-xs text-muted-foreground">
            一条请求同时启动调研与文案子 Agent，两路 token 在同一条 SSE 中按流标记返回。
          </p>
        </div>
        <AggregateConsole />
      </section>

      <section className="space-y-3">
        <div>
          <h2 className="text-sm font-medium">销售数据概览</h2>
          <p className="text-xs text-muted-foreground">
            展示最近 5 条记录；后端暂无聚合接口，因此不展示总数。
          </p>
        </div>
        <RecentLists />
      </section>

      <section className="space-y-3">
        <div>
          <h2 className="text-sm font-medium">内容生成</h2>
          <p className="text-xs text-muted-foreground">
            最近生成的调研报告与营销文案。
          </p>
        </div>
        <RecentGenerations />
      </section>
    </div>
  );
}
