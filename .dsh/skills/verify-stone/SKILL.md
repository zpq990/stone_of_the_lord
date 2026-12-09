---
name: verify-stone
description: Stone Agent（多系统 Agent 交互系统）的提交前验证清单。启动 SSE/Web 服务检查健康检查与逐 token 流式输出，启动并调用 CLI 脚本检查 SSE 客户端与 API Key 生命周期（生成/过期/作废/重生成），每一步对照「预期结果」，全部通过才允许提交。修改代码后、git commit 之前，或用户说「验证一下 / 提交前检查 / 跑一遍 verify / 回归一下」时使用。
---

# verify-stone：Stone Agent 提交前验证清单

> 目标：每次改完代码、提交之前，按本文档从「服务端/Web」到「CLI 客户端」逐项验证。每一步都必须看到对应的「预期结果」；任何一步对不上，先定位修复、重跑通过，再提交，**不要带病提交**。

## 0. 当前项目状态（动手前先读）

项目当前处于 **M1 + Web UI + 视频子 Agent（可选字幕烧录 + TTS 自动配音（音色/语速可选） + 字幕词级时间戳 + AI 分镜 + 素材语义挑选 + Pillow 生成式数据卡片）+ 数据 → 视频编排 + 取消/重试 + 编排检索 + 素材库复用（普通视频页/编排页）+ 上传魔数校验/用户存储配额 + NL 销售执行 + 多子流聚合/自动多意图建议/aggregate 输入拆分 + 搜索 Tool（按用户 Redis 缓存）+ 任务所有权与租约（多 worker 安全基础）+ 编排与独立视频/生成任务跨 worker 取消 + Redis 并发槽租约 + SSE 跨 worker token 回放 + Redis 共享熔断 + 有界 shutdown + 周期回收 advisory lock 互斥 + NATS JetStream 事件总线（可选后端）+ research 深度调研图（LangGraph）+ Prometheus 指标与多 worker 压测脚本 + Redis 主从手动演练 + 限流/API Key/幂等/刷新令牌/取消/槽位/待确认动作的 Redis 降级 + 编排 step 级 fencing 已实现**：

- 已定稿：`docs/多系统Agent交互系统-架构与详细设计.md`（v1.51）；风险与已知问题见 `docs/风险与已知问题.md`；Redis 高可用见 `docs/Redis高可用.md`。
- 已实现：`backend/`（FastAPI）、`apps/cli/`（Typer）、调研/文案 SSE、OpenCode Go、模型注册表、SearXNG 适配与 compose 配置、`apps/web/`（全局 / 销售 / 调研 / 文案 / 视频 / 客户数据生成 / 账号/API Key）、网关 LLM 兜底、内部检索、任务状态 SSE、Origin 校验与日志脱敏、pgvector 统一检索与历史 RAG、**全量网关 Pipeline**、**视频子 Agent（字幕/TTS/词级时间戳/音色与语速/AI 分镜/素材语义挑选）**、**数据 → 视频跨 Agent 编排**、**编排取消/失败重试/自动重试一次**、**编排任务纳入统一检索与 query 引用**、**素材库列表与普通视频页/编排页复用**、**NL→销售执行（plan/confirm/cancel + 全局页闭环）**、**多子流聚合与多意图建议**、**Pillow 生成式数据卡片（编排 imageSource=generate）**、**任务 owner/lease/heartbeat 与终态 fencing**、**编排跨 worker 取消**、**独立视频/生成任务跨 worker 取消（Redis 信号 + owner watcher + 取消端点）**、**Redis 并发槽租约（ZSET + 心跳，崩溃自动回收）**、**SSE 生成帧 Redis Stream 落流与按游标跨 worker 回放（Web 自动续传）**、**Redis 共享熔断（per-intent Hash + 探针租约）**、**有界 shutdown（总预算 + 强制取消）**、**周期回收 PostgreSQL advisory lock 互斥**、**NATS JetStream 事件总线（可选，多 worker 共享 durable consumer）**、**research 深度调研图（LangGraph 规划/并行搜索/反思，复用任务与 SSE）**、**编排 step 级 fencing（owner_id + status 条件，v1.42）**、**Prometheus/Alertmanager 本地部署与 Webhook 路由验证（v1.43）**、**Redis Sentinel 自动选主与故障转移验证（v1.44）**、**refresh token 落库 + token family 复用检测 + 刷新限流（v1.45）**、**agent_task 幂等键接线与数据库兜底（v1.46）**、**service token scope 语义清理（v1.47，兼容期双 scope）**、**深研回退用户可见标识（v1.48）**、**TTS 词级时间戳（v1.49，Edge WordBoundary + 词级 cue 对齐）**、**TTS 音色/语速选择（v1.50，选项接口 + 单任务覆盖）**、**上传魔数校验与用户存储配额（v1.51，默认 2 GiB）**。
- **尚未实现**：跨 Agent LangGraph 编排/checkpoint、执行级恢复、Redis Cluster/生产 Sentinel 拓扑与网络分区、access token 撤销、sales 写操作的数据库级幂等；外挂字幕、配音素材入库/音色试听与克隆、每用户 LLM 成本配额。

因此验证分三档：

| 档位 | 内容 | 状态 |
|---|---|---|
| 第 1 部分 | `spike/` 早期脚本（SSE / API Key 生命周期） | 可选回归 |
| 第 2 部分 | **M0 + M1 后端 + CLI 验证清单** | ✅ 每次改后端/CLI 后必跑 |
| 第 3 部分 | **Web UI（Next.js）验证清单** | ✅ 每次改前端后必跑 |

## 前置准备

- Python：项目 venv 在 `spike/.venv/Scripts/python.exe`（3.12）；系统另有 `python`（3.11）/ `py`（3.14）可用。
- 纯标准库脚本（`01b`、`01_sse_client`、`02`）**零依赖**，任意 Python 都能跑。
- FastAPI 脚本（`01_sse_streaming.py`）需要 `fastapi` + `uvicorn`，**当前 venv 未安装**；要用它先 `pip install fastapi uvicorn`，否则直接用零依赖的标准库版即可。

---

## 1. 当前可运行验证（Spike 阶段）

### 1.1 Web 服务：SSE 流式（对应设计 §5.6 / §5.7）

当前「Web 服务」就是 SSE 流式服务，验证点：**text/event-stream + data 帧 + 逐帧 flush，实现「边生成边推 token」**。

**启动（纯标准库版，零依赖，推荐）：**

```powershell
& "spike\.venv\Scripts\python.exe" "spike\01b_sse_stdlib.py"
```

预期：控制台打印 `SSE server on http://127.0.0.1:8470`，进程保持前台运行、不退出（就是监听状态）。

**启动（FastAPI 版，需先装依赖）：**

```powershell
& "spike\.venv\Scripts\python.exe" -m pip install fastapi uvicorn
# 在 spike 目录下启动
& "spike\.venv\Scripts\python.exe" -m uvicorn 01_sse_streaming:app --port 8470
```

**浏览器 / HTTP 检查点：**

| 步骤 | 操作 | 预期结果 | 适用版本 |
|---|---|---|---|
| 1 | 浏览器打开 `http://127.0.0.1:8470/health` | 页面显示 `{"ok":true}` | 仅 FastAPI 版 |
| 2 | 浏览器打开 `http://127.0.0.1:8470/docs` | 显示 Swagger 文档页，可见 `POST /agents/research`、`GET /health` | 仅 FastAPI 版 |

> 纯标准库版（`01b`）只实现了 `POST /agents/research`，没有 GET 端点，浏览器直接打开首页看不到内容属正常；它的核心验证走下面 1.2 的 CLI 客户端。

### 1.2 CLI：SSE 客户端（`spike/01_sse_client.py`）

**启动/调用（先保持 1.1 的服务器运行，另开一个终端）：**

```powershell
& "spike\.venv\Scripts\python.exe" "spike\01_sse_client.py"
```

**预期结果（逐行对照）：**

```text
status=200 content-type=text/event-stream
[  0.05s] 首token 调研
[  0.20s] 后续     报告
[  0.35s] 后续     ：
[  0.50s] 后续     结论
[  0.65s] 后续     是
[  0.80s] 后续     A
[  0.95s] 后续     方案
[  1.10s] 后续     更
[  1.25s] 后续     优
[  1.40s] 后续     。
[  1.55s] 后续     [DONE]
[  1.55s] 流结束
```

**检查点：**

- 首行 `status=200` 且 `content-type=text/event-stream`（服务端确实以 SSE 响应）。
- 首 token 延迟约 0.05s，之后每个 token 间隔约 0.15s（证明「边生成边推」，非一次性返回）。
- 结尾出现 `[DONE]` 帧，随后客户端打印 `流结束`。

### 1.3 CLI：API Key 生命周期（`spike/02_apikey_lifecycle.py`）

**启动/调用：**

```powershell
& "spike\.venv\Scripts\python.exe" "spike\02_apikey_lifecycle.py"
```

**预期结果（逐段对照）：**

```text
=== 生成 ===
明文(仅返回一次)  : sk-...                      # 完整 key 只在这里出现一次
key_prefix(可展示) : sk-XXXXXXXX                 # sk- + 前 8 位
key_hash(落库)     : ce1b80caa0d67d55...         # 落库只存 SHA-256 哈希
expires_at         : 2026-12-07T12:00:00+00:00  # 创建时间 + 7 天

=== 校验场景 ===
[有效期内 + scope 匹配] ok=True reason=ok
[scope 不足(video:rw)] ok=False reason=insufficient_scope
[第 7 天整(到期边界)] ok=False reason=api_key_expired
[7 天 + 1 秒(过期)] ok=False reason=api_key_expired
[作废后]             ok=False reason=revoked
[重生成后] 旧 key 有效=False, 新 key 有效=True(ok)
```

**检查点（对应设计 §4.3 / §4.5）：**

- 完整 key 只在生成时出现一次；落库只有哈希与 prefix。
- 过期边界：第 7 天整即判过期（`api_key_expired`）。
- 作废后立即失效（`revoked`）。
- 重生成后旧 key 失效、新 key 生效。

> 注：脚本内部 `now` 写死为 `2026-11-30T12:00:00Z`，所以 `expires_at` 恒为 `2026-12-07T12:00:00+00:00`，属预期，不是 bug。

### 1.4 不可运行的参考项（跳过，不阻塞提交）

- `spike/03_langgraph_stream.py`：需要 LangGraph + LiteLLM 端点 + LLM key，本环境无 key，无法运行，仅作参考。
- `spike/04_pgvector_search.sql`：需要 PostgreSQL 16 + pgvector，无库则跳过。

---

## 2. M0 后端 + CLI 验证清单（每次改代码后必跑）

### 2.1 前置准备

- `.env` 使用独立的 `stone_agent_dev` / `stone_agent_test`，**不要复用本机已有的 `stone` 库**。
- PostgreSQL 运行；Redis 运行（开发登录/限流需要，仅跑测试时可用 fakeredis）。
- 无 MinIO 时设置 `STONE_STORAGE_BACKEND=local`。

```bash
cd backend
uv run alembic upgrade head          # 预期：Running upgrade -> ...，无报错
uv run python -m scripts.gen_jwt_keys
uv run python -m scripts.seed_admin --username admin
uv run alembic check                 # 预期：No new upgrade operations detected
```

启动（默认单 worker，进程内事件总线；多 worker 需 NATS，见 2.33）：

```bash
cd backend && uv run uvicorn app.main:app --port 9560 --workers 1
```

### 2.2 健康检查

| 步骤 | 操作 | 预期 |
|---|---|---|
| 1 | `GET /health` | `200 {"status":"ok","version":"0.1.0"}` |
| 2 | `GET /ready` | `200 {"status":"ok","checks":{"db":true,"redis":true,"storage":true,"event_bus":true}}` |
| 3 | `GET /metrics` | `200 text/plain`，含 `stone_app_info`、`stone_db_pool_connections`、槽位/租约/回收/取消/心跳/实例 guard/网关/NATS/深研/搜索指标；`STONE_METRICS_ENABLED=false` 时 404 |
| 4 | 未知路径 | `404 {"code":"not_found","trace_id":"..."}`，响应头有 `X-Trace-Id` |

### 2.3 认证链路

```bash
# 登录：预期 200；body 含 accessToken；Set-Cookie stone_refresh（HttpOnly; SameSite=strict）
curl -s -i -X POST http://127.0.0.1:9560/api/v1/auth/login \
  -H 'Content-Type: application/json' \
  -d '{"username":"admin","password":"<你的密码>"}'

# 当前用户：预期 username=admin，scopes 含 account:rw
curl -s http://127.0.0.1:9560/api/v1/auth/me -H "Authorization: Bearer $TOKEN"

# 创建 API Key：预期 201；plaintext 仅此一次返回；keyPrefix 为 sk- + 8 位
curl -s -X POST http://127.0.0.1:9560/api/v1/apikeys \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"name":"cli"}'
```

### 2.4 CLI：配置与销售全流程

```bash
uv run stone config set-url http://127.0.0.1:9560
uv run stone auth set-key --key sk-...
uv run stone auth status                 # 预期：username / role / scopes

uv run stone sales cards create --name 张三 --company 某公司 --tags vip
uv run stone sales cards list            # 预期：1 条
uv run stone sales cards get <id>
uv run stone sales cards update <id> --version 1 --phone 13800000000
# 预期：version 变为 2；再次用 version=1 更新 -> 409 version_conflict

uv run stone sales visits create --customer-id <id> --planned-at 2026-12-05T10:00:00Z
uv run stone sales visits list --customer-id <id>     # 预期：status=planned
uv run stone sales records create --customer-id <id> --content "沟通顺利"
uv run stone sales records list --customer-id <id>
```

### 2.5 M1：调研 / 文案（SSE）

前置：无真实 LLM key 时设置 `STONE_LLM_PROVIDER=mock`；SearXNG 未启动时保持 `STONE_SEARCH_PROVIDER=searxng` 会自动降级（也可显式设为 `none`，测试用 `mock`）。

真实 OpenCode 冒烟（会消耗少量额度，可选但建议在发版前跑一次）：

```bash
uv run stone research create "用一句话说明 2026 年 AI Agent 行业趋势" --no-search
# 预期：流式输出 Markdown，末尾 resultId=... taskId=... searchDegraded=True
```

> SearXNG 真实搜索需要先 `docker compose -f infra/docker-compose.yml up -d searxng`，自检 `curl -s "http://127.0.0.1:9563/search?q=test&format=json"`；无 Docker 环境时跳过，但必须在结果中注明。

```bash
# 模型白名单（需登录）
curl -s http://127.0.0.1:9560/api/v1/models -H "Authorization: Bearer $TOKEN"

# 调研 SSE：预期 meta -> token... -> done {result_id, search_degraded}
curl -N -X POST http://127.0.0.1:9560/api/v1/agents/research \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"topic":"2026 年 AI Agent 行业趋势","model":"llm/deepseek-v4-pro"}'

# 结果落库（done 前已 commit）与历史
curl -s http://127.0.0.1:9560/api/v1/agents/research/<result_id> -H "Authorization: Bearer $TOKEN"
curl -s http://127.0.0.1:9560/api/v1/agents/research -H "Authorization: Bearer $TOKEN"
curl -s http://127.0.0.1:9560/api/v1/tasks/<task_id> -H "Authorization: Bearer $TOKEN"

# CLI
uv run stone models list
uv run stone research create "2026 年 AI Agent 行业趋势"
uv run stone research list
uv run stone research get <result_id>
uv run stone copywriting create "朋友圈新品推广" --style 轻松 --audience 老客户
uv run stone copywriting list
```

检查点：

| 场景 | 预期 |
|---|---|
| 未知 `model` | `400 validation_error`（流开始前） |
| LLM 无 key / LiteLLM 不可用 | `503 service_unavailable`（流开始前） |
| LLM 中途失败 | `event: error` + `agent_task.status=failed`，不落正式结果 |
| 第 3 个并发生成 | `429 rate_limited` + `Retry-After` |
| 客户端断连 | 后台继续生成并落库，历史可查 |
| SearXNG 未启动（`provider=searxng`） | `done.searchDegraded=true`，生成继续 |
| 用户 B 读用户 A 的报告/文案 | `404 not_found` |

### 2.6 隔离、幂等与错误

| 场景 | 预期 |
|---|---|
| 用户 B 读取用户 A 的名片/文件 | `404 not_found`（不泄露存在性） |
| 同一 `Idempotency-Key` 重复 POST 建名片 | 两次相同 201 body，数据库只有 1 条 |
| 错误密码登录 | `401 invalid_credentials` |
| 已作废 API Key | `401 api_key_revoked` |
| 过期 API Key | `401 api_key_expired` |
| 认证接口超 60 次/分钟 | `429` + `Retry-After` |
| 普通用户创建带 `account:rw` 的 API Key | `403 insufficient_scope` |

### 2.7 质量门（全部通过才允许提交）

```bash
uv run pytest -q
uv run ruff check .
uv run ruff format --check .
uv run mypy backend/app apps/cli/stone_cli
PYTHONPATH="backend;apps/cli" uv run lint-imports     # Linux/macOS 用冒号
cd backend && uv run alembic check
cd backend && uv run python -m scripts.export_openapi && git diff --exit-code backend/contracts/openapi.json

# 前端（改了 apps/web 或后端契约时）
cd apps/web && npm run lint && npm run typecheck && npm test && npm run build
cd apps/web && npm run gen:api && git diff --exit-code lib/api/types.ts
```

### 2.8 失败处理

任一步不符：先定位修复、重跑通过；**不带病提交**。

### 2.9 M1 增量项（网关/检索/任务流/安全）

```bash
# 网关：规则命中
curl -s -X POST http://127.0.0.1:9560/api/v1/gateway/route \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"input":"明天去拜访客户"}'
# 预期：intent=sales, layer=rule

# 网关：未命中。LLM 可用时 layer=llm；无 key/超时/非法 JSON 时 fallback
curl -s -X POST http://127.0.0.1:9560/api/v1/gateway/route \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"input":"帮我看看这个行业的最新趋势"}'

# 内部关键词检索（service token + 用户上下文）
cd backend && TOKEN=$(uv run python -m scripts.issue_service_token --service-id verify)
curl -s -X POST http://127.0.0.1:9560/internal/data/customer_card/search \
  -H "Authorization: Bearer $TOKEN" -H "X-User-Id: $USER_ID" -H "X-Tenant-Id: $TENANT_ID" \
  -H 'Content-Type: application/json' -d '{"query":"张三"}'
# 预期：{items,nextCursor,hasMore}；无 searchable 的实体（agent_task）返回 400

# 任务状态流（用一次生成返回的 taskId）
curl -N http://127.0.0.1:9560/api/v1/stream/$TASK_ID \
  -H "Authorization: Bearer $TOKEN"
# 预期：event: meta -> status/ping -> event: done（或 event: error）

# Origin 校验
curl -s -o /dev/null -w '%{http_code}\n' -X POST http://127.0.0.1:9560/api/v1/auth/refresh \
  -H 'Origin: http://evil.example'
# 预期：403；body.code=invalid_origin。无 Origin 的 CLI 请求正常。
```

- 日志脱敏单测：`uv run pytest backend/tests/unit/test_logging_redaction.py -q`。
- 网关 LLM 兜底可在 `.env` 设置 `STONE_GATEWAY_LLM_FALLBACK_ENABLED=false` 关闭后回归。

### 2.10 pgvector 统一检索与历史 RAG

```bash
# 扩展/表/索引（dev/test 库都要先迁移）
cd backend && uv run alembic upgrade head
psql ... -c "SELECT extversion FROM pg_extension WHERE extname='vector';"
psql ... -c "\d embedding_doc"     # 预期：embedding vector(512) + HNSW 索引

# 真实 fastembed（首次下载模型；可选 HF_ENDPOINT 镜像）
STONE_EMBEDDING_PROVIDER=fastembed uv run python -m scripts.reindex_embeddings

# 测试环境用 hash provider，避免下载
STONE_EMBEDDING_PROVIDER=hash uv run pytest -q
```

- 统一检索（service token + 用户上下文）：

```bash
curl -s -X POST http://127.0.0.1:9560/internal/retrieval/search \
  -H "Authorization: Bearer $SERVICE_TOKEN" \
  -H "X-User-Id: $USER_ID" -H "X-Tenant-Id: $TENANT_ID" \
  -H 'Content-Type: application/json' \
  -d '{"query":"AI Agent 趋势","topK":3,"mode":"hybrid"}'
# 预期：{results:[...], degraded:false}；结果按 score 排序；
# 另一用户上下文查不到；provider=none 时 degraded=true 且走 keyword
```

