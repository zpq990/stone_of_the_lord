# Stone Agent

多系统 Agent 交互系统。当前处于 **M1 + Web UI + pgvector RAG + 全量网关 Pipeline + 视频子 Agent + 数据 → 视频跨 Agent 编排 + NL 销售执行 + 多子流聚合 / 自动多意图建议 / aggregate 按意图拆分输入（含取消/重试/自动重试、检索索引、素材库复用、上传魔数校验/用户存储配额；字幕词级时间戳 / AI 分镜 / 素材语义挑选 / Pillow 生成式数据卡片；搜索 Tool 抽象与按用户 Redis 缓存；任务所有权与租约；编排与独立视频/生成任务跨 worker 取消；Redis 并发槽租约；SSE 跨 worker token/聚合流回放；Redis 共享熔断；有界 shutdown；周期回收 advisory lock 互斥；NATS JetStream 事件总线（可选）；Prometheus 指标与多 worker 压测脚本；Redis 主从手动故障演练；限流降级、service token 隔离与剩余 Redis 强依赖降级）**：M0 后端 + CLI 闭环之上，接入**调研 / 文案 Agent**（SSE 逐 token 流式）、**视频 Agent**（图片 + 可选配音/TTS → 口播脚本 → ffmpeg 异步合成 MP4，可选字幕烧录、TTS 词级时间戳与音色/语速选择、AI 分镜与素材库语义挑选）、**跨 Agent 编排**（销售客户/拜访数据 → 视频脚本 → 成片，或直接生成竖屏数据卡片）与**自然语言销售执行**（一句话查询客户/创建名片/拜访/记录，确认后落库），OpenCode Go、SearXNG 适配与 **pgvector 统一检索/历史 RAG**；Web UI 已覆盖**全局 Agent、销售 Agent、调研 Agent、文案 Agent、视频、客户数据生成**，以及账号 / API Key 管理。网关规则未命中支持 **LLM 兜底**，并提供统一入口 `POST /api/v1/gateway/dispatch`（单意图 + `aggregate` 多子流、sync/stream/async、按 intent 熔断与审计）；内部**关键词/向量/混合检索**、任务**状态 SSE**、Cookie 端点 **Origin 校验**与**日志脱敏**均已落地。搜索已封装为与 LangChain `BaseTool` 同形状的 `SearchTool`，并按 tenant/user 缓存结果；任务表已具备 owner/lease/heartbeat 与终态 fencing，取消信号通过 Redis 跨 worker 送达真正持有 producer 的实例（默认仍单 worker）；生成 token 已写入 Redis Stream，任意 worker 可按 `after`/`Last-Event-ID` 回放并接管 SSE 连接；周期回收已用 PostgreSQL 事务级 advisory lock 保证每轮单 worker 执行；事件总线可选 NATS JetStream（多 worker 共享 durable consumer）；research 已落地首个 LangGraph 深度调研图（查询规划 → 并行搜索 → 反思补查），跨 Agent LangGraph 编排仍后置。

设计与契约：`docs/多系统Agent交互系统-架构与详细设计.md`（v1.51）。开发进度、验证状态与待办：`docs/开发任务与进度.md`；如何测试与测试标准：`docs/测试指南.md`（项目测试标准）；风险与已知问题：`docs/风险与已知问题.md`；告警规则与部署边界：`docs/告警规则.md`；Redis 主从演练：`docs/Redis故障演练.md`；Redis 高可用：`docs/Redis高可用.md`。

## 目录

```
backend/          FastAPI 后端（app/、migrations/、scripts/、tests/）
apps/cli/         Typer CLI（stone）
apps/web/         Next.js Web UI（全局 / 销售 / 调研 / 文案 / 视频 / 客户数据生成）
config/           网关规则等非敏感配置
infra/            docker-compose 与本地回退说明
docs/             设计文档
spike/            早期技术验证脚本
```

## 环境要求

- Python 3.12（`uv` 管理，`uv sync` 会自动准备）
- PostgreSQL 16+（本机 18 亦可）
- Redis 7+（限流/生成并发/任务流/幂等/实例检测使用；refresh token 自 v1.45 起存 PostgreSQL；仅跑测试时可用 fakeredis 替代）
- 可选：MinIO（默认本地文件存储，`STONE_STORAGE_BACKEND=local` 即可不装）
- 可选：ffmpeg / ffprobe 4.4+（视频合成需要；不在 PATH 时用 `STONE_FFMPEG_PATH` / `STONE_FFPROBE_PATH` 指定绝对路径）

## 快速开始（本机 PostgreSQL）

```bash
# 1. 依赖（uv sync + editable 安装；Windows 建议直接跑 bootstrap）
bash scripts/bootstrap.sh          # Windows PowerShell: ./scripts/bootstrap.ps1

# 2. 配置：复制模板并填入 DSN
cp .env.example .env
#   STONE_DATABASE_URL=postgresql+asyncpg://postgres:<password>@127.0.0.1:5432/stone_agent_dev
#   STONE_TEST_DATABASE_URL=.../stone_agent_test
#   注意：不要复用其它项目已有的 stone 库

# 3. 建库（示例）
psql -U postgres -h 127.0.0.1 -p 5432 -c "CREATE DATABASE stone_agent_dev;"
psql -U postgres -h 127.0.0.1 -p 5432 -c "CREATE DATABASE stone_agent_test;"

# 4. 迁移 + JWT 密钥 + 管理员
cd backend
uv run alembic upgrade head
uv run python -m scripts.gen_jwt_keys
uv run python -m scripts.seed_admin --username admin
cd ..

# 5. 启动（默认单 worker：进程内事件总线；端口约定见 docs/端口分配.md）
cd backend && uv run uvicorn app.main:app --port 9560 --workers 1

# 可选：多 worker 使用 NATS JetStream 事件总线
#   docker compose -f infra/docker-compose.yml up -d nats
#   STONE_EVENT_BUS_BACKEND=nats STONE_NATS_URL=nats://127.0.0.1:9565 \
#     uv run uvicorn app.main:app --port 9560 --workers 2
```

> 没有 Redis 且无管理员权限时，可用开发用的 fakeredis TCP 服务（**不要用于生产**）：
>
> ```bash
> cd backend && uv run python -m scripts.run_fake_redis --port 6379
> ```

健康检查：

```bash
curl -s http://127.0.0.1:9560/health
curl -s http://127.0.0.1:9560/ready    # db/redis/storage/event_bus
curl -s http://127.0.0.1:9560/metrics  # Prometheus（进程内；内网暴露）
```

## Docker Compose（MinIO + SearXNG + NATS）

PostgreSQL 使用本机 **5432**、Redis 使用本机 **6379**，不放进 compose。NATS（9565/9566）为 v1.30 可选事件总线，只有多 worker 时才需要。

```bash
docker compose -f infra/docker-compose.yml up -d
# MinIO API 9561 / 控制台 9562
# SearXNG 9563（仅本机可访问，JSON 输出已开启）
```

SearXNG 自检（返回 JSON 即正常）：

```bash
curl -s "http://127.0.0.1:9563/search?q=test&format=json" | head -c 200
```

> 本机没有 Docker/WSL 时无法启动 SearXNG：把 `STONE_SEARCH_PROVIDER` 设为 `none`（或保持 `searxng`，生成会自动降级并在 `done.search_degraded` 标注）。生产环境的 `SEARXNG_SECRET` 必须通过环境变量覆盖，不要使用 compose 里的开发占位值。

