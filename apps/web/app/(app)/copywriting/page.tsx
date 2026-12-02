import { PageHeader } from "@/components/common/page-header";
import { CopywritingGenerationPanel } from "@/components/generation/copywriting-generation-panel";
import { CopywritingHistory } from "@/components/generation/copywriting-history";

export default function CopywritingPage() {
  return (
    <div className="space-y-4">
      <PageHeader
        title="文案 Agent"
        description="描述目的、风格、受众与平台，逐字流式生成营销文案。"
      />
      <div className="grid items-start gap-4 xl:grid-cols-[1.5fr_1fr]">
        <CopywritingGenerationPanel />
        <CopywritingHistory />
      </div>
    </div>
  );
}