- 编排检索（v1.11）：
  1. 创建一条编排任务（可等 completed），等待事件索引或执行 `reindex_embeddings --user <user>`。
  2. 用 service token + 该用户上下文检索客户名/拜访关键词：
     `{"query":"<客户名>","entities":["orchestration_run"],"mode":"keyword"}`
     预期命中，`url=/video/runs/<runId>`、摘要“N 位客户 · M 条拜访记录”。
  3. 另一用户上下文检索为空。
  4. 网关 `intent=query`（同用户）：具备 `sales:rw + video:rw` 时 `references` 含 `entity:"orchestration_run"`；仅 `sales:rw` 的 Key 不返回。

- RAG 人工链路：
  1. 生成报告 A（如“AI Agent 行业趋势”），等待索引（几秒或 `reindex`）。
  2. 生成相关报告 C（如“AI Agent 趋势”）。
  3. 打开 C 详情：应出现“历史参考”卡片，含 A 的站内链接与“历史”Badge；
     `sources`/`citations` 中应有 `source:"history"`、`url=/research/{A}`。
  4. `done` 的 `retrieval_degraded` 只在历史检索失败时为 true；`search_degraded` 仍只表示联网搜索。
  5. 前端点击历史链接应站内跳到 A，不应新标签外链。

### 2.11 网关 Pipeline（统一分发）

```bash
# 生成：默认 stream
curl -N -X POST http://127.0.0.1:9560/api/v1/gateway/dispatch \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"input":"帮我调研 2026 AI Agent 趋势"}'
# 预期：200 text/event-stream；meta -> token... -> done；resultId 可查

# 生成：async
curl -s -X POST http://127.0.0.1:9560/api/v1/gateway/dispatch \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"input":"帮我调研 2026 AI Agent 趋势","intent":"research","responseMode":"async"}'
# 预期：202 {taskId,status:"running",statusUrl:"/api/v1/tasks/<id>",streamUrl:"/api/v1/stream/<id>",layer:"explicit"}
curl -s http://127.0.0.1:9560/api/v1/tasks/$TASK_ID -H "Authorization: Bearer $TOKEN"
# 预期：轮询至 status=completed，result.resultId 可查

# 查询（先创建一张名片，如“张三”）
curl -s -X POST http://127.0.0.1:9560/api/v1/gateway/dispatch \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"input":"张三","intent":"query"}'
# 预期：{agent:"data",result:{cards:[...],references:[...],degraded:false}}

# 销售 / 通用 / 视频
curl -s -X POST ... -d '{"input":"帮我安排拜访客户","intent":"sales"}'
# 预期：status=needs_structured_request，links.{cards,visits,records}.path 指向 /api/v1/agents/sales/*
curl -s -X POST ... -d '{"input":"你好","intent":"general"}'
# 预期：status=unrouted
# 视频：需先传图片拿到 $IMG_ID（见 2.12）；auto/async 都返回 202
curl -s -X POST ... -d '{"input":"用图片做一段口播","intent":"video","payload":{"imageMaterialIds":["'$IMG_ID'"]}}'
# 预期：202 {taskId,jobId,status:"queued",statusUrl,streamUrl,jobUrl,intent:"video",layer:"explicit",agent:"video",mode:"async"}
curl -s -X POST ... -d '{"input":"剪个视频","intent":"video","responseMode":"sync"}'
# 预期：400，code=mode_not_supported（allowed:["async"]）

# 不兼容模式 / scope / 认证
curl -s -X POST ... -d '{"input":"调研一下","intent":"research","responseMode":"sync"}'
# 预期：400 validation_error
# 仅含 sales:rw 的 API Key 调 research -> 403 insufficient_scope
# 无凭证 -> 401
```

- 审计落库：`SELECT action, meta FROM audit_log WHERE action='gateway.dispatch' ORDER BY created_at DESC LIMIT 3;`，meta 含 intent/layer/mode/agent/status，不含输入原文。
- 熔断单测：`uv run pytest backend/tests/unit/test_gateway_breaker.py backend/tests/unit/test_redis_breaker.py backend/tests/integration/test_gateway_shared_breaker.py backend/tests/integration/test_gateway_dispatch.py -q`；Redis 共享状态与探针租约见 2.30。
- 真实 HTTP 冒烟失败时，按「三轮熔断」停止盲试，报告现象、已试方法与日志。

### 2.12 视频子 Agent（异步 ffmpeg）

> 前置：本机 `ffmpeg` / `ffprobe`（4.4+）可用，或设置 `STONE_FFMPEG_PATH` / `STONE_FFPROBE_PATH`；`STONE_VIDEO_RENDERER=ffmpeg`。CI / 无 ffmpeg 环境改用 `tests/integration/test_video_jobs.py` 的 FakeVideoRenderer，并跳过本节真实渲染断言。

```bash
# 0. 生成素材（首图 1280x720、次图 720x1280、10s AAC 配音）
ffmpeg -v error -y -f lavfi -i color=c=red:s=1280x720:d=1 -frames:v 1 first.png
ffmpeg -v error -y -f lavfi -i color=c=blue:s=720x1280:d=1 -frames:v 1 second.png
ffmpeg -v error -y -f lavfi -i sine=frequency=440:duration=10 -c:a aac voice.m4a

# 1. 上传（需 video:rw；audio >1MB 仍应成功，验证分块流式上传）
curl -s -X POST http://127.0.0.1:9560/api/v1/files -H "Authorization: Bearer $TOKEN" \
  -F "file=@first.png;type=image/png"     # 201 {id,type:"image",...}
curl -s -X POST ... -F "file=@second.png;type=image/png"
curl -s -X POST ... -F "file=@voice.m4a;type=audio/mp4"   # type:"audio"

# 2. 创建任务（202），轮询到 completed
curl -s -X POST http://127.0.0.1:9560/api/v1/agents/video/jobs \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"brief":"用图片做一段口播","imageMaterialIds":["'$IMG1'","'$IMG2'"],"audioMaterialId":"'$AUDIO'"}'
# 预期：202 {jobId,taskId,status:"queued",statusUrl,streamUrl,jobUrl}
curl -s http://127.0.0.1:9560/api/v1/agents/video/jobs/$JOB_ID -H "Authorization: Bearer $TOKEN"
# 预期：status queued → running → completed；progress 0→100；script 非空；outputMaterialId/downloadUrl 非空
curl -s http://127.0.0.1:9560/api/v1/tasks/$TASK_ID -H "Authorization: Bearer $TOKEN"
# 预期：status=completed，result.progress=100，result.resultId=jobId

# 3. 下载 + ffprobe 断言
curl -s -o out.mp4 http://127.0.0.1:9560/api/v1/files/$OUTPUT_MATERIAL_ID -H "Authorization: Bearer $TOKEN"
ffprobe -v error -show_entries stream=codec_name,codec_type,width,height:format=duration -of json out.mp4
# 预期：h264 1280x720（跟随首图方向）、aac、duration≈10s、无 subtitle 流

# 4. 无音频：每图 3 秒 + 静音 AAC
curl -s -X POST ... -d '{"brief":"静音","imageMaterialIds":["'$IMG1'"]}'
# 预期：completed；下载后 duration≈3s，仍含 aac 音轨（anullsrc）

# 5. 错误路径
# 11 张图 / 不存在的素材 / 他人素材 -> 400 或 404（不泄露他人数据）
# 同一用户并发第二个任务 -> 429 rate_limited
# 停掉 ffmpeg 可执行文件后创建任务 -> 503 video_renderer_unavailable
# 仅含 sales:rw 的 Key -> 403 insufficient_scope；无凭证 -> 401
```

- 服务重启后遗留 `queued/running` 任务应变为 `failed`，`error` 含 `server_restarted`（`STONE_VIDEO_RECONCILE_ON_STARTUP=true`）。
- 自动化：`uv run pytest tests/unit/test_video_renderer.py tests/unit/test_video_subtitles.py tests/integration/test_video_jobs.py -q`。

### 2.13 跨 Agent 编排（数据 → 视频）

> 前置：具备 `sales:rw + video:rw` 的 Key；本机 ffmpeg/ffprobe 可用；复用 2.12 的图片/音频素材与上传步骤。

```bash
# 1. 建客户 + 2 条拜访记录（经销售端点，返回 id）
CARD_ID=$(curl -s -X POST http://127.0.0.1:9560/api/v1/agents/sales/cards \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"name":"编排客户","company":"某公司"}' | python -c 'import sys,json;print(json.load(sys.stdin)["id"])')
curl -s -X POST http://127.0.0.1:9560/api/v1/agents/sales/records \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"customerId":"'$CARD_ID'","content":"确认下周续约","result":"有意向"}'
curl -s -X POST ... -d '{"customerId":"'$CARD_ID'","content":"介绍新品","result":"待跟进"}'

# 2. 创建编排（202）；visitRecordIds=null 表示自动取最近 N 条
curl -s -X POST http://127.0.0.1:9560/api/v1/agents/orchestration/runs \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"brief":"根据拜访记录做客户回访口播","customerCardIds":["'$CARD_ID'"],"visitRecordIds":null,"visitLimitPerCustomer":5,"imageMaterialIds":["'$IMG1'","'$IMG2'"],"audioMaterialId":"'$AUDIO'"}'
# 预期：202 {runId,taskId,status:"queued",statusUrl,streamUrl,runUrl}

# 3. 轮询详情
curl -s http://127.0.0.1:9560/api/v1/agents/orchestration/runs/$RUN_ID -H "Authorization: Bearer $TOKEN"
# 预期：steps=[collect completed 100, video running→completed]；sources.customers 含客户名、visits 含 2 条摘要；
#       videoJobId 非空；completed 时 progress=100、outputMaterialId/downloadUrl 非空
curl -s http://127.0.0.1:9560/api/v1/tasks/$TASK_ID -H "Authorization: Bearer $TOKEN"
# 预期：result.stage 从 script/rendering/uploading 到 completed；result.videoTaskId 存在

# 4. 验证资料确实注入脚本（子任务 input）
#    detail.videoJobId 对应 /api/v1/agents/video/jobs/{videoJobId}，脚本应提及客户/拜访内容；
#    数据库核对：agent_task(type=video).input.dataContext 含 "<sales_context>" 与客户名。

# 5. 成片 ffprobe（与 2.12 相同）
curl -s -o out.mp4 http://127.0.0.1:9560/api/v1/files/$OUTPUT_MATERIAL_ID -H "Authorization: Bearer $TOKEN"
ffprobe -v error -show_entries stream=codec_name,codec_type,width,height:format=duration -of json out.mp4
# 预期：h264 + aac + duration≈10s + 无字幕流

# 6. 网关入口（仅 async）
curl -s -X POST http://127.0.0.1:9560/api/v1/gateway/dispatch \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"input":"用客户拜访记录做口播视频","intent":"orchestration","responseMode":"async","payload":{"customerCardIds":["'$CARD_ID'"],"imageMaterialIds":["'$IMG1'"]}}'
# 预期：202 {taskId,runId,statusUrl,streamUrl,runUrl,intent:"orchestration",mode:"async"}
# responseMode=sync/stream -> 400；缺 sales:rw 或 video:rw -> 403；无凭证 -> 401

# 7. 错误路径
# 他人客户/记录/素材 -> 404；记录不属于所选客户 -> 400；重复 customerCardIds -> 400
# visitRecordIds 51 条 -> 400/422；图片 0 张 -> 400；同用户并发子视频超限 -> run failed(rate_limited)
# 服务重启后遗留 queued/running run/step/父任务 -> failed，error 含 server_restarted
```

- 自动化：`uv run pytest tests/unit/test_orchestration_context.py tests/integration/test_orchestration_runs.py -q`。
- SSE：`GET /api/v1/stream/{parentTaskId}` 的 `progress` 帧应带 `job_id` 与 `run_id`。

### 2.14 编排取消 / 重试 / 自动重试

> 前置：同 2.13；真实 ffmpeg + Redis，便于观察子进程与并发槽。

```bash
# 1. 创建 10s 音频编排，等到 running 且子视频 progress>=20
curl -s -X POST http://127.0.0.1:9560/api/v1/agents/orchestration/runs ... # 同 2.13
# 轮询详情：status=running、videoJobId 非空；再查 /agents/video/jobs/<videoJobId> 到 progress>=20

# 2. 取消（预期 200，通常 <1s；stage=cancelled）
curl -s -X POST http://127.0.0.1:9560/api/v1/agents/orchestration/runs/$RUN_ID/cancel \
  -H "Authorization: Bearer $TOKEN"
# 预期：{"status":"failed","stage":"cancelled","error":"Orchestration cancelled by user",...}
# 子视频 /agents/video/jobs/<videoJobId> -> failed；tasklist 中该 ffmpeg 进程消失
# Redis：video:slots:v2:<user_id> 的 ZCARD 为 0（槽已释放）

# 3. 重复取消 -> 409；他人 run 取消/重试 -> 404；无 sales:rw 或 video:rw -> 403

# 4. 重试 failed run（预期 202 新 runId；旧 run 仍 failed）
curl -s -X POST http://127.0.0.1:9560/api/v1/agents/orchestration/runs/$RUN_ID/retry \
  -H "Authorization: Bearer $TOKEN"
# 轮询新 run -> completed；下载 ffprobe 同 2.13（h264+aac+10s+无字幕）
# 对 running run 重试 -> 409

# 5. 自动重试（集成测试覆盖，真实故障不易复现）
# test_orchestration_auto_retry_recovers：首次子任务 failed(video_render_failed)、第二次 completed
# -> run completed、attempts=1、create_job 调用 2 次；持续失败 -> run failed、attempts=1
```

- 自动化：`uv run pytest tests/integration/test_orchestration_runs.py -q`（13 个用例）。
- 限制：取消依赖本进程内 runner/子任务映射；重启后无任务可取消，由 reconciliation 置 failed。

### 2.15 素材库复用（v1.12，普通视频页与编排页）

```bash
# 1. 上传两张图 + 一段音频（复用 2.12 素材）
curl -s -X POST http://127.0.0.1:9560/api/v1/files -H "Authorization: Bearer $TOKEN" \
  -F "file=@first.png;type=image/png"     # 记下 id1
curl -s -X POST http://127.0.0.1:9560/api/v1/files -H "Authorization: Bearer $TOKEN" \
  -F "file=@second.png;type=image/png"    # 记下 id2
curl -s -X POST http://127.0.0.1:9560/api/v1/files -H "Authorization: Bearer $TOKEN" \
  -F "file=@voice.m4a;type=audio/mp4"     # 记下 audio

# 2. 列表（最近上传应在前）
curl -s "http://127.0.0.1:9560/api/v1/files?type=image&limit=10" -H "Authorization: Bearer $TOKEN"
curl -s "http://127.0.0.1:9560/api/v1/files?type=audio" -H "Authorization: Bearer $TOKEN"
# 预期：200 {items,nextCursor,hasMore}；item 含 source:"user_upload" 与
#       downloadUrl:"/api/v1/files/<id>"；id1/id2/audio 均出现

# 3. 用素材库 ID 创建编排（不再上传，且不传 images 文件）
curl -s -X POST http://127.0.0.1:9560/api/v1/agents/orchestration/runs \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"brief":"素材库复用冒烟","customerCardIds":["'$CARD_ID'"],"imageMaterialIds":["'$ID1'"],"audioMaterialId":"'$AUDIO'"}'
# 预期：202；轮询 completed；ffprobe 成片 h264 1280x720 + aac + ≈10s

# 3b. 用素材库 ID 创建普通视频任务（同样不传 images 文件）
curl -s -X POST http://127.0.0.1:9560/api/v1/agents/video/jobs \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"brief":"素材库视频冒烟","imageMaterialIds":["'$ID1'","'$ID2'"],"audioMaterialId":"'$AUDIO'"}'
# 预期：202；轮询 completed；ffprobe 成片 h264 + aac；首图方向跟随 ID1

# 4. 错误/隔离
curl -s "http://127.0.0.1:9560/api/v1/files?type=unknown" -H "Authorization: Bearer $TOKEN"  # 400
# 用户 B 列表看不到用户 A 的素材；用他人 material id 创建编排 -> 404
```

- 自动化：`uv run pytest tests/integration/test_files.py -q`（列表筛选/分页/隔离）。
- 真实冒烟脚本：`backend/.data/video-smoke/material_library_smoke.py`（上传 → 列表 → 仅用素材库 ID 创建编排 → ffprobe）。

### 2.16 NL → 销售执行（v1.13）

```bash
# 1. 真实 LLM：查询（也可返回 needs_clarification）
curl -s -X POST http://127.0.0.1:9560/api/v1/agents/sales/actions/plan \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"input":"查一下张三","clientContext":{"timeZone":"Asia/Shanghai"}}'
# 预期：200；status=completed（items 仅本人数据）或 needs_clarification

# 2. 创建名片：plan -> needs_confirmation -> confirm
PLAN=$(curl -s -X POST http://127.0.0.1:9560/api/v1/agents/sales/actions/plan \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"input":"给张三创建一张名片，公司是甲公司","clientContext":{"timeZone":"Asia/Shanghai"}}')
# 预期：status=needs_confirmation；preview 含客户姓名/公司；记下 pendingActionId
curl -s -X POST "http://127.0.0.1:9560/api/v1/agents/sales/actions/$ACTION_ID/confirm" \
  -H "Authorization: Bearer $TOKEN" -H "Idempotency-Key: nl-card-1"
# 预期：201 status=created；GET /agents/sales/cards 可见张三

# 3. 重复/过期：同 Idempotency-Key 再 confirm -> 201 回放；换 key -> 409 action_expired
#    删除 Redis key sales:action:<userId>:<actionId> 后 confirm -> 409

# 4. 越权：用户 B 带用户 A 的 customerId plan -> needs_clarification；
#    结构化为 A 的 customer 创建 visit/record -> 404
```

- 自动化：`uv run pytest tests/unit/test_sales_action_planner.py tests/integration/test_sales_actions.py -q`（解析/白名单/澄清/确认/过期/幂等/隔离），以及 `tests/integration/test_sales.py` 的归属校验用例。
- 审计：`sales.action.plan/confirm/cancel`，meta 不含输入原文；写库另记 `data.write`。

### 2.17 多子流聚合（v1.14）

```bash
# 1. 成功聚合：一条请求并行跑调研 + 文案
curl -N -X POST http://127.0.0.1:9560/api/v1/gateway/dispatch \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"input":"AI CRM 市场趋势，写一条朋友圈新品文案","responseMode":"aggregate","intents":["research","copywriting"],"payload":{"useSearch":false}}'
# 预期：首帧 meta.mode=aggregate，streams 含两路 task_id；token 帧带 stream_id；
#       两路 stream_done（含 result_id）；最后只有一条 done，status=completed
# 用两个 result_id 分别 GET /api/v1/agents/research/{id} 与 /api/v1/agents/copywriting/{id} -> 200
# 用两个 task_id GET /api/v1/tasks/{id} -> completed

# 2. 校验：少于 2 个/重复/非流式 intent、aggregate + intent、非 aggregate 带 intents -> 400
curl -s -X POST http://127.0.0.1:9560/api/v1/gateway/dispatch \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"input":"调研并写文案","responseMode":"aggregate","intents":["research"]}'
# 预期：400 validation_error

# 3. 权限：只有 research:rw 的 API Key -> 403（required copywriting:rw）；service token -> 403
# 4. 容量：先占满 gen:slots:v2:<userId> 两槽（ZADD 两个未来 score 的 member），再聚合 -> 429 rate_limited（details required/active/limit）
# 5. 断连：流式途中 Ctrl+C；随后 task 端点仍 completed，结果端点可查，gen:slots:v2 的 ZCARD 归零
```

- 预期协议细节：
  - 子流失败只发 `stream_error`，绝不发顶层 `error`（前端 `client.stream` 会把顶层 error 当致命错误）；另一路继续，最终 `done.status=partial`。
  - 启动阶段失败（scope/模型/payload/熔断/容量）在建流前返回 JSON；若一个子流已启动、另一个启动失败，SSE 仍建立，失败路在 `meta` 中标 `status=failed` 并立即 `stream_error`。
  - `gateway.dispatch` 整条聚合只审计一次，meta.intent=aggregate、meta.mode=aggregate；`gen:slots:v2:<userId>` 的 ZCARD 最终为 0。
- 自动化：`uv run pytest tests/unit/test_aggregate_merge.py tests/integration/test_gateway_aggregate.py -q`（合并器、成功/部分失败/启动失败/scope/熔断/容量/断连/审计）。
- 注意：默认 `generation_max_concurrent=2`，两路聚合会占满并发；先停掉其他生成任务再验证。