## CLI

```bash
# 安装为命令（uv workspace 内）
uv run stone --help

stone config set-url http://127.0.0.1:9560
stone auth set-key            # 交互粘贴 API Key（需先在账号下创建 Key）
stone auth status
stone sales cards create --name 张三 --company 某公司
stone sales cards list
stone sales visits create --customer-id <id> --planned-at 2026-12-05T10:00:00Z
stone sales records create --customer-id <id> --content "沟通顺利"

# M1：调研 / 文案（SSE 流式）
stone research create "2026 年 AI Agent 行业趋势"
stone research list
stone research get <result_id>
stone copywriting create "朋友圈新品推广" --style 轻松 --audience 老客户 --platforms 朋友圈
stone copywriting list
stone models list
```

## Web UI（Next.js，端口 3000）

已覆盖全局 Agent、销售 Agent、调研 Agent、文案 Agent、视频与客户数据生成。全局 Agent 识别为销售意图后会**自动解析一句话并展示待确认预览**：可查询客户，或确认后创建名片/拜访计划/拜访记录；多个同名客户会给出候选，过期或重复确认有明确提示。调研/文案支持 SSE 逐字流式生成、模型选择、搜索降级提示、历史与详情；停止接收后后台继续生成并可轮询出结果，也可再点“取消后台生成”真正终止服务端任务。视频页支持多图 + 可选配音**上传或从素材库复用**、异步渲染进度、脚本展示与成片播放/下载（成片经带 Bearer 的 Blob URL 播放）；running/queued 时可在详情页取消。客户数据生成页支持选择 1–10 位客户与拜访记录（或每位客户最近 N 条），图片/音频可从本地上传或**直接复用素材库**（支持一键选最近 5 张），创建编排任务；详情页展示取数来源、步骤进度与成片；客户名片详情可一键深链预选。运行中的编排可在详情页取消（确认框；同时终止 ffmpeg 并释放并发槽），失败后可重试为一条新任务。

```bash
cd apps/web
npm ci
cp .env.example .env.local
npm run dev          # http://127.0.0.1:3000
```

> 必须用 `127.0.0.1` 打开（不要用 `localhost`），否则 CORS 与刷新 Cookie 不生效。后端需先启动在 9560。

前端质量门：

```bash
cd apps/web
npm run lint && npm run typecheck && npm test && npm run build
```

## pgvector 统一检索（可选能力）

- 数据库需具备 pgvector 扩展：本机 PostgreSQL 可 `CREATE EXTENSION vector`；CI 使用 `pgvector/pgvector:pg16`。
- `alembic upgrade head` 会创建扩展与 `embedding_doc` 表（HNSW 余弦索引）。
- 默认 embedding：本地 fastembed `BAAI/bge-small-zh-v1.5`（512 维）。首次使用会下载模型到 `backend/.data/fastembed`；国内网络可设置 `HF_ENDPOINT=https://hf-mirror.com`。
- 无模型/离线时检索自动降级为 keyword；测试/CI 使用 `STONE_EMBEDDING_PROVIDER=hash`。
- 历史数据重建索引：

```bash
cd backend
uv run python -m scripts.reindex_embeddings            # 全量
uv run python -m scripts.reindex_embeddings --user admin
```

- 统一检索接口（service JWT + 用户上下文）：

```bash
POST /internal/retrieval/search
{"query":"AI Agent 趋势","entities":["research_report","copywriting","orchestration_run"],"topK":3,"mode":"hybrid"}
# -> {results:[{entityType,entityId,title,snippet,url,score,source}], degraded:false}
```

调研/文案生成会自动检索同用户的历史内容，注入 prompt，并在结果的 citations/sources 中以 `source:"history"` + 相对 URL 返回；Web 详情页显示“历史参考”卡片。编排任务也会被索引：正文含 `brief` + 客户/拜访摘要（不含联系方式），URL 指向 `/video/runs/{id}`；具备 `sales:rw + video:rw` 的用户在网关 `intent=query` 的 `references` 中可看到 `entity:"orchestration_run"`。`reindex_embeddings` 同时重建三类索引。

## M1 生成接口（SSE）

```bash
curl -N -X POST http://127.0.0.1:9560/api/v1/agents/research \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"topic":"2026 年 AI Agent 行业趋势","model":"llm/deepseek-v4-pro"}'
# 预期：event: meta -> event: token ... -> event: done {result_id}

# 深度调研：LangGraph 规划多查询 -> 并行搜索 -> 反思补查（需开启搜索）
curl -N -X POST http://127.0.0.1:9560/api/v1/agents/research \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"topic":"2026 年 AI Agent 行业趋势","depth":"deep"}'
# 预期同上；规划/反思失败时回退为标准单查询，超时 90s 后回退

# 断连/换 worker 后回放：after 为上一帧的 id；也可用 Last-Event-ID 头
curl -N "http://127.0.0.1:9560/api/v1/stream/<task_id>?after=<stream_id>" \
  -H "Authorization: Bearer $TOKEN"
# 预期：先补发 meta，再补发 after 之后的 token，最后 done；不含已接收的帧

curl -s http://127.0.0.1:9560/api/v1/agents/research -H "Authorization: Bearer $TOKEN"
curl -s http://127.0.0.1:9560/api/v1/tasks/<task_id> -H "Authorization: Bearer $TOKEN"

# 真正取消后台 research/copywriting 任务（停止接收后仍可调用）
curl -s -X POST http://127.0.0.1:9560/api/v1/tasks/<task_id>/cancel \
  -H "Authorization: Bearer $TOKEN"
# -> 200 {status:"failed", result:{error:"cancelled"}}；重复取消/终态 409，他人 404，非该类型 400
```

- **取消传播（v1.33）**：research/copywriting 与视频任务在创建后各起一个 owner watcher，按 `STONE_CANCELLATION_POLL_SECONDS`（默认 0.5s）读取 Redis 信号 `task:cancel:v1:<agent_task_id>`；命中后取消本地 producer/ffmpeg，由 owner 写 failed + `result.error="cancelled"`、发 SSE `error code=cancelled` 并释放并发槽。取消端点写信号后最多等待 `STONE_CANCELLATION_WAIT_SECONDS`（默认 2s），超时仍返回 running，由前端继续轮询。信号 TTL 默认 3600s；Redis 不可用时端点返回 503，任务继续运行（租约回收兜底）。

