import Link from "next/link";
import { Users } from "lucide-react";

import { Button } from "@/components/ui/button";
import { PageHeader } from "@/components/common/page-header";
import { OrchestrationHistory } from "@/components/video/orchestration-history";
import { VideoGenerationPanel } from "@/components/video/video-generation-panel";
import { VideoHistory } from "@/components/video/video-history";

export default function VideoPage() {
  return (
    <div className="space-y-4">
      <PageHeader
        title="视频 Agent"
        description="上传图片与配音，生成口播脚本并异步合成视频；也可选择客户与拜访记录，用数据生成汇总视频。"
        actions={
          <Button asChild variant="outline">
            <Link href="/video/orchestrate">
              <Users className="size-4" />
              客户数据生成
            </Link>
          </Button>
        }
      />
      <div className="grid items-start gap-4 xl:grid-cols-[1.5fr_1fr]">
        <VideoGenerationPanel />
        <VideoHistory />
      </div>
      <OrchestrationHistory />
    </div>
  );
}