### 2.18 自动多意图建议（v1.15）

```bash
# 1. 多意图：route 返回两路建议，但不自动执行
curl -s -X POST http://127.0.0.1:9560/api/v1/gateway/route \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"input":"调研 AI CRM 趋势并写一条朋友圈文案"}'
# 预期：200；intent=copywriting（朋友圈长度 3 胜出），layer=rule，
#       intents=["research","copywriting"]，无副作用（无 task、无审计）

# 2. 单意图：不返回建议
curl -s -X POST http://127.0.0.1:9560/api/v1/gateway/route \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"input":"帮我调研 AI CRM 趋势"}'
# 预期：intent=research，intents=null

# 3. 销售/编排主意图不升级（即使句子里同时有调研与文案词）
curl -s -X POST http://127.0.0.1:9560/api/v1/gateway/route \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"input":"整理拜访计划前先调研竞品，再写一条朋友圈文案"}'
# 预期：intent=sales，intents=null（拜访计划长度 4 胜出）
```

- 用第 1 步返回的 `intents` 手动调 `POST /api/v1/gateway/dispatch`（`responseMode=aggregate`），预期与 2.17 一致：两路 completed、一条 `gateway.dispatch` 审计、`gen:slots:v2` 的 ZCARD 归零。
- 自动化：`uv run pytest tests/unit/test_multi_intent.py tests/integration/test_gateway.py -q`。
- 边界：只识别 research + copywriting；未改规则 YAML/classifier；v1.15 时两路子流共享原输入（v1.16 已按意图拆分，见 2.19）；route 不做 scope 预检（缺 scope 时 aggregate 返回 403）。

### 2.19 aggregate 按意图拆分输入（v1.16）

```bash
# 1. 混合输入：两路子流使用拆分后的输入
curl -N -X POST http://127.0.0.1:9560/api/v1/gateway/dispatch \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"input":"调研 AI CRM 趋势并写一条朋友圈文案","responseMode":"aggregate","intents":["research","copywriting"],"payload":{"useSearch":false}}'
# 预期：两路 completed；research 详情 topic="调研 AI CRM 趋势"；
#       copywriting 详情 purpose="AI CRM 趋势，写一条朋友圈文案"

# 2. 显式 payload 覆盖自动拆分
#    同一 input，payload 增加 {"topic":"自定义调研主题","purpose":"自定义文案用途"}
# 预期：research.topic=自定义调研主题；copywriting.purpose=自定义文案用途

# 3. 不可拆分回退：没有调研动作词
curl -N -X POST http://127.0.0.1:9560/api/v1/gateway/dispatch \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"input":"AI CRM 趋势，写一条朋友圈文案","responseMode":"aggregate","intents":["research","copywriting"],"payload":{"useSearch":false}}'
# 预期：两路仍使用完整 input；research.topic=完整 input，copywriting.purpose=完整 input 前 64 字
```

- 自动化：`uv run pytest tests/unit/test_multi_intent.py tests/integration/test_gateway_aggregate.py -q`（拆分、显式覆盖、聚合回归）。
- 边界：只在 aggregate 执行时拆分；单意图 dispatch 不变；无新增请求字段/OpenAPI 变更。

### 2.20 视频字幕烧录（v1.17）

> 前置：同 2.12（真实 ffmpeg + `STONE_VIDEO_RENDERER=ffmpeg`）；本机需有 CJK 字体，默认 `STONE_VIDEO_SUBTITLE_FONT=Microsoft YaHei`（Linux 可改为 `Noto Sans CJK SC` 等）。

```bash
# 1. 开启字幕（无音频：单图 3s）
curl -s -X POST http://127.0.0.1:9560/api/v1/agents/video/jobs \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"brief":"字幕静音冒烟","imageMaterialIds":["'$IMG1'"],"subtitles":true}'
# 轮询详情预期：completed；subtitles=true；script 非空；task.result.hasSubtitles=true
# 下载后 ffprobe：h264 1280x720 + aac + duration≈3s（没有独立 subtitle 流，字幕已烧进画面）

# 2. 有音频：字幕按 10s 音频时长分配
curl -s -X POST ... -d '{"brief":"字幕配音冒烟","imageMaterialIds":["'$IMG1'"],"audioMaterialId":"'$AUDIO'","subtitles":true}'
# 预期：completed；duration≈10s；抽帧可见底部逐句字幕（ffmpeg -ss 1.5 -i out.mp4 -frames:v 1 frame.png）

# 3. 关闭字幕（默认）：保持旧行为
curl -s -X POST ... -d '{"brief":"关闭字幕冒烟","imageMaterialIds":["'$IMG1'"],"audioMaterialId":"'$AUDIO'"}'
# 预期：completed；subtitles=false；画面无字幕

# 4. 编排/网关透传
# POST /api/v1/agents/orchestration/runs 带 "subtitles":true
# 预期：子视频 detail.subtitles=true；重试后仍为 true（input_payload 保留）
# POST /api/v1/gateway/dispatch（video/orchestration，payload.subtitles=true）同上
```

- 自动化：`uv run pytest tests/unit/test_video_subtitles.py tests/unit/test_video_renderer.py tests/integration/test_video_jobs.py tests/integration/test_orchestration_runs.py -q`。
- 边界：字幕默认按 TTS 词级时间戳对齐（v1.49 起），长脚本在短视频里仍可能切换较快；无有效 cue 时只告警不失败；字幕文件写在临时目录，任务结束即删除；不生成外挂 SRT。
- 迁移：`uv run alembic upgrade head` 应执行 `0005_video_task_subtitles`。

### 2.21 视频 TTS 自动配音（v1.18）

> 前置：同 2.12；`STONE_VIDEO_TTS_PROVIDER=edge`（默认，需联网；无网可改 `mock` 只验证链路，不能冒充真实语音通过）。

```bash
# 1. TTS（无上传音频；单图）：脚本自动合成配音
curl -s -X POST http://127.0.0.1:9560/api/v1/agents/video/jobs \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"brief":"TTS 配音冒烟","imageMaterialIds":["'$IMG1'"],"tts":true}'
# 预期：completed；detail.tts=true；audioMaterialId=null；
#       task.result.audioSource="tts"、hasTts=true、hasAudio=true
# 下载后 ffprobe：h264 1280x720 + aac；duration≈脚本语音时长（非固定 3s）
# 音轨非静音：ffmpeg -i out.mp4 -af volumedetect -f null -（mean_volume 明显大于 -50dB）

# 2. TTS + 字幕
curl -s -X POST ... -d '{"brief":"TTS 字幕冒烟","imageMaterialIds":["'$IMG1'"],"tts":true,"subtitles":true}'
# 预期：completed；tts=true、subtitles=true；字幕按生成语音总时长分配；抽帧可见字幕

# 3. 互斥：上传音频 + TTS
curl -s -X POST ... -d '{"brief":"冲突","imageMaterialIds":["'$IMG1'"],"audioMaterialId":"'$AUDIO'","tts":true}'
# 预期：400；details.reason="tts_audio_conflict"

# 4. TTS 关闭：沿用上传音频（10s）或静音（每图 3s）
curl -s -X POST ... -d '{"brief":"关闭 TTS","imageMaterialIds":["'$IMG1'"],"audioMaterialId":"'$AUDIO'"}'
# 预期：completed；tts=false；duration≈10s

# 5. 编排/网关透传
# POST /api/v1/agents/orchestration/runs 带 "tts":true
# 预期：子视频 detail.tts=true；重试后仍为 true；与 audioMaterialId 同时出现 -> 400
# POST /api/v1/gateway/dispatch（video/orchestration，payload.tts=true）同上
```

- 自动化：`uv run pytest tests/unit/test_video_tts.py tests/unit/test_video_subtitles.py tests/integration/test_video_jobs.py tests/integration/test_orchestration_runs.py -q`。
- 边界：TTS 为整段脚本合成，可选精选音色与语速（v1.50）；音频只写临时目录，不落素材库；Edge 失败为 `video_tts_failed`（编排自动重试 1 次），Provider 不可用为 `tts_unavailable`（503）。
- 迁移：`uv run alembic upgrade head` 应执行 `0006_video_task_tts`。

### 2.22 字幕精确时间戳 + AI 分镜（v1.19）

> 前置：同 2.12；`STONE_VIDEO_TTS_PROVIDER=edge` 且可联网；LLM 可用（真实或 `mock`）。

```bash
# 1. TTS + 字幕 + AI 分镜（2 张图；脚本尽量包含数字）
curl -s -X POST ... -d '{"brief":"客户跟进三步法，重点有三个","imageMaterialIds":["'$IMG1'","'$IMG2'"],"tts":true,"subtitles":true,"storyboard":true}'
# 预期：completed；detail.storyboard=true；
# subtitleTiming.source="tts"；cues 起止单调、不重叠，文本与脚本句子一致；
# storyboardPlan.shots 相邻首尾相接，末镜 end≈durationSeconds；shotCount/cueCount 与 agent_task.result 一致。

# 2. 成片与字幕
# ffprobe：h264 + aac、时长与 DB 一致；volumedetect 非静音；
# ffmpeg -ss <某条 cue 中点> 抽帧可见底部字幕。

# 3. 关闭字幕、只开分镜（无 TTS/音频）
curl -s -X POST ... -d '{"brief":"分镜静音冒烟","imageMaterialIds":["'$IMG1'","'$IMG2'"],"storyboard":true}'
# 预期：completed；无 ASS；subtitleTiming.source="estimated"；图片时长按镜头分配（非均分）。

# 4. 上传音频 + 分镜
curl -s -X POST ... -d '{"brief":"分镜音频冒烟","imageMaterialIds":["'$IMG1'"],"audioMaterialId":"'$AUDIO'","storyboard":true}'
# 预期：completed；subtitleTiming.source="estimated"；storyboardPlan 存在。

# 5. 分镜降级：让 LLM 不可用或返回非法 JSON
# 预期：storyboardPlan.source="fallback"，视频仍 completed，任务不失败。

# 6. 编排/网关透传
# POST /api/v1/agents/orchestration/runs 带 "storyboard":true -> 子视频 detail.storyboard=true；重试后仍保留
# POST /api/v1/gateway/dispatch（video/orchestration，payload.storyboard=true）同上
```

- 自动化：`uv run pytest tests/unit/test_video_timing.py tests/unit/test_video_storyboard.py tests/unit/test_video_tts.py tests/integration/test_video_jobs.py tests/integration/test_orchestration_runs.py tests/contract -q`。
- 迁移：`uv run alembic upgrade head` 应执行 `0007_video_task_storyboard`。
- 边界：时间戳为 TTS 词级（Edge `WordBoundary`；Mock/无边界时回退句级或字符占比）；边界文本不匹配时整体回退字符占比；镜头数 ≤ min(句子数, 图片数, `STONE_VIDEO_STORYBOARD_MAX_SHOTS`)；不做画面生成/视觉匹配，分镜只决定图片顺序与时长。

### 2.23 素材语义挑选与自动补齐（v1.20）

> 前置：同 2.12；`STONE_VIDEO_AUTO_MATERIAL_ENABLED=true`；真实 LLM 或 `STONE_LLM_PROVIDER=mock`；素材库至少有 3 张图片；目标数量 `STONE_VIDEO_AUTO_MATERIAL_TARGET=5`。验证 `source=llm` 时建议给图片起语义化文件名（如 `产品发布会现场.png`、`客户签约合影.png`），否则模型可能返回空数组而走回退。

```bash
# 0. 迁移（应执行 0008）
cd backend && uv run alembic upgrade head

# 1. 空图片 + 库中有图 → 自动挑选
# 先在 /files 上传 3 张图（记下 id），然后：
curl -s -X POST .../api/v1/agents/video/jobs -d '{"brief":"产品发布会与客户签约回顾，穿插团队办公日常","imageMaterialIds":[]}'
# 预期：202；完成后 detail.imageSelection.mode="auto"，source="llm"（mock LLM/非法 JSON/超时为 "fallback"），
# requested=0，target=5，candidates>=3，selected.length=3，autoMaterialIds 与 selected 一致；
# detail.inputMaterialIds 为按挑选顺序的 3 个 id；成片可播放。
# 注意：真实推理模型的思考内容会占用 max_tokens；若 400/1024 仍频繁回退，调大 STONE_VIDEO_MATERIAL_MAX_TOKENS / TIMEOUT_SECONDS。

# 2. 部分补齐：用户 1 张 + 库中另外 ≥2 张
curl -s -X POST .../api/v1/agents/video/jobs -d '{"brief":"客户签约与产品发布回顾，团队日常花絮","imageMaterialIds":["'$USER_IMG'"]}'
# 预期：202；完成后 mode="mixed"，selected[0] 为用户图，长度 3；autoMaterialIds 不含用户图；
# 脚本 prompt/分镜使用的图片数为 3（agent_task.result.imageCount/autoImageCount），成片首帧来自用户图（决定分辨率）。

# 3. LLM 失败回退
# 服务端设 STONE_LLM_PROVIDER=mock（MockLLMClient 返回 Markdown 非 JSON）或让 LLM 返回非法 JSON
# 预期：任务仍 completed；imageSelection.source="fallback"；autoMaterialIds 为素材库最近 N 张（created_at 倒序前 N）。

# 4. 空图 + 空素材库 / 关闭开关
curl -s -X POST .../api/v1/agents/video/jobs -d '{"brief":"x","imageMaterialIds":[]}'
# 库无可用图 -> 400，details.reason="no_image_materials"
# STONE_VIDEO_AUTO_MATERIAL_ENABLED=false 且空图 -> 400，details.reason="no_images"

# 5. 用户隔离
# 用用户 B 的素材库验证：用户 A 创建空图任务，不会挑到 B 的图片。
# 预期：selected 全部属于 A；A 的库为空时返回 400 no_image_materials。

# 6. 编排 / 网关
# 编排：imageMaterialIds=[] 且库有图 -> 202；run detail 的 imageMaterialIds 为子视频最终 id，imageSelection 存在。
# 网关：{"intent":"video","responseMode":"async","payload":{}}（库有图）-> 202；payload 可省略 imageMaterialIds。
# 编排重试会重新挑选（可能得到不同图片），run.input 保留用户原始请求。
```

- 自动化：`uv run pytest tests/unit/test_video_materials.py tests/integration/test_video_jobs.py tests/integration/test_orchestration_runs.py tests/integration/test_gateway_dispatch.py -q`。
- 迁移：`uv run alembic upgrade head` 应执行 `0008_video_task_image_selection`；`alembic check` 无 diff。
- 边界：LLM 为纯文本，语义只来自文件名（不做视觉理解）；目标数量不超过 `VIDEO_MAX_IMAGES`；自动补齐会改变用户只选少量图时的成片张数；分镜/脚本在挑选后使用最终图片数；挑选失败不失败任务。

### 2.24 Pillow 生成式数据卡片（v1.21）

> 前置：同 2.12（真实 ffmpeg）；需要系统 CJK 字体（Windows 默认微软雅黑；Linux 可设 `STONE_VIDEO_CARD_FONT_PATH` 指向 Noto CJK/文泉驿）。卡片模式仅编排支持，普通视频 / 网关 video 传 `imageSource=generate` 会 400 `card_data_required`。

```bash
# 0. 迁移（应执行 0009）
cd backend && uv run alembic upgrade head

# 1. 创建编排：generate + 空图片（可叠加 subtitles/tts）
curl -s -X POST http://127.0.0.1:9560/api/v1/agents/orchestration/runs \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"brief":"12 月客户回访回顾","customerCardIds":["'$CARD_ID'"],"imageSource":"generate","imageMaterialIds":[],"subtitles":true,"storyboard":true}'
# 预期：202；完成后 detail.imageSource="generate"，imageMaterialIds=[]，imageSelection=null，
#       cardPlan.source="pillow"、width=1080、height=1920，
#       cards 顺序为 cover → customer（每位客户一张）→ summary；
#       子视频 detail.storyboardPlan=null（卡片模式忽略 AI 分镜），subtitleTiming.source 为 estimated/tts。

# 2. 成片断言
curl -s -o cards.mp4 .../api/v1/files/$OUTPUT_MATERIAL_ID -H "Authorization: Bearer $TOKEN"
ffprobe -v error -show_entries stream=codec_name,width,height:format=duration -of json cards.mp4
# 预期：h264 1080x1920 + aac；TTS 时 duration 跟随语音，无音频时 卡片数×3s；
#       抽帧可见封面/客户卡/汇总卡，页面右上角显示页码与日期，底部字幕不压页脚。

# 3. TTS + 字幕
# 同一请求加 "tts":true
# 预期：completed；subtitleTiming.source="tts"；三张卡片按音频时长均分切换；volumedetect 非静音。

# 4. 客户较多
# 选 10 位客户：cardPlan.cards 长度=10（封面+8 位客户卡+汇总），truncated=true；汇总卡统计全部客户与拜访。
# 选 1 位客户：3 张卡片。

# 5. 错误路径
# generate + 非空 imageMaterialIds -> 400，details.reason="image_source_conflict"（编排创建阶段）
# 普通视频 / gateway video payload.imageSource="generate" -> 400，details.reason="card_data_required"
# 找不到 CJK 字体（如 STONE_VIDEO_CARD_FONT_PATH 指向不存在文件）-> 任务 failed，error 含 video_card_font_missing
# 他人客户 / 素材隔离同 2.13；编排重试仍为 generate（run.input 保留 imageSource）
```

- 自动化：`uv run pytest tests/unit/test_video_cards.py tests/integration/test_video_jobs.py tests/integration/test_orchestration_runs.py -q`。
- 迁移：`uv run alembic upgrade head` 应执行 `0009_video_task_cards`；`alembic check` 无 diff。
- 边界：卡片只含姓名/公司/职位/标签/拜访日期、结果与摘要，不含手机号/微信/邮箱/地址；不做图片生成以外的视觉理解；卡片模式与素材库图片互斥；最多 10 张（封面+汇总占 2 张），超出时只生成前几位客户卡；卡片模式忽略 storyboard；字体缺失会失败任务而不是输出豆腐块。

### 2.25 搜索 Tool 与按用户缓存（v1.22）

> 前置：Redis 可用；真实 SearXNG 可选。无 Docker/SearXNG 时用 `STONE_SEARCH_PROVIDER=mock` 验证缓存链路，真实搜索冒烟在结果中注明跳过。

```bash
# 0. 无需迁移；确认没有待生成迁移
cd backend && uv run alembic check

# 1. 同一用户同一主题连续两次调研（mock LLM/search 即可）
curl -sN -X POST http://127.0.0.1:9560/api/v1/agents/research \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"topic":"v1.22 search cache smoke"}'
# 预期：第一次 done.search_cache_hit=false；第二次同请求 done.search_cache_hit=true

# 2. Redis key 与隐私
/d/env/redis/redis-cli.exe --scan --pattern 'search:cache:v1:*'
/d/env/redis/redis-cli.exe TTL <key>
# 预期：key 含 tenant/user 与 SHA-256，不含原 topic；成功结果 TTL 约 3600s

# 3. 用户隔离
# 换另一个账号同 topic：done.search_cache_hit=false，key 数量 +1

# 4. 关闭搜索
# 请求加 "useSearch":false：done.search_degraded=true、done.search_cache_hit=false，key 数量不变

# 5. 配置与故障
# STONE_SEARCH_CACHE_ENABLED=false：每次都调用 provider，不写 key
# Redis 不可用：生成继续（fail-open），日志 warning 不含 query
```

- 自动化：`uv run pytest tests/unit/test_search_tool.py tests/integration/test_search_cache.py -q`。
- 边界：成功 3600s、空结果 300s、上游失败 60s；缓存 key 含 tenant/user；query 只以 SHA-256 进入 key；无 single-flight，并发 miss 可能重复调用一次。
- Web：同一用户同主题第二次生成后，结果区出现“本次搜索结果来自缓存，信息时效以来源页面为准。”；关闭搜索或降级时不显示。

### 2.26 任务所有权与租约（v1.23，多 worker 安全基础）

> 前置：PostgreSQL + Redis 可用。默认仍单 worker；本节验证租约是否生效，不代表已可开多 worker（完整限制见 `docs/风险与已知问题.md`）。