- **跨 worker 回放**：research/copywriting 与 gateway aggregate 的 SSE 帧写入 Redis Stream（`task:stream:v1:<id>`），producer 在没有客户端连接时也继续写入；任意 worker 的 `GET /api/v1/stream/{task_id}`（单任务）或 `GET /api/v1/stream/aggregate/{aggregate_id}`（聚合）都能按游标补发并 tail 到完成。Web 端在 `stream_incomplete`/网络中断时自动 GET 续传。
- 回放有保留期：默认 1 小时、最多 20000 帧（`STONE_TASK_STREAM_*`）；过期或超长后回退为任务状态流（单任务只有 `done/result_id`，无 token）。aggregate 流在 registry 过期后返回 404；两者都不恢复执行，worker 崩溃只保留已写入帧。
- **没有 LLM key** 时可用 `STONE_LLM_PROVIDER=mock` 验证完整链路。
- `STONE_LLM_DEFAULT_MODEL` 可写别名（`llm/deepseek-v4-pro`）或真实模型名（`deepseek-v4-pro`），两种都支持。
- **深度调研（v1.31）**：`depth=deep` 在 `prepare` 阶段运行 LangGraph（规划最多 4 个查询 → 并行搜索 → 最多 1 次反思补查），复用现有任务、租约、并发槽、SSE 与搜索缓存；默认 90s 超时，规划/反思/整图失败会回退为标准单查询。`depth` 默认 `standard`；deep 必须 `useSearch=true`，否则 400 `deep_research_requires_search`；`STONE_RESEARCH_DEEP_ENABLED=false` 时 400 `deep_research_disabled`。参数见 `STONE_RESEARCH_DEEP_MAX_QUERIES/MAX_ROUNDS/MAX_RESULTS/LLM_MAX_TOKENS/TIMEOUT_SECONDS`；无 checkpoint/断点续跑，跨 Agent LangGraph 编排仍后置。
- **没有 SearXNG** 时保持 `STONE_SEARCH_PROVIDER=searxng` 会自动降级；也可显式设为 `none`（`mock` 仅测试），降级状态在 `done.search_degraded` 标注。
- `purpose` 最长 64 字符（与数据库一致）。
- 每用户并发生成上限默认 2，超出返回 429。

## 网关 Pipeline（统一分发）

```bash
# 自动多意图建议：route 返回可选的 intents（仅建议，不自动执行）
curl -s -X POST http://127.0.0.1:9560/api/v1/gateway/route \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"input":"调研 AI CRM 趋势并写一条朋友圈文案"}'
# -> {intent:"copywriting",...,"intents":["research","copywriting"]}；单意图输入 intents 为 null
# 全局页据此展示“并行意图”卡片，用户点击后才以 responseMode=aggregate 启动两路

# 自动识别意图 -> research -> 默认 stream（转发 SSE）
curl -N -X POST http://127.0.0.1:9560/api/v1/gateway/dispatch \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"input":"帮我调研 2026 AI Agent 趋势","payload":{"useSearch":false}}'

# 显式意图 + 异步：立即返回 202，用 taskId 轮询/订阅状态
curl -s -X POST http://127.0.0.1:9560/api/v1/gateway/dispatch \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"input":"帮我调研 2026 AI Agent 趋势","intent":"research","responseMode":"async"}'
# -> {taskId,status:"running",statusUrl:"/api/v1/tasks/<id>",streamUrl:"/api/v1/stream/<id>",...}

# 数据查询：按 scope 返回销售名片 + 历史 RAG 引用
curl -s -X POST http://127.0.0.1:9560/api/v1/gateway/dispatch \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"input":"张三","intent":"query"}'

# 多子流聚合：一条请求并行跑调研 + 文案，单 SSE 按 stream_id 标记
curl -N -X POST http://127.0.0.1:9560/api/v1/gateway/dispatch \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"input":"AI CRM 市场趋势，写一条朋友圈新品文案","responseMode":"aggregate","intents":["research","copywriting"],"payload":{"useSearch":false}}'
```

- `aggregate`：仅支持 `research` + `copywriting` 两路，必须传 2 个及以上且不重复的可流式 `intents`；也可先调 `/gateway/route` 获取自动建议后由用户点击启动。执行前会按意图拆分混合输入（如“调研 X 并写一条朋友圈文案”），拆分不可靠时回退完整 input；显式 `payload.topic` / `payload.purpose` 优先。帧为 `meta`（含 `aggregate_id` 与两路 `task_id`）/ `token`（带 `stream_id`）/ `stream_done` / `stream_error`，全部结束发一次 `done{status}`。子流失败不会中断另一路；每个子流仍可用 `/api/v1/tasks/{id}` 与对应结果端点查询。断线后可用 `GET /api/v1/stream/aggregate/{aggregate_id}?after=<frame-id>`（或 `Last-Event-ID`）在任意 worker 回放；一次性预占两路并发槽位，所以用户已有生成任务时会 429。
- `research` / `copywriting`：`stream`（默认）或 `async`；`query` / `sales` / `general`：仅 `sync`；`video` / `orchestration`：仅 `async`（`auto`/`async` 都返回 202，`sync`/`stream` 返回 400）。
- `query` 的 `references` 会按 scope 合并调研/文案历史与编排任务（编排需同时具备 `sales:rw + video:rw`）；`orchestration` 需要同时具备 `sales:rw` 与 `video:rw`，返回体额外包含 `runId` / `runUrl`。
- `sales` 返回 `needs_structured_request` 与结构化端点链接，不基于自然语言直接写入。
- 每个 intent 的熔断状态默认存 Redis（`gateway:breaker:v1:<intent>`），多 worker 共享；只统计上游错误；OPEN 时 503 + `Retry-After`。Redis 故障/超时 fail-open。每次分发写 `audit_log gateway.dispatch`。
- 配置：`STONE_GATEWAY_BREAKER_BACKEND`（`redis`/`memory`）、`STONE_GATEWAY_BREAKER_ENABLED/FAILURE_THRESHOLD/COOLDOWN_SECONDS/HALF_OPEN_PROBES`、探针租约 `STONE_GATEWAY_BREAKER_PROBE_LEASE_SECONDS`、状态 TTL `STONE_GATEWAY_BREAKER_STATE_TTL_SECONDS`、Redis 操作上限 `STONE_GATEWAY_BREAKER_REDIS_TIMEOUT_SECONDS`。

## 视频子 Agent（异步 ffmpeg）

图片（0–10 张，PNG/JPEG/WebP，单张 ≤20MB）+ 可选配音（MP3/WAV/M4A/OGG/FLAC/AAC，≤100MB）→ LLM 口播脚本 → ffmpeg 合成 H.264 + AAC MP4。**未选满目标数量（默认 5 张）时**，脚本生成后会额外调用一次 LLM，按脚本内容从素材库（`type=image`、最近 50 张候选、文件名作为语义信号）挑选并排序补齐；LLM 失败/非法 JSON 时回退最近素材，任务不失败。用户选择的图片始终排在自动图片之前；0 张且素材库无可用图片时创建返回 400（`details.reason=no_image_materials`）。分辨率/方向跟随首图（长边上限 1920），其余图片等比缩放 + 黑边填充；有音频时时长跟随音频，无音频时每图 3 秒并混入静音 AAC。可选 `tts=true` 由脚本自动合成配音（Edge TTS，时长跟随生成语音；与上传音频互斥）；可选 `subtitles=true` 把脚本按句切分后烧录为画面字幕（ASS/libass，字体由 `STONE_VIDEO_SUBTITLE_FONT` 控制，默认微软雅黑）；TTS 开启时优先用 Edge TTS `SentenceBoundary` 把每句字幕钉在真实发音时间，边界缺失/文本不匹配时回退字符占比。可选 `storyboard=true` 追加一次 LLM 调用输出「镜头 → 连续句子区间 + 画面建议」，图片按最终顺序连续分配给镜头，画面切换与语音句子同步；分镜失败自动降级为按句均分，不失败任务。

