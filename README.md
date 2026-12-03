# Stone Agent

多系统 Agent 交互系统。当前处于 **M1 + Web UI + pgvector RAG + 全量网关 Pipeline + 视频子 Agent**：M0 后端 + CLI 闭环之上，接入**调研 / 文案 Agent**（SSE 逐 token 流式）、**视频 Agent**（图片 + 可选配音 → 口播脚本 → ffmpeg 异步合成 MP4）、OpenCode Go、SearXNG 适配与 **pgvector 统一检索/历史 RAG**；Web UI 已覆盖**全局 Agent、销售 Agent、调研 Agent、文案 Agent、视频**，以及账号 / API Key 管理。网关规则未命中支持 **LLM 兜底**，并提供统一入口 `POST /api/v1/gateway/dispatch`（单意图、sync/stream/async 三模式、按 intent 熔断与审计）；内部**关键词/向量/混合检索**、任务**状态 SSE**、Cookie 端点 **Origin 校验**与**日志脱敏**均已落地。多子流聚合、LangChain Tool/搜索缓存、NATS/LangGraph 在后续阶段。

设计与契约：`docs/多系统Agent交互系统-架构与详细设计.md`（v1.8）。

## 目录

```
backend/          FastAPI 后端（app/、migrations/、scripts/、tests/）
apps/cli/         Typer CLI（stone）
apps/web/         Next.js Web UI（全局 / 销售 / 调研 / 文案 / 视频）
config/           网关规则等非敏感配置
infra/            docker-compose 与本地回退说明
docs/             设计文档
spike/            早期技术验证脚本
```

## 环境要求

- Python 3.12（`uv` 管理，`uv sync` 会自动准备）
- PostgreSQL 16+（本机 18 亦可）
- Redis 7+（登录/刷新令牌/限流/生成并发使用；仅跑测试时可用 fakeredis 替代）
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

# 5. 启动（单 worker：进程内事件总线；端口约定见 docs/端口分配.md）
cd backend && uv run uvicorn app.main:app --port 9560 --workers 1
```

> 没有 Redis 且无管理员权限时，可用开发用的 fakeredis TCP 服务（**不要用于生产**）：
>
> ```bash
> cd backend && uv run python -m scripts.run_fake_redis --port 6379
> ```

健康检查：

```bash
curl -s http://127.0.0.1:9560/health
curl -s http://127.0.0.1:9560/ready   # db/redis/storage
```

## Docker Compose（MinIO + SearXNG）

PostgreSQL 使用本机 **5432**、Redis 使用本机 **6379**，不放进 compose。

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

已覆盖全局 Agent、销售 Agent、调研 Agent、文案 Agent、视频。调研/文案支持 SSE 逐字流式生成、模型选择、搜索降级提示、历史与详情；停止接收后后台继续生成并可轮询出结果。视频页支持多图 + 可选配音上传、异步渲染进度、脚本展示与成片播放/下载（成片经带 Bearer 的 Blob URL 播放）。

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
{"query":"AI Agent 趋势","entities":["research_report","copywriting"],"topK":3,"mode":"hybrid"}
# -> {results:[{entityType,entityId,title,snippet,url,score,source}], degraded:false}
```

调研/文案生成会自动检索同用户的历史内容，注入 prompt，并在结果的 citations/sources 中以 `source:"history"` + 相对 URL 返回；Web 详情页显示“历史参考”卡片。

## M1 生成接口（SSE）

```bash
curl -N -X POST http://127.0.0.1:9560/api/v1/agents/research \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"topic":"2026 年 AI Agent 行业趋势","model":"llm/deepseek-v4-pro"}'
# 预期：event: meta -> event: token ... -> event: done {result_id}

curl -s http://127.0.0.1:9560/api/v1/agents/research -H "Authorization: Bearer $TOKEN"
curl -s http://127.0.0.1:9560/api/v1/tasks/<task_id> -H "Authorization: Bearer $TOKEN"
```