```bash
# 0. 迁移（应执行 0010）；alembic check 无 diff
cd backend && uv run alembic upgrade head
uv run alembic check

# 1. 创建一条 research 任务（mock LLM 即可），查 owner/lease/heartbeat
#    预期：owner_id 非空且等于实例 STONE_INSTANCE_ID；lease_expires_at ≈ now()+90s；
#          heartbeat_at 有值。
psql "$STONE_DATABASE_URL" -c \
  "SELECT id,status,owner_id,lease_expires_at,heartbeat_at FROM agent_task ORDER BY created_at DESC LIMIT 1;"

# 2. 等待 > 20s，再查 heartbeat_at
#    预期：heartbeat_at 前移，lease_expires_at 重新约为 now()+90s（任务仍 running 时）。

# 3. 模拟第二个 worker 的启动回收：用另一个 STONE_INSTANCE_ID 执行
cd backend && uv run python - <<'PY'
import asyncio
from app.core.config import get_settings
from app.data_layer.task_maintenance import reconcile_stale_tasks
from app.db.session import create_engine, create_session_factory
from app.db.uow import uow_factory_from_session_factory

async def main():
    engine = create_engine(get_settings())
    try:
        await reconcile_stale_tasks(uow_factory_from_session_factory(create_session_factory(engine)))
    finally:
        await engine.dispose()

asyncio.run(main())
PY
# 预期：A 的活跃任务（lease 未来）保持 running；只有 lease 过期/NULL 的任务变 failed。

# 4. 手工把某条任务 lease 改为过去，再跑一次上面的回收
psql "$STONE_DATABASE_URL" -c \
  "UPDATE agent_task SET lease_expires_at = now() - interval '1 minute' WHERE id = '<task-id>';"
# 预期：status=failed；result.error=lease_expired（NULL 租约则为 server_restarted）。

# 5. Fencing：任务被回收后，原 owner 再写终态应失败
#    集成测试已覆盖：update(..., expected={owner_id,status}) 抛 LeaseLost（HTTP 409 lease_lost），
#    且不会把 failed 覆盖回 completed。

# 6. 崩溃恢复：创建一条 research 任务后直接杀进程（或手工把 lease 置 NULL/过去），重启后端
#    预期：启动回收后任务 failed，不再永久 running；日志含 generation/video/orchestration reconciliation 警告。

# 7. 心跳/回收开关
# STONE_TASK_MAINTENANCE_ENABLED=false：不启动心跳与周期回收（启动回收仍按各自开关执行）。
# STONE_TASK_LEASE_TTL_SECONDS=10 + HEARTBEAT=1：可快速观察续租；不要在开发默认值下长期使用。
```

- 自动化：`uv run pytest tests/unit/test_lease.py tests/integration/test_task_leases.py -q`（12 个用例：lease_fields、实例 ID、心跳归属/not_before、三表回收、generation 回收、LeaseLost fencing）。
- 预期错误码：行存在但 owner/status 不满足 → `409 lease_lost`；行不存在 → `404 not_found`。
- 配置：`STONE_INSTANCE_ID`（默认 host:pid:random，**多进程必须唯一**）、`STONE_TASK_LEASE_TTL_SECONDS=90`、`STONE_TASK_LEASE_HEARTBEAT_SECONDS=20`、`STONE_TASK_RECONCILE_INTERVAL_SECONDS=30`、`STONE_TASK_MAINTENANCE_ENABLED=true`、`STONE_GENERATION_RECONCILE_ON_STARTUP=true`。
- 边界：默认 `--workers 1`；编排跨 worker 取消已支持（见 2.27），独立视频/生成取消传播见 2.36，SSE 单任务 token 回放见 2.29，aggregate 聚合流回放见 2.35，有界 shutdown 见 2.31，周期回收互斥见 2.32，NATS 事件总线见 2.33；多 worker 压测与执行恢复仍未完成，详见 `docs/风险与已知问题.md`。

### 2.27 编排跨 worker 取消（v1.24）

> 前置：两个 worker 进程共享同一 PG/Redis，`STONE_INSTANCE_ID` 必须不同；真实 ffmpeg 可用。取消端点落在 B，编排 run 运行在 A。

```bash
# 0. 无需迁移；确认无待生成迁移
cd backend && uv run alembic check

# 1. 启动 A/B（不同实例 ID/端口）
STONE_INSTANCE_ID=worker-a uv run uvicorn app.main:app --port 9560 --workers 1
STONE_INSTANCE_ID=worker-b STONE_LLM_PROVIDER=mock STONE_SEARCH_PROVIDER=none \
  STONE_STORAGE_BACKEND=local uv run uvicorn app.main:app --port 9561 --workers 1

# 2. 在 A 创建带长音频的编排（60s AAC + 1 张图），轮询 run 至 videoJobId 非空、子视频 running
#    Windows 可用 tasklist /FI "IMAGENAME eq ffmpeg.exe" 确认 ffmpeg=1
#    Redis 确认 video:slots:v2:<user_id> 的 ZCARD=1

# 3. 从 B 调取消
curl -s -X POST http://127.0.0.1:9561/api/v1/agents/orchestration/runs/<runId>/cancel \
  -H "Authorization: Bearer $TOKEN"
# 预期：200，响应 status=failed、stage=cancelled；B 不需要持有 runner

# 4. 在 A 轮询 run / 子视频 / 系统进程
curl -s http://127.0.0.1:9560/api/v1/agents/orchestration/runs/<runId> -H "Authorization: Bearer $TOKEN"
curl -s http://127.0.0.1:9560/api/v1/agents/video/jobs/<videoJobId> -H "Authorization: Bearer $TOKEN"
# 预期：≤2s 内子视频 failed（Video task cancelled）、ffmpeg 进程消失、
#       video:slots:v2:<user_id> 的 ZCARD=0；run 仍 failed/stage=cancelled，远端终态未被覆盖。

# 5. LeaseLost 兜底（集成测试覆盖）
# tests/integration/test_orchestration_runs.py::test_orchestration_remote_cancel_stops_child_video
# 用 data_layer 直接写 run/父任务 failed 模拟 worker B，断言 owner 取消子视频且哨兵 message 未被覆盖。
```

- 自动化：`uv run pytest tests/integration/test_orchestration_runs.py -k cancel -q`（本地取消、远端模拟取消、重复取消/重试隔离）。
- 边界：本用例覆盖编排链路；独立视频/生成任务的跨 worker 取消见 2.36。取消延迟取决于 `STONE_ORCHESTRATION_POLL_SECONDS`。

### 2.28 Redis 并发槽租约（v1.25）

> 前置：真实 Redis；无迁移。为便于观察崩溃回收，可用短 TTL 启动（心跳必须小于 TTL）：`STONE_SLOT_LEASE_TTL_SECONDS=5 STONE_SLOT_LEASE_HEARTBEAT_SECONDS=1`。默认生产值 90/20。

```bash
# 0. 无需迁移；确认无待生成迁移
cd backend && uv run alembic check

# 1. 启动（可两个进程验证跨 worker 上限）
STONE_INSTANCE_ID=slot-a STONE_SLOT_LEASE_TTL_SECONDS=5 STONE_SLOT_LEASE_HEARTBEAT_SECONDS=1 \
  uv run uvicorn app.main:app --port 9560 --workers 1
STONE_INSTANCE_ID=slot-b STONE_SLOT_LEASE_TTL_SECONDS=5 STONE_SLOT_LEASE_HEARTBEAT_SECONDS=1 \
  uv run uvicorn app.main:app --port 9561 --workers 1

# 2. 用户发起一个长任务（research 或视频），保持运行
#    查 ZSET：预期 ZCARD=1，member 的 score 每隔约 1s 前移，PTTL 约 2×TTL
redis-cli ZRANGE gen:slots:v2:<user_id> 0 -1 WITHSCORES
redis-cli PTTL gen:slots:v2:<user_id>
redis-cli ZRANGE video:slots:v2:<user_id> 0 -1 WITHSCORES

# 3. 同一用户从另一个 worker 再创建超过上限的任务
#    预期：429 rate_limited，details.required/active/limit 正确；ZSET 没有被部分写入

# 4. 崩溃回收：kill -9 持槽的 worker（不要在关闭流程中 release）
#    等待 > TTL 后，同一用户重新创建任务
#    预期：成功；旧 member 已被 ZREMRANGEBYSCORE 清理，ZCARD 只含新槽

# 5. 正常完成/失败/取消
#    预期：对应 gen:slots:v2 / video:slots:v2 的 ZCARD 归零；
#         空 ZSET 可能因 key TTL 短暂保留，断言用 ZCARD 而不是 EXISTS
```

- 自动化：`uv run pytest tests/unit/test_slots.py tests/unit/test_aggregate_merge.py tests/integration/test_gateway_aggregate.py tests/integration/test_video_jobs.py -q`。
- 配置：`STONE_SLOT_LEASE_TTL_SECONDS=90`、`STONE_SLOT_LEASE_HEARTBEAT_SECONDS=20`、`STONE_SLOT_LEASE_MAINTENANCE_ENABLED=true`。
- 边界：续租失败/Redis 长时间不可用会让槽提前过期，可能短暂超限；WATCH 冲突重试超过上限返回 `503 slot_contention`；未在 Redis Cluster/主从切换下验证；旧 `gen:active`/`video:active` 不再读写，滚动升级期间新旧 worker 限流不共享。

### 2.29 SSE 跨 worker token 回放（v1.26）

> 前置：真实 Redis；无迁移。默认 TTL 3600s、MAXLEN 20000；可用 `STONE_TASK_STREAM_*` 调整。为方便观察可开两个 worker 共享 PG/Redis。

```bash
# 0. 无需迁移；确认无待生成迁移
cd backend && uv run alembic check

# 1. 启动 A/B（不同实例 ID；mock LLM 便于确定性）
STONE_INSTANCE_ID=stream-a STONE_LLM_PROVIDER=mock STONE_SEARCH_PROVIDER=none \
  uv run uvicorn app.main:app --port 9560 --workers 1
STONE_INSTANCE_ID=stream-b STONE_LLM_PROVIDER=mock STONE_SEARCH_PROVIDER=none \
  uv run uvicorn app.main:app --port 9561 --workers 1

# 2. 在 A 发起 research，记录 task_id 与最后一帧 id（响应含 id: <stream-id>）
curl -N -X POST http://127.0.0.1:9560/api/v1/agents/research \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"topic":"SSE 回放验证"}'
# 预期：id: ... / event: meta -> 若干 token -> done；task_id 在 meta/done 中

# 3. 在 B 按游标回放（已完成的流）
curl -N "http://127.0.0.1:9561/api/v1/stream/<task_id>?after=<last_id>" \
  -H "Authorization: Bearer $TOKEN"
# 预期：先 meta（DB 合成），然后只补发 after 之后的帧，最后 done；不重复已接收 token
# 等价：-H "Last-Event-ID: <last_id>"；非法 after → 400，非法头忽略

# 4. Redis 检查
redis-cli XLEN task:stream:v1:<task_id>       # >0
redis-cli TTL task:stream:v1:<task_id>        # 0..3600

# 5. 断连后接管
#    Web 生成中模拟网络中断，或客户端 abort 后等待任务完成：
#    预期：Web 自动 GET /api/v1/stream/<task_id>?after=<last_id>，
#          文本继续追加且不重复，最终 done；视频/编排任务仍走状态流。
```

- 自动化：`uv run pytest tests/unit/test_task_stream.py tests/integration/test_task_stream_replay.py tests/integration/test_generation.py tests/integration/test_tasks_stream.py -q`（流 append/read/游标/TTL、回放、非法游标、外部写入者 tail、DB 终态合成、Redis 失败回退、断连后回放）。
- 配置：`STONE_TASK_STREAM_TTL_SECONDS=3600`、`STONE_TASK_STREAM_MAX_EVENTS=20000`、`STONE_TASK_STREAM_READ_BLOCK_MS=1000`、`STONE_TASK_STREAM_STATUS_CHECK_SECONDS=5`。
- 边界：只接管读流，不恢复执行；aggregate 流级回放见 2.35（稳定 `aggregate_id` + owner registry），但 worker 崩溃后只保留已写入帧；流超过保留期/MAXLEN 后回退状态流（无 token）；旧 worker 不写流。

### 2.30 Redis 共享熔断（v1.27）

> 前置：真实 Redis；无迁移。默认 `STONE_GATEWAY_BREAKER_BACKEND=redis`；测试 conftest 使用 `memory`。

```bash
# 0. 无迁移；确认
cd backend && uv run alembic check

# 1. 自动化（内存状态机 + Redis 双实例共享/并发探针/租约/失败回退 + pipeline 接线 + aggregate 记账）
uv run pytest tests/unit/test_gateway_breaker.py tests/unit/test_redis_breaker.py \
  tests/integration/test_gateway_shared_breaker.py \
  tests/integration/test_gateway_dispatch.py::test_dispatch_breaker_open_returns_503 \
  tests/integration/test_gateway_aggregate.py::test_aggregate_breaker_open_blocks_before_start \
  tests/integration/test_gateway_aggregate.py::test_aggregate_upstream_start_failure_records_breaker -q

# 2. 真实 Redis：两个 breaker 共享同一 intent（短 cooldown/lease）
cd backend && uv run python - <<'PY'
import asyncio
from redis.asyncio import Redis
from app.core.config import get_settings
from app.orchestration.breaker import RedisCircuitBreaker

async def main():
    redis = Redis.from_url(get_settings().redis_url, decode_responses=True)
    key = "gateway:breaker:v1:smoke_v127"
    await redis.delete(key)
    a = RedisCircuitBreaker(redis=redis, intent="smoke_v127", failure_threshold=3,
                            cooldown_seconds=2.0, probe_lease_seconds=5.0)
    b = RedisCircuitBreaker(redis=redis, intent="smoke_v127", failure_threshold=3,
                            cooldown_seconds=2.0, probe_lease_seconds=5.0)
    for _ in range(3):
        await a.record_failure()
    print(await redis.hgetall(key), "ttl=", await redis.ttl(key))
    print(await b.allow())          # (False, ≈2s)
    await asyncio.sleep(2.1)
    print(await b.allow())          # (True, 0.0) 唯一探针
    print(await b.allow())          # (False, ≈5s) 探针租约
    await b.record_success()
    print(await redis.exists(key))  # 0
    await redis.delete(key)
    await redis.aclose()

asyncio.run(main())
PY
# 预期：state=open / failures=3 / ttl=3600；B 在 OPEN 时拒绝；cooldown 后只放行一个探针；
#       第二次拒绝的 Retry-After≈探针租约；success 后 key 删除。
```

- 配置：`STONE_GATEWAY_BREAKER_BACKEND=redis`、`STONE_GATEWAY_BREAKER_PROBE_LEASE_SECONDS=180`、`STONE_GATEWAY_BREAKER_STATE_TTL_SECONDS=3600`、`STONE_GATEWAY_BREAKER_REDIS_TIMEOUT_SECONDS=0.5`。
- 边界：Redis 故障/超时/WATCH 冲突耗尽时 fail-open；OPEN 中迟到成功忽略；探针租约到期按失败重新 OPEN；无指标；未在 Redis Cluster/主从切换下验证。

### 2.31 有界 shutdown（v1.28）

> 前置：真实 DB/Redis；无迁移。默认总预算 10s；冒烟可用 `STONE_SHUTDOWN_TIMEOUT_SECONDS=1`。

```bash
# 0. 无迁移；确认
cd backend && uv run alembic check

# 1. 自动化（确定性覆盖：注入卡住的 generation producer，断言 2s 内退出并取消）
uv run pytest tests/unit/test_shutdown.py tests/integration/test_shutdown.py -q
# 预期：wait_bounded 超时/取消/放弃任务、GenerationRunner shutdown、lifespan 有界退出全部通过

# 2. 正常关闭冒烟（无在途任务应快速退出）
STONE_SHUTDOWN_TIMEOUT_SECONDS=1 STONE_LLM_PROVIDER=mock STONE_SEARCH_PROVIDER=none \
  uv run uvicorn app.main:app --port 9560 --workers 1 --timeout-graceful-shutdown 2
# 启动后 Ctrl+C；预期：1s 内退出，无 "did not finish" warning

# 3. 在途 generation 冒烟（可选）
#    启动服务后，用 mock LLM 发起 async research；由于默认 mock 立即完成，
#    可在调试器中把 app.state.llm_client.delay_seconds 设为 30，
#    再停止服务。预期：进程在预算内退出；任务 failed / result.error=cancelled。
```

- 配置：`STONE_SHUTDOWN_TIMEOUT_SECONDS=10`（`0` 表示不等待）；Docker `stop_grace_period` / systemd `TimeoutStopSec` 需明显大于预算；长连接/SSE 配 uvicorn `--timeout-graceful-shutdown`。
- 顺序：reconcile/warmup → pipeline → orchestration → video → generation（75% 自然收尾后强制取消）→ slot heartbeat → task heartbeat → event bus → Redis → engine。
- 边界：永久吞掉 `CancelledError` 的任务、`to_thread` 线程、ffprobe/ffmpeg 极端卡死仍可能拖到 Python 退出阶段；被放弃任务的租约在 TTL（90s）后由其他 worker 回收。

### 2.32 周期回收 advisory lock 互斥（v1.29）

> 前置：真实 PostgreSQL（测试库即可）；无迁移。锁为事务级，不需要 Redis。

```bash
# 1. 自动化（真实 PG 锁，fakeredis 不参与）
cd backend && uv run pytest tests/integration/test_reconcile_lock.py -q
# 预期：5 passed（抖动边界、锁互斥、持锁跳过、并发 cycle 串行、锁异常 fail-open）

# 2. 全量门禁
cd .. && uv run pytest -q
uv run ruff check . && uv run ruff format --check .
uv run mypy backend/app apps/cli/stone_cli
PYTHONPATH="backend;apps/cli" uv run lint-imports
cd backend && uv run alembic check
# 预期：pytest 439 passed, 4 skipped（未启动 NATS 时）；ruff/format/mypy/import-linter/alembic 全绿；OpenAPI 无变化

# 3. 手工（可直接用后端 venv 跑一段 asyncio 脚本）
#    创建两个独立 engine，monkeypatch task_maintenance.reconcile_stale_tasks 为计数并 sleep 的实现，
#    并发调用两次 run_reconcile_cycle。
# 预期：一个返回计数、另一个返回 None；持锁期间 pg_locks 出现 locktype='advisory' 且 granted，
#       事务结束后该锁消失；取锁抛错时回退为未加锁回收。
```

- 行为：启动回收与周期循环共用 `pg_try_advisory_xact_lock(0x53544F4E)`；锁事务内 `SET LOCAL idle_in_transaction_session_timeout = 0`；未获锁的 worker 跳过该轮；取锁异常 fail-open（reconciler 幂等）。
- 边界：无持久 leader，每轮临时选主；慢回收会占用锁到该轮结束；滚动升级期旧 worker 不取锁；锁跳过/持锁时长只有 debug 日志，无指标；PostgreSQL 专属。

### 2.33 NATS JetStream 事件总线（v1.30，可选）

> 前置：真实 PostgreSQL/Redis；NATS 2.10+ 且启用 JetStream。默认 `inprocess` 不需要 NATS。

```bash
# 1. 启动本地 NATS（或用 compose：docker compose -f infra/docker-compose.yml up -d nats）
#    Windows 可用 winget download NATSAuthors.NATSServer 解压后运行
nats-server -js -p 9565 -m 9566 -sd /tmp/nats-data

# 2. 自动化：主题/信封/总线单元 + 真实 NATS 集成
cd backend
uv run pytest tests/unit/test_event_subjects.py tests/unit/test_event_envelope.py \
  tests/unit/test_nats_event_bus.py -q
# 预期：21 passed
STONE_TEST_NATS_URL=nats://127.0.0.1:9565 \
  uv run pytest tests/integration/test_event_bus_nats.py -q
# 预期：4 passed（双 worker 单消费、离线补投、失败重投、close 停止 consumer）

# 3. 应用冒烟（NATS 模式）
STONE_EVENT_BUS_BACKEND=nats STONE_NATS_URL=nats://127.0.0.1:9565 \
STONE_LLM_PROVIDER=mock STONE_SEARCH_PROVIDER=none \
  uv run uvicorn app.main:app --port 9560 --workers 1
curl -s http://127.0.0.1:9560/ready
# 预期：200，checks 含 "event_bus":true；JetStream 中存在 STONE_EVENTS 与 durable consumer
# 停掉 NATS 后 /ready 变 503 且 "event_bus":false；重启 NATS 后恢复 200

# 4. 全量门禁
cd .. && STONE_TEST_NATS_URL=nats://127.0.0.1:9565 uv run pytest -q
# 预期：443 passed（含 4 个 NATS 集成用例）；ruff/format/mypy/import-linter/alembic 全绿
```