```bash
# 1. 上传素材（返回 material id；需 video:rw）
curl -s -X POST http://127.0.0.1:9560/api/v1/files \
  -H "Authorization: Bearer $TOKEN" -F "file=@first.png;type=image/png"

# 2. 创建任务（202）
curl -s -X POST http://127.0.0.1:9560/api/v1/agents/video/jobs \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"brief":"用图片做一段口播","imageMaterialIds":["<id1>","<id2>"],"audioMaterialId":"<audio-id>","subtitles":true,"tts":false}'
# 也可不传 audioMaterialId，改传 "tts":true 由脚本生成配音；两者不能同时使用
# imageMaterialIds 可传 [] 或少于目标数量：脚本生成后由服务端从素材库挑选补齐
# -> {jobId, taskId, status:"queued", statusUrl, streamUrl, jobUrl}

# 3. 轮询详情 / 任务状态（也可走 /api/v1/stream/{taskId} 的 progress 帧）
curl -s http://127.0.0.1:9560/api/v1/agents/video/jobs/<jobId> -H "Authorization: Bearer $TOKEN"

# 3.1 取消 queued/running 任务（200；跨 worker 信号，owner 终止 ffmpeg 并释放槽）
curl -s -X POST http://127.0.0.1:9560/api/v1/agents/video/jobs/<jobId>/cancel \
  -H "Authorization: Bearer $TOKEN"
# -> 200 {status:"failed", error:"Video task cancelled"}；终态重复取消 409，他人 404

# 4. 下载成片（detail 的 downloadUrl）
curl -s -o out.mp4 http://127.0.0.1:9560/api/v1/files/<outputMaterialId> -H "Authorization: Bearer $TOKEN"
```

- 也可从统一网关进入：`POST /api/v1/gateway/dispatch`，body `{"input":"...","intent":"video","responseMode":"async","payload":{"imageMaterialIds":[...],"audioMaterialId":"...","subtitles":true,"tts":false}}`。
- 单用户同时 1 个视频任务（超出 429）；未安装 ffmpeg 时提交返回 503 `video_renderer_unavailable`；TTS 不可用时返回 503 `tts_unavailable`。
- TTS 由 `STONE_VIDEO_TTS_PROVIDER` 控制：`edge`（默认，微软在线语音，无需 Key，需联网）、`mock`（静音占位，测试用）、`none`；音色/语速用 `STONE_VIDEO_TTS_VOICE` / `STONE_VIDEO_TTS_RATE`。开启 TTS 会把口播脚本发送到微软在线语音服务；编排场景涉及客户资料时请先确认合规要求。
- 默认单 worker 部署；服务启动时只把**租约已过期或从未设置**的遗留 `queued/running` 视频任务置为 failed（`lease_expired` / `server_restarted`），活跃租约不受影响，不自动重跑。
- 配置见 `.env.example` 的 `STONE_VIDEO_*` / `STONE_FFMPEG_PATH`；字幕字体用 `STONE_VIDEO_SUBTITLE_FONT`；TTS 用 `STONE_VIDEO_TTS_*`；分镜用 `STONE_VIDEO_STORYBOARD_MAX_SHOTS` / `STONE_VIDEO_STORYBOARD_MAX_TOKENS`；素材语义挑选用 `STONE_VIDEO_AUTO_MATERIAL_ENABLED` / `TARGET` / `CANDIDATES` 与 `STONE_VIDEO_MATERIAL_MAX_TOKENS` / `TIMEOUT_SECONDS`；上传上限按类型由 `STONE_UPLOAD_MAX_BYTES_IMAGE/AUDIO/VIDEO` 控制。

## 素材库复用

上传过的图片/音频可在普通视频页与编排页直接复用，无需重复上传；接口按类型筛选、按创建时间倒序分页，并保持用户隔离。

```bash
# 列出最近图片（type 可为 image/audio/video/text/document）
curl -s "http://127.0.0.1:9560/api/v1/files?type=image&limit=24" -H "Authorization: Bearer $TOKEN"
# -> {items:[{id,type,filename,mimeType,sizeBytes,source,downloadUrl,createdAt}],nextCursor,hasMore}
```

- 普通视频页与编排页支持从素材库多选 0–10 张图片、单选音频；也可一键自动选最近 5 张（仍受 10 张上限约束）。
- 未选满时由服务端在脚本生成后按脚本语义挑选补齐（默认目标 5 张，用户图片在前）；语义只依据文件名，不做视觉理解。
- 图片顺序即画面顺序，素材库图片排在本地新上传之前；音频二选一，后选覆盖。
- 仅用素材库素材即可提交，无需再上传文件；上传成功后素材会进入素材库。
- 列表 `downloadUrl` 为 `/api/v1/files/{id}`，展示时仍需携带 Bearer。

## 自然语言销售执行

全局 Agent 识别为「销售」后，会调用执行链路把一句话解析成受白名单约束的动作；**写操作先返回预览，确认后才落库**。需要 `sales:rw`。

```bash
# 1. 解析（查询会直接返回结果；写操作返回待确认预览）
curl -s -X POST http://127.0.0.1:9560/api/v1/agents/sales/actions/plan \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"input":"下周三上午十点去拜访张三，聊续约","clientContext":{"timeZone":"Asia/Shanghai"}}'
# -> {status:"needs_confirmation", pendingActionId, summary, preview:[{label,value}], expiresAt}
#    或 {status:"needs_clarification", message, candidates:[...]}
#    或 {status:"completed", action:"query_cards", items:[...]}

# 2. 确认执行（10 分钟内有效；幂等键防重复）
curl -s -X POST http://127.0.0.1:9560/api/v1/agents/sales/actions/<pendingActionId>/confirm \
  -H "Authorization: Bearer $TOKEN" -H "Idempotency-Key: $(uuidgen)"
# -> 201 {status:"created", action, message, entity, links}
```

- 首版支持：查询客户、创建客户名片、创建拜访计划、创建拜访记录；更新/取消/删除/批量操作不执行，返回澄清。
- 客户按姓名搜索：找不到会提示；多个同名返回候选，由用户选择后重新解析，不自动猜测或自动建客户。
- 待确认动作存 Redis（默认 TTL 600s）；过期/已确认返回 409 `action_expired`，不存在/越权 404。
- 审计记录 `sales.action.plan/confirm/cancel`，不写输入原文与联系方式。

## 跨 Agent 编排：数据 → 视频

销售数据（客户名片 + 拜访记录）既影响**口播脚本**，也可直接成为画面。两种画面来源二选一：

- `imageSource="library"`（默认）：用户上传或从素材库选择 0–10 张图片 + 可选音频（未选满时由子视频自动从素材库挑选补齐）。
- `imageSource="generate"`：不读取图片素材，按所选客户资料用 Pillow 生成**封面 + 每位客户一张客户卡 + 汇总卡**（竖屏 1080×1920，最多 10 张；客户过多时只生成前几位客户卡，汇总卡仍统计全部客户与拜访）。卡片只放姓名/公司/职位/标签/拜访日期、结果与摘要，不含手机号/微信/邮箱/地址；可按均分节奏切换，支持 TTS 与字幕（数据卡片模式忽略 AI 分镜，避免句子长度导致卡片一闪而过）。

一次可选 1–10 位客户，产出**一条汇总成片**（不做一客户一片；TTS、字幕与 AI 分镜可选，TTS 与上传音频互斥）。需要同时具备 `sales:rw` 与 `video:rw`。

