import { PageHeader } from "@/components/common/page-header";
import { ResearchGenerationPanel } from "@/components/generation/research-generation-panel";
import { ResearchHistory } from "@/components/generation/research-history";

export default function ResearchPage() {
  return (
    <div className="space-y-4">
      <PageHeader
        title="调研 Agent"
        description="输入主题，逐字流式生成调研报告；结果自动保存，可随时回看。"
      />
      <div className="grid items-start gap-4 xl:grid-cols-[1.5fr_1fr]">
        <ResearchGenerationPanel />
        <ResearchHistory />
      </div>
    </div>
  );
}