- 配置：`STONE_EVENT_BUS_BACKEND=inprocess|nats`（默认 inprocess）、`STONE_NATS_URL`（默认 `nats://127.0.0.1:9565`）、`STONE_NATS_EVENT_STREAM=STONE_EVENTS`、`STONE_NATS_EVENT_SUBJECT_PREFIX=events`、保留 86400s、consumer `max_deliver=5`、`ack_wait=30`、`max_ack_pending=100`；多 worker 部署必须显式启用 nats。
- 行为：`events.{domain}.{entity}.{action}.v1`；`Nats-Msg-Id=event_id`；durable pull consumer 跨 worker 竞争消费；失败 `nak`，达到 `max_deliver` 后 `term`；无索引能力的 worker 不订阅。
- 边界：commit→publish 崩溃窗口、at-least-once 重复、跨 worker 顺序不保证、1MB payload 上限、无 DLQ/指标、单 NATS 未验证集群、滚动升级 consumer 配置；详见 `docs/风险与已知问题.md` §2.5。

### 2.34 research 深度调研图（v1.31）

> 前置：真实 PostgreSQL/Redis；可只用 mock LLM/search。deep 必须开启搜索。

```bash
# 1. 图与解析单测
cd backend
uv run pytest tests/unit/test_research_graph.py -q
# 预期：15 passed（规划/反思 JSON、并行搜索、去重/上限、缓存命中、全部/部分失败）

# 2. research 深研集成（需测试库）
uv run pytest tests/integration/test_generation.py -k research_deep -q
# 预期：5 passed（deep 完成并记录 input.depth、requires_search 400、disabled 400、图异常回退、超时回退）

# 3. 应用冒烟（mock LLM/search，真实 DB/Redis）
STONE_LLM_PROVIDER=mock STONE_SEARCH_PROVIDER=mock \
  uv run uvicorn app.main:app --port 9560 --workers 1
# 登录后：
curl -N -X POST http://127.0.0.1:9560/api/v1/agents/research \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"topic":"2026 AI Agent 趋势","depth":"deep"}'
# 预期：meta -> token... -> done；GET /api/v1/tasks/<task_id> 的 input.depth="deep" 且 completed
curl -s -X POST http://127.0.0.1:9560/api/v1/agents/research \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"topic":"x","depth":"deep","useSearch":false}'
# 预期：400，code=deep_research_requires_search
# STONE_RESEARCH_DEEP_ENABLED=false 重启后同请求 → 400 deep_research_disabled
# 不带 depth 的标准请求 → completed，input.depth="standard"

# 4. 全量门禁
cd ..
uv run pytest -q
# 预期：460 passed, 4 skipped（未设置 STONE_TEST_NATS_URL 时 NATS 用例跳过）
uv run ruff check backend apps/cli && uv run ruff format --check backend apps/cli
uv run mypy backend/app apps/cli/stone_cli
uv run lint-imports
cd backend && uv run alembic check
```

- 配置：`STONE_RESEARCH_DEEP_ENABLED`（默认 true）、`MAX_QUERIES=4`、`MAX_ROUNDS=2`、`MAX_RESULTS=20`、`LLM_MAX_TOKENS=1024`、`TIMEOUT_SECONDS=90`。
- 行为：`depth=deep` 时 `prepare` 内运行 LangGraph（plan → 并行 search → reflect → 可选再 search）；URL 精确去重、跳过空 URL、最多 20 条；`search_cache_hit` 仅全部查询命中时为 true；整图超时/异常回退标准单查询。
- 边界：无 checkpoint/断点续跑、无深研进度帧/指标、超时/异常回退对用户不可见、真实 LLM 规划质量未评估；详见 `docs/风险与已知问题.md` §5。

### 2.35 aggregate SSE 跨 worker 回放（v1.32）

> 前置：真实 PostgreSQL/Redis；mock LLM/search 即可。验证跨 worker 时起两个 uvicorn（9560/9561）共享同一 Redis/DB。

```bash
# 1. 单测（registry / relay / merge meta）
cd backend
uv run pytest tests/unit/test_aggregate_stream_registry.py tests/unit/test_aggregate_relay.py tests/unit/test_aggregate_merge.py -q
# 预期：18 passed（owner/跨用户、TTL、终态、bytes、producer 断连继续、incomplete 合成）

# 2. 聚合回放集成（需测试库）
uv run pytest tests/integration/test_aggregate_stream_replay.py tests/integration/test_gateway_aggregate.py -q
# 预期：19 passed（meta.aggregate_id/帧 id、全量回放、游标、owner 404、非法游标 400、外部写入 tail、registry 合成终态、断连后回放）

# 3. 双 worker 冒烟（mock LLM/search，真实 DB/Redis）
cd backend
STONE_LLM_PROVIDER=mock STONE_SEARCH_PROVIDER=mock \
  uv run uvicorn app.main:app --port 9560 --workers 1 &
STONE_LLM_PROVIDER=mock STONE_SEARCH_PROVIDER=mock \
  uv run uvicorn app.main:app --port 9561 --workers 1 &
# 登录后从 A 发起 aggregate，读到 meta/首个 token 后断开（Ctrl-C 或 curl --max-time）：
curl -N --max-time 1 -X POST http://127.0.0.1:9560/api/v1/gateway/dispatch \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"input":"AI CRM 市场趋势，写一条朋友圈文案","responseMode":"aggregate","intents":["research","copywriting"],"payload":{"useSearch":false}}'
# 记录 meta.aggregate_id 与最后 id；等子任务完成后从 B 回放：
curl -N "http://127.0.0.1:9561/api/v1/stream/aggregate/$AGG_ID?after=$LAST_ID" \
  -H "Authorization: Bearer $TOKEN"
# 预期：meta -> 剩余 token/stream_done... -> done；从 0-0 可拿完整帧；另一用户 GET 404
```

- 行为：aggregate 合并 producer 脱离 HTTP 响应，断连后继续写 `task:stream:v1:{aggregate_id}`；registry `aggregate:stream:meta:v1:{id}` 保存 owner/meta/终态并按 tenant/user 鉴权。Web `useAggregateGeneration` 在 `stream_incomplete`/网络中断时按 `after` 自动续传，保留已收 token。
- 边界：不恢复执行；worker 崩溃只保留已写入帧，registry 可能停在 running 到 TTL；页刷新不恢复；无指标；详见 `docs/风险与已知问题.md` §2.1。

### 2.36 独立视频 / 生成任务跨 worker 取消（v1.33）

> 前置：真实 PostgreSQL/Redis；视频冒烟需要真实 ffmpeg。准备一段足够长的音频或大图，确保取消时 ffmpeg 仍在运行；mock LLM 生成过快时，生成取消以集成测试为准。

```bash
# 1. 单测 + 集成（取消信号、视频/生成端点、owner watcher）
cd backend
uv run pytest tests/unit/test_cancellation.py tests/integration/test_video_cancel.py tests/integration/test_generation_cancel.py -q
# 预期：7 passed
# - CancellationStore request/requested/clear/TTL
# - 本地视频取消：render gate 卡住 -> cancel 200 -> job/task failed cancelled -> 槽归零
# - 跨 worker 视频取消：清空本地 _job_tasks/_job_slots 后 cancel -> Redis 信号 watcher 终止 background
# - 生成取消：gated LLM -> cancel 200 -> failed/cancelled -> 原始/重放 SSE error cancelled -> 信号清除
# - 他人 404、终态 409、非 research/copywriting 400

# 2. 双 worker 冒烟（9560=A，9561=B，真实 DB/Redis/ffmpeg）
cd backend
STONE_LLM_PROVIDER=mock STONE_SEARCH_PROVIDER=mock STONE_VIDEO_PRESET=veryslow \
  STONE_INSTANCE_ID=smoke-v133-a uv run uvicorn app.main:app --port 9560 --workers 1 &
STONE_LLM_PROVIDER=mock STONE_SEARCH_PROVIDER=mock STONE_VIDEO_PRESET=veryslow \
  STONE_INSTANCE_ID=smoke-v133-b uv run uvicorn app.main:app --port 9561 --workers 1 &
# 登录后上传一张大图 + 足够长的音频（或长图序列），从 A 创建视频任务：
curl -s -X POST http://127.0.0.1:9560/api/v1/agents/video/jobs \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"brief":"cancel smoke","imageMaterialIds":["<image-id>"],"audioMaterialId":"<audio-id>"}'
# 轮询 A 详情直到 status=running 且本机存在 ffmpeg 进程，然后从 B 取消：
curl -s -X POST http://127.0.0.1:9561/api/v1/agents/video/jobs/<jobId>/cancel \
  -H "Authorization: Bearer $TOKEN"
# 预期：200，<1s 返回 failed / "Video task cancelled"；A 上 ffmpeg 在 1–2s 内消失；
#       job/task 均 failed 且 task.result.error=cancelled；video:slots:v2:<user> ZCARD=0；
#       task:cancel:v1:<task-id> 已被 owner 清除；再次取消 409
```

- 行为：`CancellationStore` 以 `agent_task.id` 为键写 Redis 标记（TTL 默认 1h）；视频 job 通过 `video_task.agent_task_id` 映射。owner 的 `_watch_cancel` 每 `STONE_CANCELLATION_POLL_SECONDS`（默认 0.5s）读取，命中后清除并取消本地 producer/ffmpeg；终态由 owner 现有 `CancelledError` 分支写入，保持 lease fencing。端点写信号后最多等待 `STONE_CANCELLATION_WAIT_SECONDS`（默认 2s）。
- 生成取消：`POST /api/v1/tasks/{task_id}/cancel` 仅接受 `research`/`copywriting`；Web 在“已停止接收”后显示“取消后台生成”，failed+`result.error=cancelled` 收敛为已取消状态。
- 边界：依赖 Redis（不可用时端点 503，任务继续运行）；协作式延迟 = poll 间隔 + owner 存活；终态仍为 `failed`；aggregate 取消 UI 未做；不可取消的同步阻塞段仍可能延迟退出。mock LLM 通常瞬间完成，真实双 worker 生成取消冒烟不做硬性要求，由集成测试覆盖。

### 2.37 Prometheus 指标与多 worker 压测（v1.34）

> 前置：真实 PostgreSQL/Redis；两个本机 uvicorn 进程（9560/9561）共享同一 DB/Redis，`STONE_INSTANCE_ID` 必须不同，指标保持开启。mock LLM 的 `STONE_LLM_MOCK_DELAY_SECONDS` 需明显大于取消延迟，否则取消会全部命中终态；每用户槽位上限需 ≥ 压测并发。

```bash
# 1. 单测 + 集成（指标渲染/端点/重复 create_app/DB 池、槽位/租约/回收/取消计数）
cd backend
uv run pytest tests/unit/test_metrics.py tests/unit/test_slots.py \
  tests/integration/test_task_leases.py tests/integration/test_reconcile_lock.py \
  tests/integration/test_generation_cancel.py tests/integration/test_video_cancel.py -q
# 预期：33 passed

# 2. 启动两个实例（真实 DB/Redis；mock LLM 慢 token；检索/搜索关闭）
cd backend
STONE_LLM_PROVIDER=mock STONE_LLM_MOCK_DELAY_SECONDS=0.1 \
STONE_GENERATION_MAX_CONCURRENT=8 STONE_RATE_LIMIT_AUTH_PER_MIN=600 \
STONE_SEARCH_PROVIDER=none STONE_EMBEDDING_PROVIDER=hash STONE_EMBEDDING_DIMENSION=512 \
STONE_RETRIEVAL_ENABLED=false \
STONE_TASK_LEASE_HEARTBEAT_SECONDS=5 STONE_TASK_LEASE_TTL_SECONDS=30 \
STONE_SLOT_LEASE_HEARTBEAT_SECONDS=5 STONE_SLOT_LEASE_TTL_SECONDS=30 \
STONE_TASK_RECONCILE_INTERVAL_SECONDS=10 STONE_INSTANCE_ID=load-a \
  uv run uvicorn app.main:app --port 9560 --workers 1 &
STONE_LLM_PROVIDER=mock STONE_LLM_MOCK_DELAY_SECONDS=0.1 \
STONE_GENERATION_MAX_CONCURRENT=8 STONE_RATE_LIMIT_AUTH_PER_MIN=600 \
STONE_SEARCH_PROVIDER=none STONE_EMBEDDING_PROVIDER=hash STONE_EMBEDDING_DIMENSION=512 \
STONE_RETRIEVAL_ENABLED=false \
STONE_TASK_LEASE_HEARTBEAT_SECONDS=5 STONE_TASK_LEASE_TTL_SECONDS=30 \
STONE_SLOT_LEASE_HEARTBEAT_SECONDS=5 STONE_SLOT_LEASE_TTL_SECONDS=30 \
STONE_TASK_RECONCILE_INTERVAL_SECONDS=10 STONE_INSTANCE_ID=load-b \
  uv run uvicorn app.main:app --port 9561 --workers 1 &
# 预期：两侧 /ready 均 200；/metrics 含 stone_app_info{instance="load-a|load-b"}

# 3. 压测（24 任务、6 并发、25% 跨实例取消）
cd backend
uv run python -m scripts.loadtest_multiworker \
  --base-urls http://127.0.0.1:9560,http://127.0.0.1:9561 \
  --username <user> --password <pass> \
  --tasks 24 --concurrency 6 --cancel-ratio 0.25 --cancel-delay-seconds 0.2
# 预期：verdict OK；counts completed 18 / cancelled 6；cancels confirmed 6；
#       两侧 final_slots generation=0、lease_lost 为空、cancel_observed 各 3；
#       wall≈3.8s、p50≈1s；slot_acquire acquired 各 12；lease_renewed 有增量
# 可选：--json 输出机器可读摘要；--scrape-interval 0.2 提高 DB 池采样密度

# 4. 回收演练（压测运行中 kill 一个实例）
#    另开终端：kill 9560 的 uvicorn，然后重新以 --allow-unreachable 跑一次；
#    约 lease TTL(30s)+回收间隔(10s) 后，9561 的 /metrics 出现
#    stone_task_reconcile_recovered_total{kind="generation"} > 0，
#    对应 agent_task.status=failed、result.error=lease_expired（DB 核对）。
```

- 指标范围：租约续期/心跳失败/`LeaseLost`、回收 cycle/耗时/恢复行数、槽位活跃/获取请求结果/续租失败、取消请求/终态/跨 worker 消费/等待耗时、DB 池状态、实例标识；全部 `stone_` 前缀。
- 端点：`GET /metrics` 与 `/health` 一样不鉴权、`include_in_schema=False`（不进 OpenAPI/前端契约）；`STONE_METRICS_ENABLED=false` 时 404。
- 边界：指标为**进程内**，部署须一端口一 uvicorn 进程并逐实例抓取；`uvicorn --workers N` 共享端口时抓取会随机命中不同 worker，计数器抖动，不支持聚合。压测依赖同一套 JWT 密钥、共享 DB/Redis、唯一 `STONE_INSTANCE_ID`；脚本不负责启动/杀 worker。`STONE_LLM_MOCK_DELAY_SECONDS` 仅用于 mock provider 的节奏控制（默认 0）。

### 2.38 P1 可靠性指标与实例冲突检测（v1.35）

> 前置：同 §2.37 的真实 PostgreSQL/Redis。实例 guard 默认开启（`STONE_INSTANCE_GUARD_ENABLED=true`，TTL 60s、interval 20s）；测试 fixture 已关闭，避免单测写真实 Redis。

```bash
# 1. 单测 + 集成（心跳耗时/最后成功、回收 reason/失败计数、shutdown 指标、实例 guard）
cd backend
uv run pytest tests/unit/test_metrics.py tests/unit/test_instance_guard.py \
  tests/unit/test_shutdown.py tests/unit/test_slots.py tests/unit/test_lease.py \
  tests/integration/test_task_leases.py tests/integration/test_reconcile_lock.py -q
# 预期：全部通过（NATS 未配置时另有 4 skipped 不属于本组）

# 2. 启动两个不同实例 ID 的 worker（真实 DB/Redis，mock LLM，guard interval 缩短便于观察）
cd backend
STONE_INSTANCE_ID=guard-a STONE_INSTANCE_GUARD_INTERVAL_SECONDS=5 \
STONE_LLM_PROVIDER=mock STONE_SEARCH_PROVIDER=none \
STONE_EMBEDDING_PROVIDER=hash STONE_EMBEDDING_DIMENSION=512 \
  uv run uvicorn app.main:app --port 9560 --workers 1 &
STONE_INSTANCE_ID=guard-b STONE_INSTANCE_GUARD_INTERVAL_SECONDS=5 \
STONE_LLM_PROVIDER=mock STONE_SEARCH_PROVIDER=none \
STONE_EMBEDDING_PROVIDER=hash STONE_EMBEDDING_DIMENSION=512 \
  uv run uvicorn app.main:app --port 9561 --workers 1 &
# 预期：两侧 stone_instance_same_id_count 1，无 duplicate/guard_failures 增量；
#       stone_task_lease_heartbeat_duration_seconds_count 随心跳增长，
#       last_success_timestamp_seconds 接近当前时间；无任务时 slot 心跳只增长 duration，last_success 为 0。

# 3. 冲突检测：kill 9561，用与 9560 相同的 ID 重启
#    两侧 /metrics 预期：
#    stone_instance_same_id_count 2
#    stone_instance_duplicate_id_total > 0
#    日志出现 "STONE_INSTANCE_ID 'guard-a' is shared by 2 live processes"
#    再 kill 并以唯一 ID 重启；硬 kill 的旧成员保留至 TTL(60s)，到期后 9560 恢复 same_id_count 1

# 4. 回收原因：复用 §2.37 第 4 步的 kill 演练，9561 的 /metrics 预期出现
#    stone_task_reconcile_recovered_total{kind="generation",reason="lease_expired"} > 0；
#    NULL 租约（旧版本/无主）路径由集成测试断言 reason="server_restarted"。

# 5. shutdown 指标只在单测断言（进程退出后监听已停，无法再 scrape）：
#    stone_shutdown_duration_seconds_count{component} / phases_timed_out_total / abandoned_tasks_total 有预期增量。
```

- 指标范围：新增 `stone_task_lease_heartbeat_duration_seconds` / `_last_success_timestamp_seconds`、`stone_slot_heartbeat_duration_seconds` / `_last_success_timestamp_seconds`、`stone_task_reconcile_recovered_total{kind,reason}`、`stone_task_reconcile_failures_total{kind}`、`stone_shutdown_duration_seconds{component}` / `_phases_timed_out_total` / `_abandoned_tasks_total`、`stone_instance_same_id_count` / `_duplicate_id_total` / `_guard_failures_total`。
- 边界：实例 guard **只检测不阻止启动**；同 ID 快速重启在 TTL 内可能误报；Redis 不可用时只计数不阻塞。`reason=server_restarted` 表示租约列为 NULL（旧版本/无主），`lease_expired` 表示租约超时。shutdown 指标为事后/测试用途。

### 2.39 P2 可观测指标（v1.36）

> 前置：真实 PostgreSQL/Redis；mock LLM/search 足以触发网关、深研、缓存指标。NATS 指标需要 `nats-server` 或 docker；本机两者都没有时，真实 NATS 冒烟按跳过记录，靠 fake 单测覆盖。