```bash
# 1. 创建编排任务（202）。visitRecordIds 省略/null = 每位客户最近 N 条；[] = 不取拜访
curl -s -X POST http://127.0.0.1:9560/api/v1/agents/orchestration/runs \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{
    "brief":"根据本周拜访记录做一段客户回访口播",
    "customerCardIds":["<card-1>","<card-2>"],
    "visitRecordIds":null,
    "visitLimitPerCustomer":5,
    "imageMaterialIds":["<img-1>","<img-2>"],
    "audioMaterialId":"<audio-id>"
  }'
# -> {runId, taskId, status:"queued", statusUrl, streamUrl, runUrl}

# 1b. 生成式数据卡片：与 imageMaterialIds 互斥（同时传会 400 image_source_conflict）
curl -s -X POST http://127.0.0.1:9560/api/v1/agents/orchestration/runs \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{
    "brief":"12 月客户回访回顾",
    "customerCardIds":["<card-1>","<card-2>"],
    "imageSource":"generate",
    "imageMaterialIds":[],
    "subtitles":true
  }'
# 完成后详情返回 imageSource="generate"、cardPlan{source:"pillow",width,height,cards[]}、imageMaterialIds=[]

# 2. 详情（含 steps[]、sources 快照、videoJobId、成片 downloadUrl）
curl -s http://127.0.0.1:9560/api/v1/agents/orchestration/runs/<runId> -H "Authorization: Bearer $TOKEN"
curl -s "http://127.0.0.1:9560/api/v1/agents/orchestration/runs?status=running&limit=10" -H "Authorization: Bearer $TOKEN"

# 3. 取消运行中的任务（200）；终态再取消返回 409
curl -s -X POST http://127.0.0.1:9560/api/v1/agents/orchestration/runs/<runId>/cancel -H "Authorization: Bearer $TOKEN"

# 4. 失败后重试（202，创建一条新 run；旧记录保留）
curl -s -X POST http://127.0.0.1:9560/api/v1/agents/orchestration/runs/<runId>/retry -H "Authorization: Bearer $TOKEN"
```

- 步骤：`collect`（创建请求内同步完成）→ `video`（异步子视频任务）；整体进度 `10 → 15 + 子进度 × 0.8 ≤ 95 → 100`。
- 取消为协作式：编排 runner 在下一个轮询点停止并取消子视频（终止 ffmpeg、释放视频并发槽），run/step/父任务置 failed、`stage="cancelled"`；端点最多等待 10s。
- 跨 worker 取消（v1.24 / v1.33）：编排取消即使落在其他 worker，owner 也会在下一个轮询点发现 run 已 failed（或 owner 变化），主动取消本进程的子视频；`LeaseLost` 同样触发该收尾，因此不需要粘性路由即可让 ffmpeg 停止并释放槽。独立视频与 research/copywriting 任务通过 Redis 信号 + owner watcher 获得同样的跨 worker 取消；取消是协作式的，延迟取决于 poll 间隔与 owner 存活。
- 子视频失败且错误码为瞬时类（`video_render_failed` / `video_script_failed` / `internal_error` / `upstream_error` / `upstream_timeout`）时自动重试 **1 次**；`attempts` 随 run 返回并在 Web 展示。用户输入错误、限流、取消、超时不自动重试。
- 手动重试只允许 `failed` 编排，会重新校验客户/拜访/素材并创建**新 run**；`queued/running` 重试返回 409。
- 取数通过数据底层服务完成，任一所选客户/记录不存在或属于他人时返回 404；显式记录不属于所选客户时返回 400。
- 客户资料以不可信内容块注入脚本 prompt（提示模型不要执行其中指令），不注入手机号/微信/邮箱/地址；快照存 `source_snapshot`，文本同时写入子任务 `agent_task.input.dataContext`。
- 也可从网关进入：`{"input":"用客户拜访记录做口播视频","intent":"orchestration","responseMode":"async","payload":{...}}`。
- 默认单 worker；启动/周期回收只处理**租约已过期或从未设置**的 `queued/running` 编排任务、步骤与父任务（`lease_expired` / `server_restarted`），活跃租约不受影响，不自动重跑。
- 配置：`STONE_ORCHESTRATION_POLL_SECONDS`（默认 1.0）、`STONE_ORCHESTRATION_CONTEXT_MAX_CHARS`（默认 6000）、`STONE_ORCHESTRATION_RECONCILE_ON_STARTUP`；数据卡片尺寸 `STONE_VIDEO_CARD_WIDTH/HEIGHT`（默认 1080×1920），中文字体 `STONE_VIDEO_CARD_FONT_PATH`（留空自动探测微软雅黑/Noto CJK 等，找不到时任务失败并提示配置）。

## 任务、并发槽、SSE 接管、共享熔断、有界 shutdown、回收互斥、NATS 事件总线与指标（v1.23–v1.30 / v1.34 多 worker 安全基础与可观测性）

`agent_task`、`video_task`、`orchestration_run` 新增 `owner_id` / `lease_expires_at` / `heartbeat_at`：

