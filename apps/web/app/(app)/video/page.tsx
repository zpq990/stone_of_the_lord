import { PageHeader } from "@/components/common/page-header";
import { VideoGenerationPanel } from "@/components/video/video-generation-panel";
import { VideoHistory } from "@/components/video/video-history";

export default function VideoPage() {
  return (
    <div className="space-y-4">
      <PageHeader
        title="视频 Agent"
        description="上传图片与配音，生成口播脚本并异步合成视频；任务在后台渲染，可随时查看进度与历史。"
      />
      <div className="grid items-start gap-4 xl:grid-cols-[1.5fr_1fr]">
        <VideoGenerationPanel />
        <VideoHistory />
      </div>
    </div>
  );
}