```bash
# 1. 单测 + 集成（指标族、限流、熔断 gauge/fail-open、SSE 活跃数、NATS、深研、缓存、网关/聚合）
cd backend
uv run pytest tests/unit/test_metrics.py tests/unit/test_rate_limit.py \
  tests/unit/test_gateway_breaker.py tests/unit/test_redis_breaker.py \
  tests/unit/test_nats_event_bus.py tests/unit/test_event_subjects.py \
  tests/unit/test_research_graph.py tests/unit/test_search_tool.py tests/unit/test_sse.py \
  tests/integration/test_gateway_dispatch.py tests/integration/test_gateway_aggregate.py \
  tests/integration/test_generation.py tests/integration/test_search_cache.py -q
# 预期：全部通过（NATS 集成 4 个用例在未设置 STONE_TEST_NATS_URL 时 skip）

# 2. 启动两个实例（真实 DB/Redis + mock LLM/search）
cd backend
STONE_INSTANCE_ID=p2-a STONE_LLM_PROVIDER=mock STONE_LLM_MOCK_DELAY_SECONDS=0.1 \
STONE_SEARCH_PROVIDER=mock STONE_EMBEDDING_PROVIDER=hash STONE_EMBEDDING_DIMENSION=512 \
  uv run uvicorn app.main:app --port 9560 --workers 1 &
STONE_INSTANCE_ID=p2-b STONE_LLM_PROVIDER=mock STONE_LLM_MOCK_DELAY_SECONDS=0.1 \
STONE_SEARCH_PROVIDER=mock STONE_EMBEDDING_PROVIDER=hash STONE_EMBEDDING_DIMENSION=512 \
  uv run uvicorn app.main:app --port 9561 --workers 1 &

# 3. 网关 stream / deep / aggregate（带 Bearer token）；同主题 research 连跑两次
#    预期：/metrics 出现
#    stone_gateway_requests_total{intent="research",layer="explicit",mode="stream",result="ok"}
#    stone_gateway_request_duration_seconds_count{intent="research",mode="stream"}
#    stone_gateway_stream_terminal_total{intent="research",result="completed"}
#    stone_gateway_requests_total{intent="aggregate",layer="aggregate",mode="aggregate",result="ok"}
#    stone_sse_active_connections{kind="gateway"} 为 0
#    第二次同主题：stone_search_cache_requests_total{result="hit"} 增量，
#    stone_search_upstream_requests_total{result="ok"} 不再增量
#    deep：stone_research_deep_runs_total{result="ok|degraded"}、
#    duration_count、rounds_count、queries_total{phase="plan"} 有样本

# 4. 熔断：向 Redis 写入 OPEN 状态后 dispatch
#    redis-cli HSET gateway:breaker:v1:research state open failures 5 opened_at <redis_now> \
#      probes_remaining 0 probe_expires_at 0
#    预期：503 service_unavailable；stone_gateway_breaker_state{intent="research"}=2；
#    breaker_rejected_total +1；requests_total{result="error"} +1
#    验证后 DEL gateway:breaker:v1:research

# 5. 限流：STONE_RATE_LIMIT_LOGIN_PER_MIN=1 连续登录两次
#    预期：第二次 429；stone_rate_limit_rejected_total{scope="login"} +1

# 6. NATS（可选）：本机有 nats-server 时用 STONE_EVENT_BUS_BACKEND=nats 启动，
#    发布事件后检查 stone_event_publish_total{domain="research",result="published"} 与
#    stone_event_consume_total{domain="research",result="success"}；无 NATS 则明确跳过。
```

- 指标范围：网关请求/路由层级/响应建立耗时、流终态/流时长、熔断状态/拒绝/fail-open、限流拒绝、SSE 活跃连接、NATS 发布/消费/重投/fetch/ack/metadata、深研结果/耗时/轮数/查询数、搜索缓存命中/错误/上游调用。
- 边界：请求耗时不含流消费；流时长/终态只覆盖经 `_monitor` 的网关流（含 aggregate 子流与 async drain），不含 aggregate 合并流本身；熔断 state 是本进程最近观测值；NATS 发布成功只代表 PubAck，超时可能已送达；缓存里的 empty/degraded 结果也算 hit。
- 行为修复：NATS fetch 短暂失败不再让消费者永久退出；metadata 读取失败不再直接 term。

### 2.40 全量 HTTP 与鉴权指标（v1.37）

> 前置：真实 PostgreSQL/Redis；mock LLM/search 即可。核心验证点是路由模板标签（不能出现 UUID/原始路径）、鉴权结果分支、API Key 缓存命中/未命中与撤销。

```bash
# 1. 单测 + 集成
cd backend
uv run pytest tests/unit/test_http_metrics.py tests/unit/test_metrics.py \
  tests/integration/test_auth_metrics.py tests/integration/test_cors.py -q
# 预期：全部通过（HTTP 中间件 7 个、鉴权/缓存 9 个、CORS 预检与开关）

# 2. 启动真实服务（真实 DB/Redis + mock LLM/search）
cd backend
STONE_INSTANCE_ID=http-metrics-smoke STONE_LLM_PROVIDER=mock STONE_SEARCH_PROVIDER=mock \
STONE_EMBEDDING_PROVIDER=hash STONE_EMBEDDING_DIMENSION=512 \
  uv run uvicorn app.main:app --port 9560 --workers 1 &

# 3. 登录取 token；分别请求 /api/v1/auth/me
#    - Bearer token -> 200
#    - 无凭据 -> 401
#    - Bearer not-a-jwt -> 401
#    - X-API-Key（同一把 key 连续两次）-> 200, 200
#    - 撤销该 key 后再用 -> 401 api_key_revoked
#    - GET /api/v1/no-such-route -> 404
#    - OPTIONS /api/v1/auth/me + Origin/Allow-Method -> 200（CORS 预检）

# 4. GET /metrics 检查
#    stone_http_requests_total{method="GET",route="/api/v1/auth/me",status="200"|"401"}
#    stone_http_requests_total{method="GET",route="unmatched",status="404"}
#    stone_http_requests_total{method="OPTIONS",route="unmatched",status="200"}
#    stone_http_requests_total{method="GET",route="/metrics",status="200"}（抓取自身也计数）
#    stone_http_request_duration_seconds_count{method="GET",route="/api/v1/auth/me"}
#    stone_auth_attempts_total{method="jwt",result="ok"}
#    stone_auth_attempts_total{method="none",result="missing"}
#    stone_auth_attempts_total{method="jwt",result="invalid_token"}
#    stone_auth_attempts_total{method="api_key",result="ok"}
#    stone_auth_attempts_total{method="api_key",result="api_key_revoked"}
#    stone_auth_api_key_cache_total{result="miss"}（首次 + 撤销后）
#    stone_auth_api_key_cache_total{result="hit"}（第二次）
#    stone_auth_duration_seconds_count{method="jwt"|"api_key"}
#    反向检查：route 标签中不得出现 UUID（8-4-...）或原始 404 路径
```

- 指标范围：所有路由 method/路径模板/状态码/响应建立耗时；JWT/API Key 鉴权结果与耗时；API Key 缓存命中/未命中/过期/损坏。
- 边界：route 永远取路由模板，404/重定向/CORS 预检为 `unmatched`；未知方法归一 `other`；耗时只到 `http.response.start`（SSE 流长度看 `stone_sse_active_connections` / 网关流指标）；响应开始后的异常不重复计数，开始前异常记一次 500；被取消请求不记录；`max_body_size` 的 413 不计入；`/metrics` 自身会形成抓取基线；`STONE_METRICS_ENABLED=false` 跳过中间件但函数级 counter 仍记录。
- 鉴权语义：`result="ok"` 只表示凭据有效（scope 拒绝看 HTTP 403）；无凭据记 `none/missing` 且无耗时；`/internal/auth/introspect` 每次产生 2 个样本（service token + 被查 token）；登录/刷新不在鉴权指标内（审计 + HTTP 指标覆盖）；缓存命中率用 PromQL 由 counter 派生。
- 行为修复：非对象 JSON 缓存（`null`、`[1]`）不再 500，删除后回退 DB 并记 `corrupt`，不记 `miss`。

### 2.41 Prometheus 告警规则与结构校验（v1.38）

> 前置：无需 Prometheus/Alertmanager/Docker；本机无 promtool，规则测试是主要门禁。规则改动后必须跑。

```bash
# 1. 规则与抓取示例的结构校验（严格 YAML、指标/标签/枚举/函数/类型、配置一致性）
cd backend
uv run pytest tests/unit/test_prometheus_rules.py tests/unit/test_metrics.py -q
# 预期：12 个用例通过（规则 5 + 指标族 7）

# 2. 规则清单抽查
grep -n "alert:" ../infra/prometheus/rules/stone-alerts.yml | wc -l   # 预期 26
grep -n "StoneTaskLeaseHeartbeatStale\|StoneInstanceDuplicateId\|StoneEventConsumeTerminated" \
  ../infra/prometheus/rules/stone-alerts.yml

# 3. 抓取示例自检
grep -n "job_name: stone-agent\|metrics_path: /metrics\|rule_files" ../infra/prometheus/prometheus.example.yml

# 4. 有 promtool 时（本机没有则明确跳过）
# promtool check rules infra/prometheus/rules/stone-alerts.yml
# promtool check config infra/prometheus/prometheus.example.yml
```

- 覆盖范围：进程可达（`up`）、HTTP 5xx/延迟、DB 池 overflow、网关错误/熔断/流截断、鉴权失败/缓存损坏、搜索上游/深研回退、NATS 发布/消费/丢弃、回收/租约/心跳/实例冲突。
- 校验边界：测试只保证结构、指标/标签/枚举/类型与抓取配置自洽，不校验完整 PromQL 语法与阈值质量；部署环境应补 `promtool check rules/config`，重要规则后续用 `promtool test rules`。
- 部署边界：本轮**不启动 Prometheus/Alertmanager**，无通知路由；Prometheus 端口 9570 已预留，Alertmanager 需先登记端口。
- 无序列语义：NATS/搜索/深研/维护/实例 guard 关闭时对应规则没有序列，表示“不适用”，不是健康。

### 2.42 Redis 主从故障演练（v1.39）

> 前置：本轮为**演练与文档**，无产品代码/迁移/路由/配置变更。完整拓扑、命令、时间线与证据见 `docs/Redis故障演练.md`；不要对开发 Redis 6379 执行关闭/提升。

```bash
# 1. 隔离实例（仅演练时启动，结束后全部停止；端口见 docs/端口分配.md 临时行）
#    9575 master、9574 replica、app A 9560→9575、app B 9576→9574
#    确认副本 role:slave / master_link_status:up，副本写入返回 READONLY
redis-cli -p 9575 PING
redis-cli -p 9574 INFO replication | grep -E "role|master_link_status"
redis-cli -p 9574 SET drill:probe x        # 预期 READONLY

# 2. 故障前复制校验（示例键族）
redis-cli -p 9574 XLEN "task:stream:v1:{task_id}"
redis-cli -p 9574 ZRANGE "gen:slots:v2:{user_id}" 0 -1 WITHSCORES
redis-cli -p 9574 HGETALL "gateway:breaker:v1:query"
redis-cli -p 9574 GET "rt:{sha256}"
redis-cli -p 9574 DBSIZE

# 3. 主节点故障（记录 T0）
redis-cli -p 9575 SHUTDOWN NOSAVE
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:9560/health   # 200
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:9560/ready    # 503，仅 redis=false
curl -s -o /dev/null -w '%{http_code}\n' -H "Authorization: Bearer $TOKEN" \
  http://127.0.0.1:9560/api/v1/auth/me                                  # 500（F1）
# service token: /auth/me 200（zero UUID + admin:*，F5）；gateway dispatch 403

# 4. 提升与恢复（记录 T1/T2/T3）
redis-cli -p 9574 REPLICAOF NO ONE
redis-cli -p 9574 SET drill:write_probe ok
# 启动 app B（9576→9574）；/ready 200、登录 200；refresh/API Key/熔断/槽位/取消回归

# 5. 硬杀 owner 与回收（记录 T4/T5）
netstat -ano | grep ':9560' | grep LISTENING
taskkill //F //T //PID <PID>
curl -N -H "Authorization: Bearer $TOKEN_B" \
  "http://127.0.0.1:9576/api/v1/stream/{task_id}?after=0-0"
# 预期：回放已持久化帧 → ping → `event: error` `{"code":"lease_expired"}`
# 指标：stone_task_reconcile_recovered_total{kind="generation",reason="lease_expired"} +1

# 6. 清理与回归
# TaskStop app B；redis-cli -p 9574 SHUTDOWN NOSAVE；确认 9560/9574/9575/9576 无监听
redis-cli -p 6379 PING        # PONG；DBSIZE 与演练前一致（本次 93）
# 撤销演练 API Key；保留 audit_log 行
```

- 必须记录：T0/T1/T2/T3/T4/T5、durable/at-risk 标记保留数、promoted offset、`/ready` 检查、A 的 500/503 路由、live SSE 有无 `id:`、回放错误帧、回收指标。
- 已知预期（**v1.39 修复前基线**；v1.40 后见 §2.43）：F1 限流全站 500、F6 非原子限流键永久 429、F5 service token 被用户路由接受。v1.40 已修复 F1/F2/F5/F6；重跑历史演练时以 §2.43 的新预期为准，并保留旧结果作为对照。
- 不得把本机 loopback 的 0 丢失写成生产 RPO；必须注明无 Cluster/Sentinel、无网络分区、无 AOF、手动提升、需重启改 URL。
- 演练后跑全仓质量门，确认文档变更未影响代码：

```bash
cd backend
uv run pytest -q
uv run ruff check app tests
uv run ruff format --check app tests
uv run mypy app
uv run lint-imports
uv run alembic check
uv run pytest tests/contract/test_openapi_snapshot.py -q
```

### 2.43 限流降级与 service token 隔离（v1.40）

> 前置：需 Redis 7.0+（`EXPIRE NX`）。真实冒烟使用隔离 Redis（如 9577），**不要关闭开发 Redis 6379**。

```bash
# 1. 聚焦门
cd backend
uv run pytest tests/unit/test_rate_limit.py tests/unit/test_metrics.py \
  tests/unit/test_prometheus_rules.py tests/integration/test_rate_limit_degraded.py \
  tests/integration/test_auth_flow.py tests/integration/test_auth_metrics.py \
  tests/integration/test_sales_actions.py tests/integration/test_gateway_aggregate.py -q
# 预期：全部通过；限流单测覆盖无 TTL 修复、事务管道、fail-open/closed、超时、取消传播

# 2. 隔离 Redis + app（真实 DB；mock LLM）
#    STONE_REDIS_URL=redis://127.0.0.1:9577/0、STONE_INSTANCE_ID=f1f6-smoke
#    9560 启动后 login、创建 API Key、签发 service token

# 3. 关闭 9577 后逐项验证
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:9560/health    # 200
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:9560/ready     # 503，redis=false
curl -s -H "Authorization: Bearer $JWT" http://127.0.0.1:9560/api/v1/auth/me   # 200
curl -s -X POST http://127.0.0.1:9560/api/v1/auth/login \
  -H 'Content-Type: application/json' -d '{"username":"...","password":"..."}' # 503 rate_limit_unavailable
curl -s -H "X-API-Key: $API_KEY" http://127.0.0.1:9560/api/v1/auth/me          # 200（DB 回退）
curl -s -H "Authorization: Bearer $SERVICE" http://127.0.0.1:9560/api/v1/auth/me # 403 service_principal
curl -s -X POST -H "Authorization: Bearer $SERVICE" -H 'Content-Type: application/json' \
  -d '{"input":"hi"}' http://127.0.0.1:9560/api/v1/gateway/route                # 403
curl -s -X POST -H "Authorization: Bearer $SERVICE" -H 'Content-Type: application/json' \
  -d "{\"token\":\"$JWT\"}" http://127.0.0.1:9560/internal/auth/introspect      # 200

# 4. 指标
curl -s http://127.0.0.1:9560/metrics | grep -E \
  'stone_rate_limit_fail_open_total|stone_auth_api_key_cache_total{result="error"}'
# 预期：fail_open{scope="auth",op="check"} ≥1；cache error ≥1；login 503 带 Retry-After: 1

# 5. 重启 9577；无 TTL 键修复
redis-cli -p 9577 SET "rl:auth:<user_id>" 1000
curl -s -D - -H "Authorization: Bearer $JWT" http://127.0.0.1:9560/api/v1/auth/me | head
# 预期：429 rate_limited，Retry-After ≈ 60；redis-cli TTL → 60（不再永久 -1）
redis-cli -p 9577 DEL "rl:auth:<user_id>"   # 恢复 200
```

- 边界：F1 只覆盖限流；login/sales_action 仍 503，幂等 guard/刷新令牌/取消信号等 Redis 强依赖路径仍可能失败（见风险文档）。
- 清理：停止 app 与 9577；确认 6379 `PONG`、`DBSIZE` 不变、9560/9577 无监听；撤销冒烟 API Key。

### 2.44 剩余 Redis 强依赖降级（v1.41）

> 前置：Redis 7.0+（`EXPIRE NX`）。真实冒烟使用隔离 Redis 9577，**不要关闭开发 Redis 6379**。

```bash
# 1. 聚焦门
cd backend
uv run pytest tests/unit/test_idempotency.py tests/unit/test_pending_actions.py \
  tests/unit/test_cancellation.py tests/unit/test_slots.py tests/unit/test_task_stream.py \
  tests/unit/test_aggregate_stream_registry.py tests/integration/test_auth_refresh_tokens.py \
  tests/integration/test_redis_degraded.py tests/unit/test_metrics.py \
  tests/unit/test_prometheus_rules.py -q
# 预期：全部通过；覆盖幂等 owner fencing/best-effort、refresh token DB 轮换/复用、槽位/待确认/取消 503、
#       任务流 EXPIRE NX、告警 28 条

# 2. 隔离 Redis + app（真实 DB；mock LLM/search）
#    STONE_REDIS_URL=redis://127.0.0.1:9577/0
#    正常态先登录并保存 cookie，创建带 Idempotency-Key 的名片与 research 任务

# 3. 关闭 9577 后逐项验证
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:9560/health    # 200
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:9560/ready     # 503，redis=false
curl -s -H "Authorization: Bearer $JWT" http://127.0.0.1:9560/api/v1/auth/me   # 200
curl -s -b cookies.txt -X POST http://127.0.0.1:9560/api/v1/auth/refresh       # 200（v1.45 起令牌在 DB，Redis 停机不影响刷新）
curl -s -H "Authorization: Bearer $JWT" -H 'Idempotency-Key: k1' \
  -H 'Content-Type: application/json' -d '{"name":"x"}' \
  http://127.0.0.1:9560/api/v1/agents/sales/cards                              # 503 idempotency_unavailable
curl -s -H "Authorization: Bearer $JWT" -H 'Content-Type: application/json' \
  -d '{"name":"x"}' http://127.0.0.1:9560/api/v1/agents/sales/cards            # 201（无 key 不走 Redis）
curl -s -H "Authorization: Bearer $JWT" -H 'Content-Type: application/json' \
  -d '{"topic":"x","useSearch":false}' http://127.0.0.1:9560/api/v1/agents/research # 503 slot_unavailable
curl -s -X POST -H "Authorization: Bearer $JWT" \
  http://127.0.0.1:9560/api/v1/agents/sales/actions/<pending_id>/confirm       # 503 action_store_unavailable
curl -s -o /dev/null -w '%{http_code}\n' -b cookies.txt -X POST \
  http://127.0.0.1:9560/api/v1/auth/logout                                     # 204 + Set-Cookie 清空

# 4. 指标
curl -s http://127.0.0.1:9560/metrics | grep 'stone_redis_degraded_total'
# 预期：idempotency/acquire、slots/acquire、sales_action/consume 等计数增长；auth 不再有令牌 Redis 操作

# 5. refresh token 已落库（v1.45）：Redis 停机时刷新仍可用
redis-cli -p 9577 SAVE && redis-cli -p 9577 SHUTDOWN NOSAVE
curl -s -b cookies.txt -X POST http://127.0.0.1:9560/api/v1/auth/refresh       # 200
# 重启 9577 后正常 research，检查所有 task:stream:* TTL > 0（v1.41 为 3600）
```

- 边界：access token 撤销仍见风险文档；F8、refresh 端点限流与 F9 已分别在 v1.45/v1.46 解决。
- 清理：停止 app 与 9577；确认 6379 `PONG`、`DBSIZE` 不变、9560/9577 无监听。

### 2.45 编排 step 级 fencing（v1.42）

```bash
# 1. 聚焦门
cd backend
uv run pytest tests/unit/test_orchestration_step_fencing.py \
  tests/integration/test_orchestration_runs.py -q
# 预期：全通过；覆盖 step owner 落库、错误 owner/终态条件更新 0 行、取消竞态不抛错

# 2. 真实服务（真实 DB/Redis + mock LLM + 真实 ffmpeg，imageSource=generate）
cd backend
STONE_LLM_PROVIDER=mock STONE_SEARCH_PROVIDER=none STONE_VIDEO_TTS_PROVIDER=none \
  STONE_INSTANCE_ID=smoke-v142 uv run uvicorn app.main:app --port 9560 --workers 1
# 另开终端：登录 → 建客户名片 → 创建编排（imageSource=generate）→ 轮询 run 到 completed

# 3. 数据库核对（psql 或 asyncpg）
SELECT name,status,owner_id FROM orchestration_step WHERE run_id='<runId>' ORDER BY seq;
# 预期：collect/video 均 completed 且 owner_id=smoke-v142
UPDATE orchestration_step SET progress=77
 WHERE id='<video step id>' AND owner_id='worker-b' AND status IN ('queued','running')
 RETURNING id;
# 预期：0 行（错误 owner 被 fence）
UPDATE orchestration_step SET progress=77
 WHERE id='<video step id>' AND owner_id='smoke-v142' AND status IN ('queued','running')
 RETURNING id;
# 预期：0 行（已终态，迟到进度写被 fence），行仍 completed/100
```