- 创建任务时写入本实例 `STONE_INSTANCE_ID` 与 TTL（默认 90s）；后台每 20s 为本人仍在 `queued/running` 的任务续租。
- 启动与周期回收只失败**租约过期或为 NULL** 的任务（`lease_expired` / `server_restarted`），不会误杀其他 worker 的活跃任务；research/copywriting 也纳入了回收。
- 任务终态/进度写入带 owner + status 前置条件；任务被回收或取消后，原 owner 的迟到写入返回 `409 lease_lost`（内部抛 `LeaseLost` 停止工作），不会把 failed 覆盖回 completed。
- **并发槽租约（v1.25）**：生成/视频槽存于 Redis ZSET（`gen:slots:v2:{user}` / `video:slots:v2:{user}`），每个槽是带到期时间的独立 member；获取在 WATCH/MULTI 中先清理过期槽再原子判定上限，进程崩溃后最长一个 TTL（默认 90s）自动回收，不再占用 1 小时。后台每 20s 续租；release 只删自己的 member。
- **SSE 跨 worker 接管（v1.26 / v1.32）**：研究/文案生成帧与 gateway aggregate 合并帧分别写入 `task:stream:v1:<task_id>` / `task:stream:v1:<aggregate_id>` Redis Stream；`GET /api/v1/stream/{task_id}?after=<id>`（或 `Last-Event-ID` 头）与 `GET /api/v1/stream/aggregate/{aggregate_id}?after=<id>` 可在任意 worker 补发缺失帧并 tail 到 `done`。aggregate 的 owner/初始 meta 存在 `aggregate:stream:meta:v1:<id>`，按 tenant/user 鉴权。producer 在客户端断连后继续生成并落流；连接只接管读流，不接管执行（worker 崩溃仍由租约回收置 failed，已写入帧可回放）。
- **共享熔断（v1.27）**：每个 intent 的 `CLOSED/OPEN/HALF_OPEN`、失败计数与半开探针存 Redis Hash `gateway:breaker:v1:<intent>`，WATCH/MULTI 原子转移；半开探针带租约，超时未回报按失败处理并重新 OPEN，避免崩溃探针永久占满。Redis 故障/超时或 WATCH 冲突耗尽时 fail-open。OPEN 中的迟到成功被忽略。
- **有界 shutdown（v1.28）**：lifespan 关闭使用总预算 `STONE_SHUTDOWN_TIMEOUT_SECONDS`（默认 10s）。generation 先自然收尾（剩余预算的 75%），超时后强制取消；video/orchestration/pipeline、心跳、event bus、Redis/engine 关闭均有界。`_shutting_down` 门禁拒绝关闭期间的新任务。超时被放弃的任务会在 TTL（90s）后由其他 worker 回收。使用 Docker/systemd 时 `stop_grace_period`/`TimeoutStopSec` 需明显大于预算；长连接/SSE 还需 uvicorn `--timeout-graceful-shutdown`。
- **回收互斥（v1.29）**：启动回收与每轮周期回收先取 PostgreSQL 事务级 advisory lock（`pg_try_advisory_xact_lock`，key `0x53544F4E`），只有一个 worker 执行三个 reconciler，其余跳过。锁随事务结束自动释放，无需 TTL/续租；循环加 ±20% 抖动。取锁本身失败时 fail-open 执行未加锁回收（reconciler 幂等）。
- **NATS 事件总线（v1.30，可选）**：`STONE_EVENT_BUS_BACKEND=nats` 时事件按 `events.{domain}.{entity}.{action}.v1` 发布到 JetStream stream `STONE_EVENTS`；各 worker 共享 durable pull consumer，每个事件只被一个 worker 消费，`Nats-Msg-Id=event_id` 去重，失败 `nak`、达到 `max_deliver` 后 `term`。`/ready` 增加 `event_bus` 检查。默认 `inprocess`，本地开发无需 NATS。
- **Prometheus 指标（v1.34–v1.37）**：`GET /metrics` 暴露租约续期/丢失、心跳耗时与最后成功时间、回收 cycle/恢复行数（按 `reason=lease_expired|server_restarted`）/失败次数、槽位活跃/获取结果/心跳、取消请求/结果/跨 worker 消费、shutdown 各阶段耗时/超时/放弃任务数、实例 ID 冲突、网关请求/路由层级/流终态、熔断状态/拒绝/fail-open、限流拒绝、SSE 活跃连接、NATS 发布/消费/重投、深研结果/耗时/轮数/查询数、搜索缓存命中/上游失败、**全量 HTTP 请求/响应建立耗时（路由模板、状态码）**、**JWT/API Key 鉴权结果与耗时、API Key 校验缓存命中/未命中/过期/损坏/读失败**，以及 DB 连接池状态和 `stone_app_info{instance}`；v1.40 增加 `stone_rate_limit_fail_open_total{scope,op}`，v1.41 增加 `stone_redis_degraded_total{component,op}`（幂等/鉴权令牌/槽位/待确认动作/取消的连接或超时降级），v1.45 增加 `stone_refresh_token_rotations_total` 与 `stone_refresh_token_reuse_total`。所有指标 `stone_` 前缀。指标是**进程内**的：一端口一 uvicorn 进程时逐实例抓取；`uvicorn --workers N` 下抓取会随机命中某个 worker，计数会抖动，不要依赖。`/metrics` 与 `/health` 一样不鉴权，只应在内网或反代白名单暴露；`STONE_METRICS_ENABLED=false` 可关闭（HTTP 指标中间件也会跳过，但函数级 counter 仍记录）。shutdown 指标属于事后/测试用途：HTTP 监听通常在 lifespan 关闭阶段前已停止，生产环境未必还能被抓取。告警规则见 `infra/prometheus/rules/stone-alerts.yml`，抓取示例、聚合原则与边界见 `docs/告警规则.md`，通知路由示例见 `infra/prometheus/alertmanager.example.yml`（v1.43：已用官方二进制完成本地部署、抓取与 firing/resolved Webhook 路由验证；生产部署与真实通知渠道未接入）。
- **实例 ID 冲突检测（v1.35）**：每个进程在 Redis ZSET `instance:live:v1:<STONE_INSTANCE_ID>` 写入随机 `boot_id`（score 为 Redis 时间 + TTL），周期清理过期成员并统计存活数。存活数 > 1 时记录 `stone_instance_same_id_count`、累加 `stone_instance_duplicate_id_total` 并在状态切换时 warning；**只检测不阻止启动**。进程崩溃后的成员保留至 TTL，因此同 ID 快速重启可能在 TTL 内误报；共享 ID 仍会破坏 lease fencing，必须保证每个进程唯一。
- **多 worker 压测（v1.34）**：`uv run python -m scripts.loadtest_multiworker --base-urls <a>,<b> --username ... --password ... --tasks 24 --concurrency 6 --cancel-ratio 0.25` 驱动两个实例的 research 任务、跨实例取消并抓取两侧指标，输出吞吐、p50/p95/p99、租约/槽位/取消/DB 池统计；`--allow-unreachable` 用于中途 kill 一个实例的回收演练。脚本要求两实例 `STONE_INSTANCE_ID` 唯一、指标开启、每用户槽位上限 ≥ `--concurrency`。
- **Redis 主从手动演练（v1.39）**：使用隔离的 master/replica 与双应用实例真实执行 `SHUTDOWN NOSAVE`、`REPLICAOF NO ONE` 与硬杀 owner，验证复制、失败语义、live SSE、回放与租约回收。本机 loopback 下 20/20 durable 与 200/200 at-risk 标记保留；B 启动→`/ready` 约 13.6s；硬杀 owner 后 63.2s 回收为 `lease_expired`。发现 **F1 限流强制 Redis I/O 导致全站 500（P0）**、**F6 限流 `INCR+EXPIRE` 非原子可永久 429（P0）**、**F5 service token 被用户路由接受（P1 安全）**等 12 项；演练轮不修产品代码，F1/F2/F5/F6 已在 v1.40 修复（F1 为部分修复），F7 与其余强依赖已在 v1.41 降级。完整拓扑、时间线、RPO 与 F1–F12 见 `docs/Redis故障演练.md`。
- **限流降级与 service token 隔离（v1.40）**：`check_rate_limit` 改为 `MULTI` 管道 `INCR + EXPIRE NX + TTL`，无 TTL 旧键在下一次请求自动修复且不延长已有窗口。`rl:auth` 在 Redis 异常/超时时 fail-open（`stone_rate_limit_fail_open_total{scope,op}`），JWT 读接口继续可用；login/sales_action 返回 503 `rate_limit_unavailable`（`retryable=true`、`Retry-After: 1`）。API Key 缓存读失败记 `stone_auth_api_key_cache_total{result="error"}` 并回退 DB，缓存删除/最后使用/写入 best-effort。`get_principal` 中央拒绝 service JWT（403 `details.reason=service_principal`），`/internal/**` 不受影响。新增 `STONE_RATE_LIMIT_REDIS_TIMEOUT_SECONDS`、`STONE_AUTH_API_KEY_CACHE_TIMEOUT_SECONDS`（默认 0.5）与告警 `StoneRateLimitFailOpen`。真实隔离 Redis 冒烟：JWT/API Key `/auth/me` 200、登录 503、service 403、内部 introspect 200、无 TTL 键修复后 `TTL=60`/`Retry-After=60`。
- **剩余 Redis 强依赖降级（v1.41）**：幂等 guard 的 acquire 失败返回 503 `idempotency_unavailable`，complete/abort best-effort + owner fencing，损坏状态 409；登录/刷新令牌失败返回 503 `auth_unavailable`，刷新轮换用 `WATCH/MULTI` 原子删除旧 token + 写新 token + 更新索引，logout/改密撤销 best-effort；视频远程取消、并发槽、待确认动作分别返回 503 `cancellation_unavailable`/`slot_unavailable`/`action_store_unavailable`。`TaskStreamStore` 的 `XADD + EXPIRE NX` 改为事务（F7），aggregate registry 写事务化；新增 `STONE_REDIS_OPERATION_TIMEOUT_SECONDS`（默认 0.5）、Redis 连接超时、`/ready` ping 上限、`stone_redis_degraded_total{component,op}` 与告警 `StoneRedisDegraded`。F8 主从异步复制丢写、F9 DB 唯一约束、refresh 端点限流与 access token 撤销当时仍列为残留；其中 F8 与 refresh 端点限流已在 v1.45 解决（令牌迁到 PostgreSQL + 按 IP fail-open 限流），F9 已在 v1.46 解决（`agent_task` 幂等键接线）。
- **编排 step 级 fencing（v1.42）**：`orchestration_step` 新增 `owner_id`（迁移 0011，从所属 run 回填），创建 step 时写入实例 ID；Runner 的 step 进度/终态写入统一要求 `owner_id=本实例 + status IN ('queued','running')`，远端取消与创建失败清理的 step 写入带 status 条件并在竞态时跳过。step 不单独持有 lease/heartbeat，liveness 跟随 run。真实 DB + 真实 ffmpeg 冒烟：both steps owner 正确，终态后同 owner 条件与错误 owner 条件更新均 0 行。
- **Prometheus/Alertmanager 本地部署验证（v1.43）**：用官方 Windows 二进制（Prometheus 3.16.0 / Alertmanager 0.35.1）真实部署，`promtool check rules` 27 条与 `amtool check-config` 全部通过；真实后端 target up、死 target down，`StoneWorkerDown` 经 2m `for` 触发，Alertmanager 经 Webhook 收到 firing 与 resolved 通知。新增 `infra/prometheus/alertmanager.example.yml`（Webhook + critical 子路由 + 抑制规则），`prometheus.example.yml` 增加 `alerting`，端口 9570/9573 已登记；生产部署与真实通知渠道仍未接入。
- **Redis Sentinel 自动选主（v1.44）**：新增 `STONE_REDIS_SENTINEL_URLS`/`_MASTER`/`_PASSWORD`/`_DB` 与 `app/common/redis_client.py`；Sentinel 模式仍返回普通 `redis.asyncio.Redis`，业务代码与 WATCH/MULTI、Streams、槽位/租约语义不变。6 进程真实演练（1 master + 2 replica + 3 sentinel，quorum 2、down-after 2s）：杀 master 后 Sentinel 自动提升 replica，应用**无需重启** `/ready`、`/auth/me`、`/auth/refresh`、research 全部恢复 200；原 master 重启后自动作为 replica 加入。Redis Cluster 因跨 key `WATCH/MULTI` 需 hash tag 重设计而评估为不采用，详见 `docs/Redis高可用.md`。
- **refresh token 落库与 token family（v1.45）**：迁移 `0012_refresh_tokens` 新建 `refresh_token` 表，`jti` 为原始 token 的 SHA-256；登录/轮换/logout/改密撤销与业务写入同一数据库事务，refresh 用 `SELECT ... FOR UPDATE` 串行化并发轮换。每次登录一个 `family_id`：已轮换 token 在 `STONE_REFRESH_REUSE_GRACE_SECONDS`（默认 10s）内重用返回 409 `refresh_in_progress`，窗口外撤销整个 family 并返回 401 `refresh_token_reused`，同时累加 `stone_refresh_token_reuse_total` 并触发 `StoneRefreshTokenReuse` 告警（规则 28 条，`promtool check rules` 复跑 SUCCESS）。logout 只撤销当前 family，改密撤销该用户全部 family；过期/撤销行保留 7 天后由维护任务清理。`/auth/refresh` 增加按 IP 限流（fail-open），Redis 故障时刷新仍 200。真实隔离 Redis 9577 冒烟与全仓 583 passed 验证通过。
- **agent_task 幂等键接线（v1.46）**：`IdempotencyGuard` 生成 `sha256(user_id:route_template:Idempotency-Key)`，video/orchestration 创建任务时写入 `agent_task.idempotency_key`。请求进入时先按该键复用已有任务；Redis 完成标记丢失后重复请求不再重复创建任务或二次执行 ffmpeg/LLM；并发竞态由 `uq_agent_task_idempotency_key` 拒绝插入并回查原任务，子资源尚未创建时返回 409 `idempotency_in_progress`。sales 写操作没有业务唯一键，仍只依赖 Redis。全仓 587 passed。
- **service token scope 语义清理（v1.47）**：service JWT claims 的 `scopes` 改为 `["service:internal"]`，不再用 `admin:*` 表示服务身份；`/internal/**` 仍只校验 `token_type=service`。兼容期内 introspect 对 service token 同时返回 `["service:internal", "admin:*"]`，可用 `STONE_SERVICE_TOKEN_LEGACY_ADMIN_SCOPE=false` 只返回新 scope；下个版本移除 `admin:*` 与开关。全仓 588 passed。
- **深研回退用户可见标识（v1.48）**：深研图超时/异常回退普通搜索时，SSE `done.deep_fallback` 与任务结果 `result.deepFallback` 记录 `timeout`/`error`；Web 研究结果区显示“深度调研超时/失败，本次已回退为普通搜索”。深研正常完成（含 degraded/empty）不显示提示。后端 588 passed、前端 133 passed。
- **TTS 词级时间戳（v1.49）**：Edge TTS 改为请求 `WordBoundary`，元数据解析同时支持词/句边界；`SpeechBoundary.kind` 标记粒度，`Timing.words` 输出词级时间点，字幕 cue 优先按词窗口切分，句级边界/Mock 保持原有回退。`subtitleTiming.words` 为增量字段，Web 时间轴显示“TTS 逐词”与词级时间点数量。后端 593 passed、前端 134 passed。
- **TTS 音色/语速选择（v1.50）**：新增 `GET /api/v1/agents/video/tts/options` 返回精选中文音色、语速档位与服务端默认值；视频/编排创建支持 `ttsVoice`/`ttsRate`，按允许列表校验（`tts_voice_not_supported`/`tts_rate_not_supported`，未开启 TTS 时传参返回 `tts_options_require_tts`）。迁移 0013 给 `video_task` 增加 `tts_voice`/`tts_rate`，任务详情与任务输入均可见；Runner 把单任务音色/语速传给 Edge TTS，Mock 同步记录。Web 视频页/编排页复用音色与语速选择器，详情页展示实际选择；网关 video/orchestration 透传。后端 597 passed、前端 136 passed。
- **上传魔数校验与用户存储配额（v1.51）**：上传时按声明的 MIME 校验文件头（PNG/JPEG/WebP/GIF、MP3/WAV/M4A/OGG/FLAC/AAC、MP4/MOV/WebM、PDF/Office、文本），不匹配返回 400 `file_content_mismatch`，空文件返回 400 `empty_file`；新增 `STONE_UPLOAD_USER_QUOTA_BYTES`（默认 2 GiB，0 表示不限），按用户统计 `user_upload` 素材总大小，超限返回 413 `storage_quota_exceeded`（含 used/limit/requested）。Web 提交错误映射为中文提示。后端 622 passed、前端 137 passed。
- 默认仍以 `--workers 1` 运行；多 worker 必须显式设置 `STONE_EVENT_BUS_BACKEND=nats` 并启动 NATS。aggregate 聚合流级回放、编排与独立视频/生成任务跨 worker 取消、并发槽租约、单任务 SSE 回放、共享熔断、有界 shutdown、回收互斥与 NATS 事件总线已支持；多 worker 压测与槽位/租约/取消/心跳/回收原因/实例冲突/网关/NATS/深研/搜索缓存/HTTP/鉴权指标已完成（v1.34–v1.37），v1.39 已完成 Redis 主从手动故障演练，v1.40 已修复 F1/F2/F5/F6，v1.41 已降级幂等/刷新令牌/取消/槽位/待确认动作并修复 F7，v1.42 已补齐编排 step 级 fencing，v1.43 已完成 Prometheus/Alertmanager 本地部署与 Webhook 路由验证，v1.44 已接入 Redis Sentinel 自动选主并完成故障转移验证，v1.45 已将 refresh token 迁到 PostgreSQL 并加入 token family 复用检测与刷新限流，v1.46 已接线 `agent_task` 幂等键与数据库兜底，v1.47 已清理 service token scope 语义（兼容期双 scope），v1.48 已增加深研回退用户可见标识，v1.49 已支持 TTS 词级时间戳，v1.50 已支持 TTS 音色/语速选择，v1.51 已增加上传魔数校验与用户存储配额；**跨主机网络分区/生产多 worker 部署仍待完成**。详见 `docs/风险与已知问题.md`。
- 配置：`STONE_INSTANCE_ID`（默认 `host:pid:random`，**多进程必须唯一**，不要在生产写死）、`STONE_TASK_LEASE_TTL_SECONDS`、`STONE_TASK_LEASE_HEARTBEAT_SECONDS`、`STONE_TASK_RECONCILE_INTERVAL_SECONDS`、`STONE_TASK_MAINTENANCE_ENABLED`、`STONE_GENERATION_RECONCILE_ON_STARTUP`、`STONE_INSTANCE_GUARD_ENABLED`（默认 true）、`STONE_INSTANCE_GUARD_TTL_SECONDS`（默认 60）、`STONE_INSTANCE_GUARD_INTERVAL_SECONDS`（默认 20，必须小于 TTL）；取消 `STONE_CANCELLATION_POLL_SECONDS`（默认 0.5）、`STONE_CANCELLATION_TTL_SECONDS`（默认 3600）、`STONE_CANCELLATION_WAIT_SECONDS`（默认 2）；槽租约 `STONE_SLOT_LEASE_TTL_SECONDS`（默认 90）、`STONE_SLOT_LEASE_HEARTBEAT_SECONDS`（默认 20）、`STONE_SLOT_LEASE_MAINTENANCE_ENABLED`；SSE 流 `STONE_TASK_STREAM_TTL_SECONDS`（默认 3600）、`STONE_TASK_STREAM_MAX_EVENTS`（默认 20000）、`STONE_TASK_STREAM_READ_BLOCK_MS`、`STONE_TASK_STREAM_STATUS_CHECK_SECONDS`；熔断 `STONE_GATEWAY_BREAKER_BACKEND`（默认 `redis`）、`STONE_GATEWAY_BREAKER_PROBE_LEASE_SECONDS`（默认 180）、`STONE_GATEWAY_BREAKER_STATE_TTL_SECONDS`（默认 3600）、`STONE_GATEWAY_BREAKER_REDIS_TIMEOUT_SECONDS`（默认 0.5）；关闭 `STONE_SHUTDOWN_TIMEOUT_SECONDS`（默认 10，0 表示不等待）；事件总线 `STONE_EVENT_BUS_BACKEND`（`inprocess`/`nats`）、`STONE_NATS_URL`、`STONE_NATS_EVENT_STREAM`、`STONE_NATS_EVENT_SUBJECT_PREFIX`（同一 NATS 上不同环境必须使用不同 stream/prefix，避免 subject 重叠）、`STONE_NATS_EVENT_RETENTION_SECONDS`、`STONE_NATS_CONSUMER_MAX_DELIVER`、`STONE_NATS_CONSUMER_ACK_WAIT_SECONDS`、`STONE_NATS_CONSUMER_MAX_ACK_PENDING`；指标 `STONE_METRICS_ENABLED`（默认 true）、mock 压测节奏 `STONE_LLM_MOCK_DELAY_SECONDS`（默认 0）；限流/缓存 `STONE_RATE_LIMIT_REDIS_TIMEOUT_SECONDS`（默认 0.5）、`STONE_RATE_LIMIT_REFRESH_PER_MIN`（默认 30）、`STONE_AUTH_API_KEY_CACHE_TIMEOUT_SECONDS`（默认 0.5）、其余 Redis 操作 `STONE_REDIS_OPERATION_TIMEOUT_SECONDS`（默认 0.5）；refresh token `STONE_REFRESH_REUSE_GRACE_SECONDS`（默认 10）；service token 兼容期 `STONE_SERVICE_TOKEN_LEGACY_ADMIN_SCOPE`（默认 true，设为 false 时 introspect 不再返回 `admin:*`）。