- **没有 LLM key** 时可用 `STONE_LLM_PROVIDER=mock` 验证完整链路。
- `STONE_LLM_DEFAULT_MODEL` 可写别名（`llm/deepseek-v4-pro`）或真实模型名（`deepseek-v4-pro`），两种都支持。
- **没有 SearXNG** 时保持 `STONE_SEARCH_PROVIDER=searxng` 会自动降级；也可显式设为 `none`（`mock` 仅测试），降级状态在 `done.search_degraded` 标注。
- `purpose` 最长 64 字符（与数据库一致）。
- 每用户并发生成上限默认 2，超出返回 429。

## 网关 Pipeline（统一分发）

```bash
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
```

- `research` / `copywriting`：`stream`（默认）或 `async`；`query` / `sales` / `general`：仅 `sync`；`video`：仅 `async`（`auto`/`async` 都返回 202，`sync`/`stream` 返回 400）。
- `sales` 返回 `needs_structured_request` 与结构化端点链接，不基于自然语言直接写入。
- 每个 intent 独立内存熔断器，只统计上游错误；OPEN 时 503 + `Retry-After`。每次分发写 `audit_log gateway.dispatch`。
- 配置：`STONE_GATEWAY_BREAKER_ENABLED/FAILURE_THRESHOLD/COOLDOWN_SECONDS/HALF_OPEN_PROBES`。

## 视频子 Agent（异步 ffmpeg）

图片（1–10 张，PNG/JPEG/WebP，单张 ≤20MB）+ 可选配音（MP3/WAV/M4A/OGG/FLAC/AAC，≤100MB）→ LLM 口播脚本（仅展示，不做 TTS）→ ffmpeg 合成 H.264 + AAC MP4。分辨率/方向跟随首图（长边上限 1920），其余图片等比缩放 + 黑边填充；有音频时时长跟随音频，无音频时每图 3 秒并混入静音 AAC；不烧字幕。

```bash
# 1. 上传素材（返回 material id；需 video:rw）
curl -s -X POST http://127.0.0.1:9560/api/v1/files \
  -H "Authorization: Bearer $TOKEN" -F "file=@first.png;type=image/png"

# 2. 创建任务（202）
curl -s -X POST http://127.0.0.1:9560/api/v1/agents/video/jobs \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"brief":"用图片做一段口播","imageMaterialIds":["<id1>","<id2>"],"audioMaterialId":"<audio-id>"}'
# -> {jobId, taskId, status:"queued", statusUrl, streamUrl, jobUrl}

# 3. 轮询详情 / 任务状态（也可走 /api/v1/stream/{taskId} 的 progress 帧）
curl -s http://127.0.0.1:9560/api/v1/agents/video/jobs/<jobId> -H "Authorization: Bearer $TOKEN"

# 4. 下载成片（detail 的 downloadUrl）
curl -s -o out.mp4 http://127.0.0.1:9560/api/v1/files/<outputMaterialId> -H "Authorization: Bearer $TOKEN"
```

- 也可从统一网关进入：`POST /api/v1/gateway/dispatch`，body `{"input":"...","intent":"video","responseMode":"async","payload":{"imageMaterialIds":[...],"audioMaterialId":"..."}}`。
- 单用户同时 1 个视频任务（超出 429）；未安装 ffmpeg 时提交返回 503 `video_renderer_unavailable`。
- 单 worker 部署；服务启动时把遗留 `queued/running` 视频任务置为 failed（`server_restarted`），不自动重跑。
- 配置见 `.env.example` 的 `STONE_VIDEO_*` / `STONE_FFMPEG_PATH`；上传上限按类型由 `STONE_UPLOAD_MAX_BYTES_IMAGE/AUDIO/VIDEO` 控制。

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

集成测试使用独立的 `STONE_TEST_DATABASE_URL` 与 fakeredis，不依赖本机 Redis。

## 安全

- `.env`、`backend/.secrets/`、`backend/.data/` 均不入版本库。
- 历史明文 key 文件 `config/token api.txt` 已迁入 `.env` 并从磁盘删除；`.env` 不入版本库。
- 生产部署用 Vault/云 KMS 注入密钥，不硬编码。