- 边界：编排 run 尚不支持执行级接管，因此没有 step owner 转移；通用 management/data 路由写入未逐个审计。
- 清理：停止 9560；确认 Redis/DB 未受影响。

### 2.46 Prometheus/Alertmanager 本地部署与通知路由（v1.43）

> 无需 Docker；使用官方 Windows amd64 发布包，可在临时目录运行。二进制不入库。

```bash
# 1. 下载解压后先做静态校验
promtool check rules infra/prometheus/rules/stone-alerts.yml
# 预期：SUCCESS: 28 rules found
promtool check config infra/prometheus/prometheus.example.yml
amtool check-config infra/prometheus/alertmanager.example.yml
# 预期：SUCCESS（规则文件、alerting 指向、Webhook receiver/子路由/抑制规则均可解析）

# 2. 启动真实后端（9560，STONE_METRICS_ENABLED 默认开启）后启动：
#    Prometheus 9570，scrape 9560 + 一个故意不可达 target（如 9599）
#    Alertmanager 9573，Webhook receiver 指向本地接收器 9598

# 3. 抓取与规则
curl -s http://127.0.0.1:9570/api/v1/targets | head
# 预期：真实 target up，死 target down
curl -s http://127.0.0.1:9570/api/v1/rules | head
# 预期：四组规则 health=ok，无表达式错误；StoneWorkerDown pending -> firing（for: 2m）
curl -s http://127.0.0.1:9573/api/v2/alerts
# 预期：firing 告警；Webhook 收到 status=firing，
#       含 severity/component/instance/summary/description

# 4. 恢复死 target（任意 200 /metrics）后
# 预期：Alertmanager 收到 status=resolved（send_resolved: true），两端 alerts 清空
```

- 边界：生产通知渠道（邮件/Slack/PagerDuty）、Alertmanager HA/集群、静默与真实抑制演练、Grafana、TLS/反代未验证。
- 清理：停止 9560/9570/9573/9598/9599；确认端口释放。

### 2.47 Redis Sentinel 自动故障转移（v1.44）

> 需要本机 Redis 8.x 二进制（含 `redis-sentinel`）。实验端口 6380-6382 / 26379-26381，**不要动开发 Redis 6379**。Windows 下 Redis 配置文件用相对路径 + 在实验目录启动，避免非 ASCII 路径。

```bash
# 1. 聚焦门
cd backend
uv run pytest tests/unit/test_redis_client.py -q
# 预期：4 passed（直接模式 / Sentinel 模式 / 地址校验 / 解析）

# 2. 启动 1 master + 2 replica + 3 sentinel（quorum 2、down-after 2000ms、failover-timeout 10000ms）
#    master 6380；replica 6381/6382 `replicaof 127.0.0.1 6380`；sentinel 26379-26381
redis-cli -p 6380 info replication | grep connected_slaves          # 2
redis-cli -p 26379 sentinel get-master-addr-by-name stone-master    # 6380
# 三个 Sentinel 都应报告 6380，且互相发现（sentinel sentinels <name>）

# 3. 应用以 Sentinel 模式启动（真实 DB/Redis + mock LLM/search）
cd backend
STONE_REDIS_SENTINEL_URLS=127.0.0.1:26379,127.0.0.1:26380,127.0.0.1:26381 \
STONE_REDIS_SENTINEL_MASTER=stone-master \
STONE_LLM_PROVIDER=mock STONE_SEARCH_PROVIDER=none STONE_VIDEO_TTS_PROVIDER=none \
  uv run uvicorn app.main:app --port 9560 --workers 1
# 预期：/ready 四项全绿；登录、refresh、research 均 200；master dbsize>0 且 replica 同步

# 4. 杀 master 并等待提升
#    taskkill /F <6380 PID>
#    轮询 sentinel get-master-addr-by-name stone-master，直至变为 6381
#    /ready、/auth/me、/auth/refresh、research 全部 200（应用未重启）
#    重启 6380 后 INFO replication：role:slave、master_port:6381、link up

# 5. 清理
#    停止 9560/6380-6382/26379-26381，删除临时数据目录；redis-cli -p 6379 ping 应为 PONG
```

- 语义：故障瞬间在途命令可能失败，应用不做命令级自动重试；多数路径按既有降级返回 503，后续请求自动连到新 master。RPO > 0（异步复制）。
- 边界：跨主机/网络分区、Sentinel 自身故障/脑裂、ACL/TLS、持久化/RPO 未验证；Redis Cluster 未采用（见 `docs/Redis高可用.md`）。

### 2.48 refresh token 落库、token family 与刷新限流（v1.45）

> 前置：迁移 `0012_refresh_tokens` 已应用到 dev/test 库。真实冒烟使用隔离 Redis 9577，**不要关闭开发 Redis 6379**；Windows 下 Redis 配置用相对路径并在实验目录启动。

```bash
# 1. 聚焦门
cd backend
uv run pytest tests/integration/test_auth_refresh_tokens.py tests/unit/test_metrics.py \
  tests/unit/test_prometheus_rules.py -q
# 预期：refresh token 9 个用例全部通过（轮换/family、宽限期 409、宽限外撤销、logout 隔离、
#       改密全撤销、禁用账号、Redis 停机仍刷新、限流、清理保留）

# 2. 迁移与结构
uv run alembic check                      # 无待生成变更
uv run alembic upgrade head               # 0012_refresh_tokens
# 检查 refresh_token 表：jti PK、family_id/expires_at 索引、revoked_reason CHECK

# 3. 启动隔离 app（真实 DB + 9577 Redis；grace=0 便于验证重放）
#    STONE_REDIS_URL=redis://127.0.0.1:9577/0
#    STONE_REFRESH_REUSE_GRACE_SECONDS=0
#    STONE_LLM_PROVIDER=mock STONE_SEARCH_PROVIDER=none

# 4. 登录 -> 轮换 -> 重放
curl -s -c cookies.txt -H 'Content-Type: application/json' \
  -d '{"username":"<user>","password":"<password>"}' \
  http://127.0.0.1:9560/api/v1/auth/login
cp cookies.txt old.txt
curl -s -b cookies.txt -c cookies.txt -X POST http://127.0.0.1:9560/api/v1/auth/refresh   # 200，新 cookie
curl -s -b old.txt -X POST http://127.0.0.1:9560/api/v1/auth/refresh                      # 401 refresh_token_reused
curl -s -b cookies.txt -X POST http://127.0.0.1:9560/api/v1/auth/refresh                  # 401（family 已撤销）
# DB 预期：该 family 两行 revoked_reason='reuse'，旧行 rotated_at/replaced_by 已写入

# 5. 宽限期并发刷新（grace=60 重启后）
#    旧 cookie 立即重放 -> 409 refresh_in_progress + Retry-After: 1
#    最新 cookie 仍可 200

# 6. logout 只撤销当前 family
#    同一账号登录两次（两个 family），带第一个 cookie logout -> 204
#    第一个 refresh 401；第二个 refresh 200

# 7. Redis 停机
#    停止 9577 后：/ready 503（redis=false），/auth/refresh 200，
#    login 503 rate_limit_unavailable；metrics 中
#    stone_rate_limit_fail_open_total{scope="refresh",op="check"} >= 1

# 8. 指标
curl -s http://127.0.0.1:9560/metrics | grep -E 'stone_refresh_token_(rotations|reuse)_total'
# 预期：rotations 随成功轮换增长，reuse=1（对应第 4 步重放）

# 9. 清理
#    停止 9560/9577，删除临时 cookie 与数据目录；redis-cli -p 6379 ping 应为 PONG
```

- 语义：宽限期内的 409 是并发刷新竞态的正常结果，客户端应使用最新 Cookie 重试；宽限外重放视为令牌泄露，整个 family 撤销，必须重新登录。
- 边界：access token 仍不可即时撤销（最长 15 分钟）；无跨设备会话管理 UI；PostgreSQL 复制 RPO 由部署决定。

### 2.49 agent_task 幂等键与数据库兜底（v1.46）

> 验证 Redis 幂等完成标记丢失后，video/orchestration 不会重复创建任务或二次执行。

```bash
# 1. 聚焦门
cd backend
uv run pytest tests/unit/test_idempotency.py tests/integration/test_video_jobs.py \
  tests/integration/test_orchestration_runs.py -q
# 预期：全部通过；覆盖 storage_key 作用域、重复 key 复用原任务、DB 唯一约束拒绝重复插入

# 2. 启动 9560（真实 DB/Redis；mock LLM；video 需要真实 ffmpeg）
#    正常创建一次 video job，带 Idempotency-Key: smoke-idem-1
curl -s -H "Authorization: Bearer $JWT" -H 'Idempotency-Key: smoke-idem-1' \
  -H 'Content-Type: application/json' \
  -d '{"brief":"幂等冒烟","imageMaterialIds":["<image_id>"]}' \
  http://127.0.0.1:9560/api/v1/agents/video/jobs
# 记录返回的 jobId/taskId

# 3. 模拟 Redis 完成标记丢失（使用隔离 Redis 或测试库）
redis-cli -p 6379 DEL "idem:<user_id>:smoke-idem-1"
# 用相同 header 与 payload 重放
# 预期：202，jobId/taskId 与首次完全一致；日志出现 "idempotency record lost; reusing existing video job"

# 4. 数据库核对
#    SELECT id, type, idempotency_key FROM agent_task WHERE user_id='<user_id>';
# 预期：type='video' 仅一行，idempotency_key 为 64 位 hex（sha256）
#    SELECT count(*) FROM video_task WHERE agent_task_id='<task_id>';
# 预期：1

# 5. orchestration 同样验证
#    创建带 Idempotency-Key 的 run，删除 Redis 键后重放
# 预期：runId/taskId 与首次一致；agent_task(type='orchestration') 仅一行

# 6. 清理
#    停止 9560；确认 Redis/DB 未受影响
```

- 语义：数据库键为 `sha256(user_id:route_template:Idempotency-Key)`，跨用户/跨路由不会误判；Redis key 仍是用户级，跨路由复用同一 header 仍会回放首次响应（既有行为）。
- 边界：sales 卡片/计划/记录没有业务唯一键，Redis 记录丢失后仍可能重复创建；本步只覆盖异步任务创建。

### 2.50 service token scope 语义清理（v1.47）

> 验证 service token 不再用 `admin:*` 表示服务身份，同时兼容旧 introspect 消费方。

```bash
# 1. 聚焦门
cd backend
uv run pytest tests/unit/test_tokens.py tests/integration/test_auth_flow.py -q
# 预期：全部通过；service JWT claims scopes=["service:internal"]；
#       introspect 默认 ["service:internal","admin:*"]，关闭开关后仅 ["service:internal"]

# 2. 签发 service token（9560 已启动）
TOKEN=$(uv run python -m scripts.issue_service_token --service-id verify)

# 3. 默认兼容期：introspect 自己
curl -s -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d "{\"token\":\"$TOKEN\"}" http://127.0.0.1:9560/internal/auth/introspect
# 预期：active=true, tokenType=service, scopes=["service:internal","admin:*"]

# 4. 关闭兼容开关后重启 9560（STONE_SERVICE_TOKEN_LEGACY_ADMIN_SCOPE=false）
#    重复第 3 步 -> scopes=["service:internal"]

# 5. 隔离性
curl -s -o /dev/null -w '%{http_code}\n' -H "Authorization: Bearer $TOKEN" \
  http://127.0.0.1:9560/api/v1/auth/me
# 预期：403 insufficient_scope，details.reason=service_principal
curl -s -o /dev/null -w '%{http_code}\n' -H "Authorization: Bearer $TOKEN" \
  -H 'X-User-Id: <user_id>' -H 'X-Tenant-Id: <tenant_id>' \
  'http://127.0.0.1:9560/internal/data/customer_card?limit=1'
# 预期：200（内部路由只校验 token_type=service）

# 6. 清理：停止 9560
```

- 语义：`/internal/**` 不检查 scope，`service:internal` 只是身份标记；用户路由由 `get_principal` 统一拒绝 service token。
- 边界：兼容期默认开启，外部消费方完成迁移后应设 `STONE_SERVICE_TOKEN_LEGACY_ADMIN_SCOPE=false`；下个版本移除该开关与 `admin:*`。

### 2.51 深研回退用户可见标识（v1.48）

> 验证深研超时/异常回退普通搜索时，SSE、任务结果与 Web 都能看到回退原因。

```bash
# 1. 聚焦门
cd backend
uv run pytest tests/integration/test_generation.py -q
# 预期：12 passed；fallback_error/fallback_timeout 用例断言 done.deep_fallback 与任务 result.deepFallback；
#       正常深研断言 done.deep_fallback is null

cd ../apps/web
npm test -- generation-output.test.tsx
# 预期：7 passed（超时/失败提示，正常完成不显示）

# 2. 真实服务触发超时回退（9560，真实 DB/Redis + mock LLM；搜索可不可用）
cd ../backend
STONE_RESEARCH_DEEP_TIMEOUT_SECONDS=0.001 \
STONE_LLM_PROVIDER=mock STONE_SEARCH_PROVIDER=mock \
  uv run uvicorn app.main:app --port 9560 --workers 1

curl -sN -H "Authorization: Bearer $JWT" -H 'Content-Type: application/json' \
  -d '{"topic":"2026 AI Agent 趋势","depth":"deep"}' \
  http://127.0.0.1:9560/api/v1/agents/research
# 预期：SSE 最后一帧 done 含 "deep_fallback":"timeout"；
#       GET /api/v1/tasks/{task_id} 的 result.deepFallback == "timeout"

# 3. 正常深研（恢复默认 timeout，搜索可用）
#    预期：done 中 "deep_fallback":null；Web 不显示回退提示

# 4. Web 冒烟：研究页开启“深度调研”，在结果区确认
#    超时/失败时显示“深度调研超时/失败，本次已回退为普通搜索。”
#    正常完成时不显示该提示

# 5. 清理：停止 9560
```

- 语义：`deep_fallback` 只表示深研图未完成（超时/异常）；搜索降级/空结果仍由 `search_degraded` 表示，两者可同时出现。
- 边界：prepare 阶段进度事件、checkpoint/断点续跑仍未做。

---

### 2.52 TTS 词级时间戳（v1.49）

> 验证 Edge TTS 请求 `WordBoundary`，字幕 cue 使用词级窗口，API/Web 展示词级时间点；无词边界时安全回退。

```bash
cd backend
uv run pytest tests/unit/test_video_tts.py tests/unit/test_video_timing.py -q
# 预期：20 passed；Edge 请求 WordBoundary、元数据 kind=word；词边界 cue 按词窗口切分；
#       句级边界 words 为空、文本不匹配回退 estimated

uv run pytest tests/integration/test_video_jobs.py -q -k "storyboard or tts or word_level"
# 预期：8 passed；Mock TTS 的 words=[]；词级 provider 落库后 words 覆盖完整脚本

cd ../apps/web
npm test -- storyboard-timeline.test.tsx
# 预期：4 passed；有 words 显示“TTS 逐词”与词级时间点数量

# 真实 Edge TTS 冒烟（需外网）：创建带 TTS + 字幕的视频任务
# 预期：GET /api/v1/agents/video/jobs/{id} 的 subtitleTiming.words 非空，
#       words 文本拼接与清理后的脚本一致；Web 时间轴徽标显示“TTS 逐词”
# 2026-12-09 实测（zh-CN-XiaoxiaoNeural）：“第一句话。第二句话。”
#       返回 5 个 WordBoundary（kind=word），words=5，cue 按词窗口对齐
# 真实服务实测（9560，mock LLM + Edge TTS + ffmpeg）：job completed，
#       subtitleTiming.source=tts、words=11，cue 按词窗口切分
```

- 语义：`words` 只在 TTS 边界全部为词级时输出；句级边界（Mock/旧版元数据）保持 `words=[]`，旧任务不受影响。
- 边界：不做外挂 SRT；Edge 文本与脚本不一致（数字/英文被展开）时整体回退 estimated；词级时间点用于 cue 对齐与展示，不做卡拉 OK 逐词高亮。

---

### 2.53 TTS 音色与语速选择（v1.50）

> 验证选项接口、允许列表校验、单任务持久化、Edge 覆盖与 Web 选择器。

```bash
cd backend
uv run pytest tests/unit/test_video_tts.py tests/integration/test_video_jobs.py tests/integration/test_orchestration_runs.py -q -k "tts or options"
# 预期：19 passed；选项接口、音色/语速落库、非法值 400、未开启 TTS 传参 400、
#       Edge 单任务覆盖 voice/rate、Mock 记录、编排透传

curl -s http://127.0.0.1:9560/api/v1/agents/video/tts/options -H "Authorization: Bearer $JWT"
# 预期：200；voices 含 6 个精选音色，rates 含 -20%/-10%/+0%/+10%/+20%，
#       defaultVoice/defaultRate 为服务端配置

curl -s -X POST http://127.0.0.1:9560/api/v1/agents/video/jobs -H "Authorization: Bearer $JWT" \
  -H 'Content-Type: application/json' \
  -d '{"brief":"配音选项冒烟","imageMaterialIds":["<IMAGE_ID>"],"tts":true,"ttsVoice":"zh-CN-YunxiNeural","ttsRate":"+10%"}'
# 预期：202；GET 任务详情与 /tasks/{id} 均保留 ttsVoice/ttsRate；Edge 使用该音色/语速

# 反向：ttsVoice 非允许值或 tts=false 时传参 → 400
#       details.reason=tts_voice_not_supported / tts_rate_not_supported / tts_options_require_tts

cd ../apps/web
npm test -- use-video-job.test.tsx orchestration-submission.test.tsx
# 预期：提交 payload 在 TTS 开启时携带 ttsVoice/ttsRate
npm run lint && npm run typecheck && npm run build
# 预期：全绿；视频页/编排页 TTS 开启后出现音色与语速选择器
```

- 语义：请求未传 `ttsVoice`/`ttsRate` 时使用服务端默认；`video_task` 旧行这两列为 NULL，详情显示“服务端默认”。
- 边界：只支持精选音色与固定语速档位；不做音色试听/克隆、配音素材入库、按语言自动匹配。
- 2026-12-09 实测（9560，mock LLM + Edge TTS + ffmpeg）：options 200；`ttsVoice=zh-CN-YunxiNeural`、`ttsRate=+10%` 任务 completed，详情与任务 input 均保留选项，`subtitleTiming.source=tts`、`words=11`。

---

### 2.54 上传魔数校验与用户存储配额（v1.51）

> 验证按声明 MIME 的文件头校验、空文件拒绝与用户上传总量配额。

```bash
cd backend
uv run pytest tests/unit/test_media.py tests/integration/test_files.py -q
# 预期：29 passed；PNG/JPEG/WebP/GIF、MP3/WAV/M4A、MP4/MOV/WebM、PDF/Office/文本签名匹配；
#       文本伪装图片 400 file_content_mismatch；空文件 400 empty_file；配额超限 413 storage_quota_exceeded

# 真实服务（9560，STONE_UPLOAD_USER_QUOTA_BYTES=1000）：
#   非图片内容 + image/png → 400 file_content_mismatch
#   已有 118789 字节时再传 185 字节 PNG → 413，details.usedBytes/limitBytes/requestedBytes 正确

cd ../apps/web
npm test -- use-video-job.test.tsx
# 预期：错误映射包含“上传空间不足”“文件内容与类型不匹配”“不能上传空文件”
```

- 语义：配额只统计 `source=user_upload` 的素材；0 表示不限制；单文件类型上限仍先于总量配额生效。
- 边界：配额检查与素材行创建不在同一把锁内，并发上传可能短暂超限；没有素材删除入口；魔数为文件头启发式校验，不做深度解析/病毒扫描。
- 本地隔离：`app/__init__.py` 在导入 langchain 前关闭 LangSmith（`LANGCHAIN_TRACING_V2`/`LANGSMITH_TRACING=false`，移除 API Key），pytest 输出不应出现 `api.smith.langchain.com` 连接错误。

---

## 3. Web UI（Next.js）验证清单（每次改前端后必跑）

### 3.1 前置

- 后端已按第 2 部分启动在 `127.0.0.1:9560`，且已执行 `seed_admin`。
- 流式生成可用真实 LLM，也可用 `STONE_LLM_PROVIDER=mock STONE_SEARCH_PROVIDER=none` 做确定性验证。
- 前端：

```bash
cd apps/web
npm ci
cp .env.example .env.local
npm run dev   # http://127.0.0.1:3000
```

> 必须用 `127.0.0.1` 打开，不要用 `localhost`（否则 CORS 与 SameSite 刷新 Cookie 失效）。

### 3.2 质量门

```bash
cd apps/web
npm run lint && npm run typecheck && npm test && npm run build
npm run gen:api && git diff --exit-code lib/api/types.ts
```