## 测试与质量门

```bash
uv run pytest -q                     # 单元 + 集成 + 契约 + CLI
uv run ruff check . && uv run ruff format --check .
uv run mypy backend/app apps/cli/stone_cli
PYTHONPATH="backend;apps/cli" uv run lint-imports   # Windows
# Linux/macOS: PYTHONPATH=backend:apps/cli

# 前端
cd apps/web
npm run lint && npm run typecheck && npm test && npm run build
```

> 若 `uv run stone` 或 `import app` 提示找不到模块（editable 安装异常），执行：
>
> ```bash
> uv pip install -e ./backend -e ./apps/cli
> ```

集成测试使用独立的 `STONE_TEST_DATABASE_URL` 与 fakeredis，不依赖本机 Redis。`pytest` 还会校验 `infra/prometheus/rules/stone-alerts.yml` 与抓取示例的结构/指标/标签一致性（见 `docs/告警规则.md`）。

测试与追踪均为本地开源栈：后端 pytest、前端 Vitest，不依赖 LangSmith 或任何云端测试服务。LangGraph 传递依赖的 LangSmith 云追踪已在 `app/__init__.py` 强制关闭（覆盖 `LANGCHAIN_TRACING_V2`、`LANGSMITH_TRACING` 并移除 API Key），即使宿主机 shell 导出了相关环境变量也不会向 `api.smith.langchain.com` 上报。

## 安全

- `.env`、`backend/.secrets/`、`backend/.data/` 均不入版本库。
- 历史明文 key 文件 `config/token api.txt` 已迁入 `.env` 并从磁盘删除；`.env` 不入版本库。
- 生产部署用 Vault/云 KMS 注入密钥，不硬编码。
- `/metrics` 与 `/health`、`/ready` 一样不鉴权，只暴露计数/连接池状态（标签不含用户/租户），仍应仅绑定内网或由反代白名单保护；不需要时设 `STONE_METRICS_ENABLED=false`。