预期：lint/typecheck 无错误；Vitest 全通过；build 成功；OpenAPI 生成类型无 diff。

### 3.3 人工链路（逐项对照）

| 步骤 | 操作 | 预期 |
|---|---|---|
| 1 | 打开 `/login`，先输错密码，再用正确账号登录 | 错误提示；正确后进入 `/` 全局 Agent |
| 2 | 刷新页面 | 仍在 `/`，无需重新登录（refresh Cookie 恢复会话） |
| 3 | 全局 Agent 输入“帮我安排下周拜访客户” | 识别为销售 Agent，显示快捷入口 |
| 4 | 输入“写一条朋友圈文案” | 识别为文案 Agent，显示“打开文案 Agent” |
| 5 | 调研页输入主题 → 开始生成 | 逐字流式输出；done 显示“生成完成”与“查看完整结果” |
| 6 | 点击“查看完整结果” | Markdown 正文、引用/来源、主题与时间正常 |
| 7 | 文案页填写 purpose/platforms → 生成 | 流式输出；详情显示平台与引用 |
| 8 | 切换模型后生成 | 请求使用所选模型 alias；未知模型显示 400 文案 |
| 9 | 流式时点击“停止接收” | 显示“后台继续生成”；轮询后出现“查看后台结果”；出现“取消后台生成”按钮 |
| 9.1 | 停止接收后点击“取消后台生成” | toast/状态变为“后台生成已取消”；任务详情 status=failed、result.error=cancelled；重复点击不再出现 |
| 10 | 搜索降级（`STONE_SEARCH_PROVIDER=none`） | done 显示“未使用搜索或搜索无结果” |
| 11 | 新建名片 → 列表 → 详情 → 编辑 | 名片出现；编辑后 version 增加 |
| 12 | 两个标签页同时编辑同一名片并用旧 version 保存 | 409 `version_conflict` 提示刷新后重试 |
| 13 | 从名片详情新建拜访计划 → 拜访列表筛选 → 标记已拜访/取消 | 计划出现；筛选正确；状态更新 |
| 14 | 从名片详情记录拜访 → 记录列表 | 记录出现；页面不提供编辑/删除 |
| 15 | 设置页创建 API Key | 明文只显示一次；列表只显示 prefix |
| 16 | 作废/轮换 API Key；修改密码 | 状态/明文更新；改密后强制登出 |
| 17 | 退出登录，再访问 `/` | 回到 `/login`，受保护页面重定向 |
| 18 | 停后端后刷新页面 | 错误态展示 message 与 trace；重启后重试恢复 |
| 19 | 窄屏（<1024px）打开 | 侧边栏收起，可通过菜单打开导航 |
| 20 | 视频页选择 1–3 张图片 + 可选音频 → 创建 | 逐张上传提示；成功后跳 `/video/{id}`；首图提示“决定分辨率/方向” |
| 21 | 视频详情轮询 | 状态 queued→running→completed，进度条递增；完成后 `<video>` 可播放 |
| 21.1 | 视频 running 时点“取消任务”并确认 | 确认框；成功后 toast“视频任务已取消”，状态变失败并显示“Video task cancelled”；后端 ffmpeg 停止、并发槽释放；终态后不再显示取消按钮 |
| 22 | 检查成片与脚本 | 成片分辨率/方向跟随首图；脚本完整展示且可复制；未开启字幕时画面无字幕 |
| 23 | 返回 `/video` 历史 | 新任务出现在历史列表；状态/时间/缩略图正确；点击回到详情 |
| 24 | 上传非法类型/超大文件 | 前端即时提示；不会发起创建请求 |
| 25 | 视频页点“客户数据生成” | 进入 `/video/orchestrate`；页头/导航标题正确 |
| 26 | 搜索并勾选 1–10 位客户；切自动/手动拜访记录 | 客户 chips 可移除；超过 10 位禁用；手动模式分组展示最近 20 条，超过 50 条禁用 |
| 27 | 不选客户 / 不上传且不选素材图片直接提交 | 前端提示“请至少选择 1 位客户”/“请至少选择或上传 1 张图片”，不发请求 |
| 28 | 正常提交（图 + 可选音频） | 显示上传/创建阶段；成功后跳 `/video/runs/{id}` |
| 29 | 编排详情轮询 | 整体进度递增；步骤 collect=100、video 进行中；完成后可播放/下载，出现“查看子视频任务与脚本” |
| 30 | 查看“数据来源”卡片 | 客户 chips 与拜访摘要来自所选资料；截断时有提示 |
| 31 | 客户名片详情点“生成客户视频” | 跳 `/video/orchestrate?customerCardIds=<id>`，该客户已预选 |
| 32 | 返回 `/video` | 页面下方“编排历史”出现新任务，可点击回到详情 |
| 33 | 在全局 Agent 输入“用客户拜访记录做口播视频” | 识别为“编排引擎”，显示“客户数据生成”入口 |
| 34 | 编排 running 时点“取消任务”并确认 | 确认框；成功后 toast“编排任务已取消”，状态变“已取消”，进度停止；子视频失败 |
| 35 | 取消后再次点击取消 | 不显示取消按钮（已终态）；API 直接调用返回 409 |
| 36 | 编排 failed 时点“重试任务” | toast“已创建重试任务”，跳转新 `/video/runs/{newId}`；旧历史仍为失败 |
| 37 | 自动重试后查看详情 | 状态卡显示“已自动重试 1 次”；完成后可播放 |
| 38 | 编排页点“从素材库选择” | 弹窗显示历史图片网格；已选数量/上限正确；加载更多可用；空库有引导 |
| 39 | 选择 2 张图片 + 1 段音频并确认 | 编排页显示素材缩略图/文件名；总图片数 1–10；再选会受上限限制 |
| 40 | 点“自动选最近 5 张”且不重复选择 | 一键填充最近图片，总数不超过 10；无更多素材时提示 |
| 41 | 仅用素材库图片 + 音频提交 | 不显示上传阶段，直接创建；详情成片正常；再打开弹窗保持已选 |
| 42 | 先选素材库音频再上传本地音频（或反向） | 后选覆盖前选，最终只有一个音频 |
| 43 | 普通视频页点“从素材库选择” | 弹窗显示历史图片网格；已选数量/上限正确；空库有引导；满 10 张时按钮禁用 |
| 44 | 视频页选 2 张库图 + 上传 1 张本地图 | 列表库图在前、首图为库图第一张、计数 3/10、移除正常 |
| 45 | 视频页点“自动选最近 5 张” | 排除已选、总数不超过 10；无更多素材时提示 |
| 46 | 视频页仅用库图（可含库音频）提交 | 不显示“上传图片中…”，直接创建；详情成片正常，首图方向正确 |
| 47 | 视频页先选库音频再选本地音频（或反向） | 后选覆盖，最终只保留一个；移除后回到静音提示 |
| 48 | 全局页输入“给张三创建一张名片，公司是甲公司” | 识别为销售 Agent 后自动显示“正在解析”；出现待确认预览（姓名/公司） |
| 49 | 点“确认创建” | toast“客户名片已创建”，显示“查看详情”；名片列表出现张三 |
| 50 | 输入“查一下张三” | 直接显示匹配客户列表，链接可进入名片详情；看不到他人数据 |
| 51 | 存在两个同名客户时输入“拜访张三” | 显示候选客户按钮；选择一位后出现待确认预览 |
| 52 | 在预览点“取消” | 显示“已取消该操作”，无新数据；再点确认不可用 |
| 53 | 等待待确认动作过期后确认 / 重复确认 | 提示操作已过期或已执行，不产生重复数据 |
| 54 | 全局页「多 Agent 并行」输入主题，勾选调研 + 文案 → 并行生成 | 两栏同时流式增长；各自状态徽标/任务短 ID 正常；完成后两栏出现“查看结果” |
| 55 | 只勾选 1 项 / 不输入主题 | “至少选择两项”提示；开始按钮禁用；不发请求 |
| 56 | 并行生成中点击“停止接收” | 两栏变“后台继续”，出现“已停止接收”提示与调研/文案历史入口；后台任务最终可在历史看到 |
| 57 | 模拟单路失败（如停掉一个模型/只给单边 scope） | 失败栏显示错误，另一栏继续完成；整体不因单路失败中断 |
| 58 | 全局页输入“调研 AI CRM 趋势并写一条朋友圈文案” | 显示「并行意图」两路徽章与“建议并行”卡片；不自动发请求 |
| 59 | 点击卡片内“并行生成” | 两栏流式增长；完成后各自出现“查看结果”；调研/文案历史出现新记录 |
| 60 | 并行生成中点“停止接收”后重新输入单意图句子 | 提示“已停止接收”与后台继续；单意图结果不显示并行卡片 |
| 61 | 普通视频页勾选「烧录字幕」后提交 | 请求体含 `subtitles:true`；详情“字幕”显示“已开启/已烧录”；成片画面底部出现逐句字幕 |
| 62 | 编排页勾选「烧录字幕」后提交 | 子视频 `subtitles=true`；重试后仍保留；详情同 61 |
| 63 | 不勾选字幕提交（默认） | 请求体 `subtitles:false`；详情“字幕”显示“无”；画面无字幕 |
| 64 | 普通视频页勾选「自动配音（TTS）」后提交 | 请求体 `tts:true`；详情配音显示“TTS”；成片有非静音音轨，时长跟随语音 |
| 65 | 已上传/选择配音音频后查看 TTS 开关 | 开关禁用并提示“已选择配音，TTS 自动关闭”；提交 `tts:false` |
| 66 | 编排页勾选 TTS 后提交并重试 | 子视频 `tts=true`；重试后仍保留；详情同 64 |
| 67 | 普通视频页勾选「AI 分镜」后提交 | 请求体含 `storyboard:true`；详情“分镜”显示“AI 分镜/自动分镜”；右侧出现镜头时间轴与字幕时间轴卡片 |
| 68 | TTS + 字幕 + 分镜同时开启 | 时间轴徽章显示“TTS 精准”；镜头切点与句子起止一致；cue 列表显示起止时间与文本 |
| 69 | 关闭字幕只开分镜（静音） | 成片仍正常；卡片显示“字符估算”；无 ASS 烧录但时间轴可见 |
| 70 | 编排页「画面来源」切到“生成数据卡片” | 图片上传/素材库区域隐藏；已选图片被清空；AI 分镜禁用并提示“数据卡片按均分节奏切换”；音频/TTS/字幕仍可选 |
| 71 | 卡片模式提交（1–10 位客户） | 请求体 `imageSource:"generate"`、`imageMaterialIds:[]`；成功后详情出现“生成数据卡片”卡片清单（封面/客户卡/汇总卡）与竖屏尺寸 |
| 72 | 卡片模式开启 TTS + 字幕 | 成片 1080×1920，三张卡片按语音时长均分切换；字幕在底部、不遮挡右上角页码/日期 |
| 73 | 卡片模式选 10 位客户 | 清单最多 10 张（封面+8 客户卡+汇总），出现“客户较多，仅前几位生成客户卡”提示 |
| 74 | 从子视频详情查看 | 显示“生成数据卡片”徽章、卡片清单与卡片数量；不显示图片素材区 |
| 75 | 同一账号同一调研主题连续生成两次（开启搜索） | 第二次完成后出现“本次搜索结果来自缓存，信息时效以来源页面为准。”；第一次不出现 |
| 76 | 勾掉“使用搜索增强”后生成 | 只出现“本次未使用搜索或搜索无结果…”；不出现缓存提示 |
| 77 | 换另一个账号生成同一主题 | 不出现缓存提示（缓存按 tenant/user 隔离） |

> 视频 Web 页面已实现；成片播放通过带 Bearer 的 Blob URL（`<video src>` 不能直接携带 Authorization）。编排页的客户预选来自 query `?customerCardIds=`，加载完成前显示骨架屏。

---

## 4. 提交前检查清单（每次 commit 前过一遍）

- [ ] 前置：`.env` 指向独立库，密钥文件未入库
- [ ] 服务启动：`/health`、`/ready`（db/redis/storage/event_bus）正常，`/metrics` 可抓取
- [ ] Prometheus 指标与多 worker 压测：`/metrics` 指标族、双实例压测 `verdict OK`、跨实例取消 observed、kill 后回收 `lease_expired`（第 2.37 部分）通过
- [ ] P1 可靠性指标与实例冲突检测：心跳 duration/last_success、回收 `reason` 拆分、shutdown 指标、同 ID 冲突告警与 TTL 恢复（第 2.38 部分）通过
- [ ] P2 可观测指标：网关请求/层级/流终态、熔断 gauge/拒绝/fail-open、限流拒绝、SSE 活跃数、NATS 发布/消费/重投、深研回退/轮数/查询数、搜索缓存与上游（第 2.39 部分）通过
- [ ] 全量 HTTP 与鉴权指标：路由模板/状态码/响应建立耗时、JWT/API Key 结果与耗时、API Key 缓存命中/未命中/撤销（第 2.40 部分）通过
- [ ] Prometheus 告警规则：28 条规则结构与指标/标签/枚举/类型校验、抓取示例一致性（第 2.41/2.46 部分）通过；未部署与阈值评估需明确记录
- [ ] 限流降级与 service token 隔离：无 TTL 键修复、auth fail-open、login/sales_action 503、API Key 缓存 DB 回退、service token 403、内部路由 200（第 2.43 部分）通过
- [ ] 剩余 Redis 强依赖降级：幂等 503/owner fencing、槽位/待确认/取消 503、任务流 EXPIRE NX、`stone_redis_degraded_total` 与 6379 未受影响（第 2.44 部分）通过
- [ ] refresh token 落库与 token family：迁移 0012、轮换/宽限期 409/宽限外撤销 family、logout 隔离、改密全撤销、禁用账号、Redis 停机仍刷新、刷新限流、清理保留（第 2.48 部分）通过
- [ ] agent_task 幂等键与数据库兜底：storage_key 作用域、丢失 Redis 记录后 video/orchestration 复用原任务、DB 唯一约束拒绝重复插入、sales 边界已记录（第 2.49 部分）通过
- [ ] service token scope 语义：claims 为 `service:internal`、introspect 兼容期双 scope/关闭开关、用户路由 403、内部路由 200（第 2.50 部分）通过
- [ ] 深研回退可见标识：SSE `done.deep_fallback`、任务 `result.deepFallback`、Web 超时/失败提示、正常完成不显示（第 2.51 部分）通过
- [ ] TTS 词级时间戳：Edge WordBoundary、words 落库/API、词窗口 cue、句级/不匹配回退、Web 逐词徽标（第 2.52 部分）通过
- [ ] TTS 音色/语速：选项接口、允许列表校验、`tts_voice/tts_rate` 迁移与详情、Edge 单任务覆盖、视频/编排选择器（第 2.53 部分）通过
- [ ] 上传魔数/配额：MIME 文件头、空文件、用户上传总量、413 细节、Web 中文提示（第 2.54 部分）通过
- [ ] 本地测试隔离：LangSmith 强制关闭、无 `api.smith.langchain.com` 上报；pytest + Vitest 全部本地运行
- [ ] Redis 主从故障演练：隔离主从、复制校验、`SHUTDOWN NOSAVE` 失败语义、`REPLICAOF NO ONE` 恢复、硬杀回放与 `lease_expired` 回收、端口清理与 6379 未受影响（第 2.42 部分）通过；F1/F6/F5 已记录
- [ ] 登录 / refresh / 改密 / API Key 生命周期符合预期
- [ ] CLI 销售（名片/行程/记录）全流程通过
- [ ] 调研/文案 SSE：meta/token/done、落库、list/get、错误帧
- [ ] 调研/文案 Web：流式、模型选择、停止接收/后台完成、取消后台生成、历史/详情
- [ ] 网关 LLM/内部检索/任务状态流/Origin/日志脱敏（第 2.9 部分）通过
- [ ] pgvector 扩展/索引、统一检索、历史 RAG 引用与编排检索（第 2.10 部分）通过
- [ ] 网关 Pipeline：stream/async/query/sales/general、video async、scope、熔断（第 2.11 部分）通过
- [ ] 共享熔断：Redis key/状态、双实例共享、探针租约、fail-open（第 2.30 部分）通过
- [ ] 有界 shutdown：总预算、generation 强制取消、任务置 failed、无在途任务快速退出（第 2.31 部分）通过
- [ ] 周期回收互斥：两路 cycle 单执行、pg_locks 持锁/释放、锁异常 fail-open（第 2.32 部分）通过
- [ ] NATS 事件总线：主题映射、双 worker 单消费、离线补投、失败重投、/ready event_bus（第 2.33 部分）通过
- [ ] research 深度调研图：deep SSE 完成/input.depth、两个 400、图异常回退、标准回归（第 2.34 部分）通过
- [ ] aggregate SSE 跨 worker 回放：aggregate_id/帧 id、全量/游标回放、owner 404、断连后跨 worker 续传、Web 自动续传（第 2.35 部分）通过
- [ ] 独立视频/生成任务跨 worker 取消：Redis 信号、owner 终止 ffmpeg/LLM、job/task failed cancelled、槽释放、409/404、Web 取消按钮（第 2.36 部分）通过
- [ ] 视频子 Agent：上传/创建/进度/成片 ffprobe/静音/错误路径/重启 reconciliation（第 2.12 部分）通过
- [ ] 跨 Agent 编排：取数/快照、步骤进度、子视频联动、网关 orchestration、越权/scope、重启 reconciliation（第 2.13 部分）通过
- [ ] 编排可靠性：取消终止 ffmpeg/释放槽、409/404、失败重试新 run、自动重试影像（第 2.14 部分）通过
- [ ] 素材库：`GET /files` 类型筛选/分页/隔离、仅用素材库 ID 创建编排/视频任务与 ffprobe（第 2.15 部分）通过
- [ ] NL 销售执行：plan/confirm/cancel、澄清、过期、重复确认、跨用户 404、审计脱敏（第 2.16 部分）通过
- [ ] 多子流聚合：aggregate 双流、stream_done/stream_error、部分失败、槽位预占、单条审计、断连继续（第 2.17 部分）通过
- [ ] 自动多意图建议：route 多意图/单意图/销售不升级、Web 并行卡片、显式点击与停止（第 2.18 部分）通过
- [ ] aggregate 输入拆分：混合输入 topic/purpose、显式覆盖、不可拆分回退（第 2.19 部分）通过
- [ ] 字幕烧录：普通视频/编排/网关切换、无音频 3s、有音频 10s、关闭保持旧行为（第 2.20 部分）通过
- [ ] TTS 自动配音：Edge 真实语音、TTS+字幕、音频互斥 400、关闭沿用旧行为、编排透传/重试（第 2.21 部分）通过
- [ ] 字幕时间戳/AI 分镜：TTS 句级时间戳、镜头覆盖与图片分配、仅分镜/上传音频/LLM 降级、编排透传/重试（第 2.22 部分）通过
- [ ] 素材语义挑选：空图自动补齐、部分补齐顺序、LLM 回退、空库 400、用户隔离、编排/网关透传（第 2.23 部分）通过
- [ ] Pillow 数据卡片：generate 卡片清单/顺序/截断、1080×1920 成片、TTS+字幕不压页脚、图片互斥 400、字体缺失失败（第 2.24 部分）通过
- [ ] 搜索 Tool/缓存：同用户二次命中、换用户 miss、关闭搜索不写 key、Redis 故障 fail-open、Web 缓存提示（第 2.25 部分）通过
- [ ] 任务租约：迁移 0010、owner/lease/heartbeat、第二实例回收不误杀活跃任务、过期/NULL 任务失败、LeaseLost fencing、崩溃恢复（第 2.26 部分）通过
- [ ] 编排跨 worker 取消：B 取消后 A 终止 ffmpeg、释放 video 槽、run/子视频 failed 且 stage=cancelled（第 2.27 部分）通过
- [ ] 并发槽租约：ZSET 获取/心跳续期/崩溃 TTL 回收、跨 worker 上限与 429 细节、完成/取消后 ZCARD=0（第 2.28 部分）通过
- [ ] SSE token 回放：id 帧、after/Last-Event-ID 游标、跨 worker 回放、非法游标 400、断连后 Web 自动续传不重复（第 2.29 部分）通过
- [ ] 用户隔离、幂等、并发 429、断连继续
- [ ] Web UI 人工链路（第 3 部分）通过
- [ ] 质量门（pytest / ruff / mypy / import-linter / alembic / OpenAPI / 前端 lint+typecheck+test+build+类型 diff）全绿
- [ ] 任一步失败：先修复重跑，通过后再 `git add` + `git commit`
