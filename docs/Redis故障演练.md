# Redis 主从故障演练

> 更新日期：2026-12-08  
> 对应版本：v1.39（P0 收尾：Redis 主从手动故障演练）  
> 基线提交：`92b150c`（v1.38）；本轮只新增/更新文档，**无产品代码、迁移、路由或配置变更**。  
> v1.41 状态更新：本文件保留 v1.39 演练证据，各发现项已追加 v1.40/v1.41 修复状态。

> 相关文档：`docs/风险与已知问题.md` §2.9、`docs/告警规则.md`、`docs/端口分配.md`。

## 1. 范围与结论

本演练验证应用在 **Redis 主从复制 + 手动提升** 下的真实行为，回答四个问题：

1. 关键状态是否复制到副本；
2. 主节点故障时应用如何失败（哪些接口 500/503、哪些 fail-open）；
3. 手动提升副本并重启应用后，功能能否恢复，RTO/RPO 是多少；
4. 演练暴露了哪些必须跟进的正确性/安全问题。

结论摘要：

- **复制有效**：刷新令牌、任务流、并发槽、共享熔断在副本读到；切换后 20/20 持久标记与 200/200 风险标记全部保留，**本机稳态下未观测到数据丢失**。API Key 缓存与限流键在切换后功能正常，但未逐键断言切换前缓存条目的字节一致。
- **应用没有自动切换能力**：没有 Sentinel/Cluster，Redis URL 只在启动时读取；主节点故障后 `/ready` 变 503，普通用户请求在限流/鉴权阶段即 500，必须手动提升副本并重启/重指应用。
- **失败语义分层明显**：`/health`、`/metrics`、service token 内部路由存活；限流、刷新令牌、API Key 缓存读、并发槽、幂等、任务创建等返回 500；熔断、搜索缓存、流写入、实例 guard fail-open。
- **执行与租约在 PostgreSQL**：Redis 全挂期间任务租约心跳继续，任务不会被过早回收；只有进程被硬杀后，另一实例才在租约过期后回收。
- **live SSE 抗 Redis 故障**：故障后 token 仍继续推送给已连接客户端，但新帧没有 `id:`、不进入回放；回放只能看到故障前已持久化的帧，最终由回收后的数据库终态合成 `error: lease_expired`。
- **手动切换 RTO**：B 进程启动到 `/ready` 200 约 **13.6s**；提升副本到业务可登录包含人工步骤，未做自动化连续探测。  
- **硬杀恢复**：硬杀任务 owner 后，另一实例在 **63.2s** 后把任务置 `failed`、`result.error="lease_expired"`；回放连接收到 `lease_expired` 错误帧，回收指标 +1。
- **发现 12 项**，其中 **F1/F6 为 P0 可用性/正确性**，**F5 为 P1 安全**，F2/F7/F8/F9 为 P1 可靠性；本轮按计划**不修产品代码**，跟进项已写入风险文档。

## 2. 拓扑与配置

```text
PostgreSQL(5432) ── app A :9560 ── redis://127.0.0.1:9575/0
                                      │
                              Redis master :9575 ──replicaof──▶ Redis replica :9574
                                                                     │
                                      SHUTDOWN NOSAVE + REPLICAOF NO ONE
                                                                     │
                              app B :9576 ── redis://127.0.0.1:9574/0
```

- 使用隔离端口 **9574/9575/9576**（见 `docs/端口分配.md` 临时行），不触碰开发 Redis `127.0.0.1:6379`；演练前后 6379 均为 `PONG`、`DBSIZE=93`。
- Redis 为 Windows 8.12（Cygwin 构建），无 Docker、无 Sentinel/Cluster、无 AOF/RDB（`save ""`、`appendonly no`）。
- 两个应用实例共用 PostgreSQL；A 使用 `STONE_INSTANCE_ID=drill-a`，B 使用 `drill-b`。
- 缩短租约便于观察：任务与槽位 `TTL=60s`、心跳 `10s`、回收 `10s`；`STONE_GENERATION_MAX_CONCURRENT=1`；关闭启动回收，避免重启即清理。
- mock LLM 每 10s 输出一个 token，research 约 90s；mock search、关闭 retrieval、hash embedding 512。

关键配置：

```conf
# master.conf
port 9575
bind 127.0.0.1
dir D:/tmp/stone-redis-drill/master
save ""
appendonly no
```

```conf
# replica.conf
port 9574
bind 127.0.0.1
dir D:/tmp/stone-redis-drill/replica
save ""
appendonly no
replicaof 127.0.0.1 9575
replica-read-only yes
replica-serve-stale-data yes
```

应用公共环境变量：

```bash
STONE_LLM_PROVIDER=mock
STONE_LLM_MOCK_DELAY_SECONDS=10
STONE_SEARCH_PROVIDER=mock
STONE_RETRIEVAL_ENABLED=false
STONE_EMBEDDING_PROVIDER=hash
STONE_EMBEDDING_DIMENSION=512
STONE_GENERATION_MAX_CONCURRENT=1
STONE_TASK_LEASE_TTL_SECONDS=60
STONE_TASK_LEASE_HEARTBEAT_SECONDS=10
STONE_TASK_RECONCILE_INTERVAL_SECONDS=10
STONE_SLOT_LEASE_TTL_SECONDS=60
STONE_SLOT_HEARTBEAT_SECONDS=10
STONE_RATE_LIMIT_AUTH_PER_MIN=600
STONE_RATE_LIMIT_LOGIN_PER_MIN=60
STONE_GENERATION_RECONCILE_ON_STARTUP=false
STONE_VIDEO_RECONCILE_ON_STARTUP=false
STONE_ORCHESTRATION_RECONCILE_ON_STARTUP=false
```

## 3. 时间线与 RTO/RPO

时间均为 UTC，2026-12-08。

| 标记 | 时间 | 事件 |
|---|---|---|
| T0 | 07:50:21.44 | `SHUTDOWN NOSAVE` 关闭 master 9575 |
| — | 07:50:21.66 | 副本 `master_link_status:down`，`slave_repl_offset=25643` |
| T0b | 08:04:17 | 第二次演练：live SSE 运行中再次关闭 master，验证故障后流行为（不是 T0 的同一主节点） |
| T1 | 07:56:37.52 | `REPLICAOF NO ONE` 提升 9574；`master_repl_offset=25931` |
| T2 | 08:04:36.97 | 应用 B 首次 `/ready` 200（进程 08:04:23.38 启动，**启动→就绪约 13.6s**） |
| T3 | 08:05:00.33 | B 登录 200、`/auth/me` 200（功能可用） |
| T4 | 08:09:39.86 | `taskkill /F /T` 硬杀仍持有任务的 app A |
| T5 | 08:10:43.10 | B 的回收器把孤儿任务置 `failed`（`lease_expired`），**T5−T4=63.2s** |

RTO 说明：

- **进程级 RTO**：B 启动到 `/ready` 200 为 13.6s，可作为“副本已提升、应用已重启”的下界。
- **业务 RTO**：T1→T3 为 8m22s，包含人工提升、启动 B、登录取证等操作，**不是自动化连续探测结果**；生产应结合进程启动、就绪探针与流量切换测量。
- **任务恢复**：硬杀 owner 后 63.2s 回收，符合 `TTL 60s + 回收间隔 10s` 的预期区间（58–75s）。

RPO：

| 类别 | 写入数 | 切换后保留 | 丢失 |
|---|---:|---:|---:|
| `drill:rpo:durable:*`（每批 `WAIT 1 2000`，返回 1） | 20 | 20 | 0 |
| `drill:rpo:atrisk:*`（写入后立即关主，未 WAIT） | 200 | 200 | 0 |
| 复制偏移 | master 24434（标记写入后）→ 副本 T0 25643 → 提升后 25931 | — | 本机未观测到 gap |

说明：

- 本机 loopback 复制几乎无延迟，**不能把 0 丢失当成生产 RPO**；生产应使用 `WAIT`/`min-replicas-to-write` 或 AOF 才能给出可承诺的值。
- 切换后 `DBSIZE` 从 230 变为 227，是 `apikey:*`/流/槽等键的 TTL 到期，不是 RPO 丢失；标记键全部在。
- 本次 Redis 未启用 AOF；`SHUTDOWN NOSAVE` 后旧主节点数据不可恢复，RPO 完全依赖副本已接收的数据。

## 4. 状态矩阵（T0 后，A 仍指向已关闭的 9575）

| 能力/接口 | 结果 | 说明 |
|---|---|---|
| `GET /health` | 200 | 不依赖 Redis |
| `GET /ready` | 503 | `{"db":true,"redis":false,"storage":true,"event_bus":true}` |
| `GET /metrics` | 200 | 进程内指标仍可抓取 |
| 普通 JWT `GET /api/v1/auth/me` | 500 | 每请求限流 `rl:auth` 先失败（F1） |
| API Key `GET /api/v1/auth/me` | 500 | 缓存读抛错，无 DB 回退（F2） |
| `POST /api/v1/auth/login` | 500 | `rl:login` 失败 |
| 用户 JWT `POST /gateway/dispatch` | 500 | 限流先于业务 |
| 新建 research | 500 | 同上 |
| service JWT `GET /auth/me` | 200 | 返回 zero UUID、`role=service`、`scopes=["admin:*"]`（F5） |
| service JWT `GET /internal/data/agent_task/{id}` | 200 | 需 `X-User-Id`/`X-Tenant-Id`；返回数据库中的任务 |
| service JWT `POST /gateway/dispatch` | 403 | `Service tokens cannot dispatch` |
| 熔断 `allow()`（直连已死 Redis 的脚本） | 放行 | `allowed=True`，fail-open 计数 +1（F4） |
| 已建立的 research SSE | **继续输出** | 故障后的 token 无 `id:`，`done` 仍送达（F11） |
| Redis 任务流 `XLEN` | 冻结 | 新帧不落流，副本不再增长 |
| 任务租约心跳（PostgreSQL） | 继续成功 | `last_success` 持续推进，任务未被过早回收（F10） |
| 实例 guard | 失败计数增长 | 真实演练中 `stone_instance_guard_failures_total` 达到 16 |
| 槽位心跳 | warning / 失败 | A 日志出现 `slot lease heartbeat failed`、`failed to release generation slot` |

指标证据（A）：

```text
stone_http_requests_total{method="GET",route="/api/v1/auth/me",status="500"} 2.0
stone_http_requests_total{method="POST",route="/api/v1/auth/login",status="500"} 1.0
stone_http_requests_total{method="POST",route="/api/v1/gateway/dispatch",status="500"} 2.0
stone_auth_attempts_total{method="api_key",result="error"} 1.0
stone_instance_guard_failures_total 16.0
stone_task_lease_heartbeat_last_success_timestamp_seconds 1796716565（持续增长）
```

## 5. 复制证据与切换后功能

故障前在副本 9574 校验：

| 键族 | 校验 |
|---|---|
| `task:stream:v1:{task_id}` | `XLEN` master=6、replica=6；`last-generated-id` 一致 |
| `gen:slots:v2:{user_id}` | `ZRANGE ... WITHSCORES` 可读到槽 member 与到期 score |
| `gateway:breaker:v1:{intent}` | `HGETALL` 读到 `state=open/failures=5/opened_at=...` |
| `apikey:{sha256}` | 缓存 TTL 60s；切换前条目未逐字节断言。B 上缓存过期后重新 miss→DB→hit，并在 9574 重建缓存 |
| `rl:*` | 切换后限流正常工作；未逐键断言切换前计数条目 |
| `rt:{sha256}` | 刷新令牌 JSON 与 master 一致，TTL 约 7 天 |
| `DBSIZE` | master=8、replica=8（RPO 标记写入前） |

提升与重启后：

| 场景 | 结果 |
|---|---|
| `REPLICAOF NO ONE` | `OK`，`role:master`，`connected_slaves:0` |
| 副本写探针 | `SET drill:write_probe ok` → `OK` |
| B `/ready` | 200，db/redis/storage/event_bus 全 true |
| B 登录 / `/auth/me` | 200 / 200 |
| 旧 Cookie 刷新 | cookie1 → 200（刷新令牌已复制）；已被消费的旧 cookie2 → 401（不是切换丢失） |
| API Key | 缓存过期后连续两次 `/me` → 200/200（miss→DB→hit） |
| API Key 撤销 | `POST /apikeys/{id}/revoke` → 204；随后 401 `api_key_revoked`，缓存键被删除 |
| 熔断 OPEN | 重新写入当前 `opened_at` → dispatch `query` 503、`Retry-After: 29`；删除后 200 |
| 陈旧槽位 | 人工 `ZADD` 一个 15s 后过期的槽 → research 429 `Too many concurrent generations`（`active=1/limit=1`）；到期后新请求成功 |
| 取消 | 新 research 取消 → 200，终态 `failed`、`result.error="cancelled"`，槽释放，`stone_task_cancel_outcomes_total{outcome="confirmed"}=1` |
| 失败限流键（F6） | `SET rl:auth:{user} 601`（无 TTL）→ 429、`Retry-After: 1`；`DEL` 后恢复 200 |

## 6. 硬杀 owner 与回放（T4–T5）

- T4 前 A 持有运行中的 research 任务，任务流已写入 5 个 token（含 meta 共 6 帧），全部带 Stream ID。
- `netstat` 找到 9560 监听 PID 后 `taskkill /F /T /PID`，SSE 连接立即断开；不使用 `/IM redis-server.exe`。
- B 的 `GET /api/v1/stream/{task_id}?after=0-0`：
  1. 立即回放 meta 与 5 个持久化 token（均带 `id:`）；
  2. 任务处于 `running`，连接继续 ping；
  3. 租约过期后 B 的回收器把任务置 `failed`、`result={"error":"lease_expired","message":"Task owner lease expired"}`；
  4. 回放连接输出 `event: error`，`{"code":"lease_expired","message":"Task owner lease expired","retryable":false}`。
- 指标：`stone_task_reconcile_recovered_total{kind="generation",reason="lease_expired"} 1.0`；`stone_task_lease_lost_total` 无增长；B 的回收循环 `stone_task_reconcile_cycles_total{result="executed"}` 持续推进。

## 7. 发现（F1–F12）

### F1（P0，可用性）限流是强制 Redis I/O，全挂时普通用户全 500

普通用户每个请求都走 `rl:auth`（登录走 `rl:login`），`check_rate_limit` 未捕获 Redis 异常。Redis 全挂时，`/auth/me`、登录、dispatch、research 创建、取消等都在业务逻辑前返回 500；只有 `/health`、`/metrics`、service token 内部路由存活。  
**影响**：Redis 故障被放大为整个用户面不可用。  
**建议**：评估限流 fail-open（记录降级指标）或本地令牌桶兜底；至少把 Redis 连接错误映射为明确 503，而不是通用 500。

**v1.40 状态（部分修复）**：`rl:auth` 在 Redis 异常/超时时 fail-open 并记录 `stone_rate_limit_fail_open_total{scope="auth",op="check"}`；JWT 读接口恢复 200。`rl:login` 与 `rl:sales_action` 改为 503 `rate_limit_unavailable`（`details.retryable=true`、`Retry-After: 1`），不再 500。login/sales_action 仍依赖其他 Redis 写入，本轮不恢复其可用性；幂等 guard、刷新令牌、取消信号等强依赖路径仍可能失败。

### F2（P1）API Key 缓存读错误没有 DB 回退

缓存未命中会查数据库，但 `GET apikey:*` 本身抛错时直接 500；Redis 故障期间 API Key 用户不可用。  
**建议**：捕获缓存读错误并回退数据库（与缓存损坏分支一致），记录 `cache=error`。

**v1.40 状态（已修复）**：缓存读失败记 `stone_auth_api_key_cache_total{result="error"}` 并回退 DB；过期/损坏分支的 delete、`apikey:lu:*` 标记与最终缓存写均 best-effort（0.5s 上限），不再让成功鉴权 500。写失败只 warning，不改变鉴权结果。

### F3（P1）取消端点 503 分支在全挂时不可达

取消流程中 Redis 不可用本应返回 503，但限流先失败，实际返回 500；该分支只适用于“部分 Redis 故障/限流键可用”的场景。  
**本轮未单独执行**，由代码路径与 F1 推断；建议在限流 fail-open 后再验证。

### F4（观测）熔断 fail-open 只能脚本/单测验证

全挂时请求到不了熔断器；直连已死 9575 的 `RedisCircuitBreaker.allow()` 返回 `allowed=True`，`stone_gateway_breaker_fail_open_total{op="allow"}` 在该进程内 +1。应用进程的 `/metrics` 不包含脚本进程的计数。  
**建议**：端到端故障注入时，用仍能通过限流的路径（如 service token + 内部路由，若未来允许）或降低限流依赖后验证。

### F5（P1，安全）service JWT 被用户路由接受

`get_principal` 接受 `token_type=service`，`/api/v1/auth/me` 返回：

```json
{"id":"00000000-0000-0000-0000-000000000000","username":"","role":"service","scopes":["admin:*"]}
```

`admin:*` 会满足所有 scope 检查；gateway dispatch 明确拒绝 service token（403 `service_principal`），但其他用户向路由未必拒绝。内部 data 路由还需 `X-User-Id`/`X-Tenant-Id`，但这只是上下文，不是身份隔离。  
**建议**：在通用用户路由依赖中显式拒绝 `token_type=service`，或为 service 主体建立独立依赖；不要用 `admin:*` 表示服务身份。

**v1.40 状态（用户路由已修复）**：`get_principal` 在验签后、限流前中央拒绝 service JWT，返回 403 `{code:"insufficient_scope", details:{"reason":"service_principal"}}`；video/orchestration/sales-actions/pipeline 中不可达的重复检查已删除。`/internal/**` 继续使用 `require_service_jwt`，内部 introspect/data/retrieval 不受影响。service principal 仍保留 `admin:*`，scope 语义清理列为后续项。

**v1.47 状态（scope 语义已清理）**：service JWT claims 改为 `scopes=["service:internal"]`；introspect 兼容期默认返回 `["service:internal","admin:*"]`，`STONE_SERVICE_TOKEN_LEGACY_ADMIN_SCOPE=false` 时只返回新 scope。`/internal/**` 仍只校验 `token_type=service`；兼容期结束后移除 `admin:*`。

### F6（P0，正确性）限流 `INCR + EXPIRE` 非原子

`check_rate_limit` 先 `INCR`，仅当返回 1 时 `EXPIRE`。若故障/切换发生在两步之间，会留下**无 TTL 的计数键**，窗口后永久 429。演练用 `SET rl:auth:{user} 601`（TTL=-1）复现：请求 429、`Retry-After: 1`，`DEL` 后恢复。  
**建议**：改 Lua/`SET ... EX` 或 `INCR` 后无条件 `EXPIRE`（带 NX 语义需评估）；为无 TTL 的 `rl:*` 增加巡检/修复。

**v1.40 状态（已修复）**：`check_rate_limit` 用 `MULTI` 管道一次执行 `INCR + EXPIRE NX + TTL`；无 TTL 的旧键在下一次请求被补上 TTL，已有 TTL 不会被延长。真实冒烟：`SET rl:auth:{user} 1000`（TTL=-1）→ 请求 429、`Retry-After: 60`，随后 `TTL=60`；`DEL` 后恢复 200。要求 Redis 7.0+（`EXPIRE NX`）。

### F7（P1）任务流 `XADD + EXPIRE` 非事务

`task:stream` 写入使用 `transaction=False`，`XADD` 与 `EXPIRE` 之间切换可能留下无过期流键，长期占用内存。  
**本轮未触发**；live SSE 故障后新帧直接不落流（fail-open），没有观察到无 TTL 流键。  
**建议**：用 pipeline/Lua 原子化，或依赖 `MAXLEN` 与定期清理。

**v1.41 状态（已修复）**：`TaskStreamStore.append` 改为 `transaction=True`，命令为 `XADD → EXPIRE NX →（refresh_ttl 时）EXPIRE`；首次写入无论是否显式刷新都会获得 TTL，旧的无 TTL 流键在下一次 append 时自愈。aggregate registry 的 `register/mark_terminal` 也改为事务管道。真实冒烟 `task:stream:*` TTL=3600，无 `TTL=-1` 键。

### F8（P1）刷新令牌轮换可能丢失

刷新流程“消费旧 jti + 写新 token”跨多个 Redis 操作；切换落在中间可能导致旧令牌仍可用（重放窗口）或新令牌丢失。  
**本轮未触发**：cookie1 在切换后刷新 200，说明已复制的令牌可用；这不能证明轮换原子性。  
**建议**：评估用 Lua/MULTI 原子轮换，或接受短窗口并在安全文档中说明。

**v1.41 状态（本地已原子化，复制丢写仍残留）**：`refresh` 改为 `WATCH rt:{jti} → 确认存在 → MULTI DEL 旧 + SET 新 + SREM/SADD 索引 + EXPIRE → EXEC`；并发刷新只有一个成功，另一个 401；写新 token 失败时旧 token 不会被删除。真实冒烟：Redis 停机时 refresh 503，重启快照后原 cookie 仍可 refresh 200。Redis 主从异步复制的丢写/旧令牌复活无法由 MULTI 解决，refresh token 仍以 Redis 为权威源。

### F9（P1）幂等完成写入丢失

幂等锁与完成标记都在 Redis；故障窗口内完成写入丢失，30s 锁内重试可能产生重复执行。  
**本轮未触发**；建议把幂等完成与业务终态绑定到数据库唯一约束/事务，Redis 只做加速。

**v1.41 状态（已降级，未接 DB 约束）**：acquire 失败返回 503 `idempotency_unavailable`；complete/abort 改为 best-effort + 超时 + owner fencing，业务已成功不会再被缓存写失败变成 500；损坏状态 409 而非 500。`agent_task.idempotency_key` 唯一约束仍未接线，30s 锁过期后的重复执行风险写入风险文档。

**v1.46 状态（已接线）**：video/orchestration 创建 `agent_task` 时写入 `sha256(user_id:route:Idempotency-Key)`；重复请求先按该键复用已有任务，并发竞态由唯一约束拒绝插入并回查原任务。Redis 完成标记丢失且锁过期后不再重复创建任务或二次执行。sales 写操作仍只依赖 Redis。

**v1.41 其他强依赖**：登录/刷新令牌 Redis 失败统一 503 `auth_unavailable`；logout/改密撤销 best-effort；视频远程取消 503 `cancellation_unavailable`；并发槽 503 `slot_unavailable`；待确认动作 503 `action_store_unavailable`。新增 `stone_redis_degraded_total{component,op}` 与 `StoneRedisDegraded` 告警。

### F10（正向）执行与租约在 PostgreSQL，Redis 丢失不会过早回收

Redis 全挂 6 分钟内，A 的任务心跳 `last_success` 持续增长；B 启动后没有回收 A 的活跃任务（只有硬杀后才回收）。流、槽位、熔断状态在切换前均已复制。

### F11（正向 + 边界）live SSE 抗故障，回放有损

故障后已连接客户端仍收到 token，`done` 也送达；但新帧没有 `id:`、不进入 Stream，回放只能看到故障前 5 个 token，最终由数据库终态合成 `error: lease_expired`。  
**建议**：文档与 Web 明确“故障期间实时可看、刷新后可能缺失”；需要强一致时降低对 Redis 的依赖或切换后重建流。

### F12（行为）陈旧 OPEN 熔断按半开放行

超过 cooldown 的 OPEN 状态在 `allow()` 时转 HALF_OPEN 并放行探针；这是设计行为。本轮只验证了“切换后写入当前 OPEN → 503”，未等待 cooldown 观察半开；由既有单测覆盖。  
**建议**：切换后若上游仍故障，首个探针会失败并重新 OPEN；确认 `probe_lease` 大于最慢流时长。

## 8. 告警 dry-run 预期

按 `infra/prometheus/rules/stone-alerts.yml`，若 Prometheus 在演练期间抓取 A/B，预期：

| 规则 | 预期 |
|---|---|
| `StoneWorkerDown` | 9575 关闭不影响 `/metrics`，**不触发**；若 B 未启动且 A 被杀，A 目标会触发 |
| `StoneHttp5xxRateHigh` / `StoneHttp5xxBurst` | A 的 `/auth/me`、login、dispatch 500 会产生样本；低流量下 burst 可能触发 |
| `StoneGatewayBreakerFailOpen` | 应用进程未发生 fail-open（请求未到熔断器），**不触发**；脚本计数不在应用进程 |
| `StoneInstanceGuardFailures` | A 的 guard 失败 16 次，**触发**（若抓取到） |
| `StoneSlotHeartbeatFailures` / `StoneSlotHeartbeatStale` | A 日志有槽心跳失败；若指标可抓取则触发 |
| `StoneTaskLeaseHeartbeatStale` | 租约走 PostgreSQL，**不触发**（F10） |
| `StoneTaskLeaseLost` | **不触发**（无 fencing 拒绝） |
| `StoneTaskReconcileFailures` | **不触发**（B 回收正常） |

本机未部署 Prometheus/Alertmanager，以上为规则语义推演，不是真实告警记录。

## 9. 未验证项与局限

- 单机 loopback、无网络分区/脑裂、无复制延迟注入；不能代表跨机房 RPO。
- 手动提升、手动重启/重指应用；**没有 Sentinel/Cluster 自动故障转移**，应用也没有运行时拓扑刷新。
- Redis 无认证/TLS、无 AOF；`SHUTDOWN NOSAVE` 后旧主数据不可恢复。
- 未做 6 节点 Cluster、读写分离、副本只读下的完整业务回归。
- 未与 NATS/PostgreSQL 同时故障；未验证 Redis 认证、ACL、TLS。
- F3/F7/F8/F9/F12 未在演练中实际触发，仅为代码审计/条件推演；文档已逐项标注。
- 切换后业务 RTO 包含人工操作，不是自动化 SLO；生产应以进程启动、就绪探针与流量切换分别度量。
- 演练使用 mock LLM/search，未覆盖真实上游在 Redis 故障期间的长连接行为。

## 10. 复现清单

1. 准备隔离目录与配置（`D:/tmp/stone-redis-drill/{master,replica}`），启动 9575 master、9574 replica；确认 `role:slave`、`master_link_status:up`、副本写返回 `READONLY`。
2. 启动 A（9560 → 9575），`/ready` 200；登录、API Key miss→hit、refresh、熔断 seed/dispatch、research SSE。
3. 在副本校验 `XINFO STREAM`、`ZRANGE gen:slots`、`HGETALL gateway:breaker`、`GET apikey/rt`、`DBSIZE`。
4. 写 20 个 durable 标记并 `WAIT 1 2000`，写 200 个 at-risk 标记；记录 master/replica offset。
5. `SHUTDOWN NOSAVE` master；按第 4 节矩阵验证 A 的 200/500/503 与 fail-open；直连死 Redis 跑 `RedisCircuitBreaker.allow()` 脚本。
6. 运行中的 research SSE 跨故障：确认故障后 token 无 `id:`、`done` 仍送达；副本 `XLEN` 冻结。
7. `REPLICAOF NO ONE` 提升；记录 offset、写探针；启动 B（9576 → 9574），记录启动→就绪时间与登录时间。
8. 统计 durable/at-risk 保留数；验证 refresh、API Key、熔断 503、陈旧槽 429、取消、F6 无 TTL 限流键。
9. 启动长 research，`taskkill /F /T` 硬杀 A；用 B 回放 `?after=0-0`，轮询任务直到 `lease_expired`，记录 T4/T5 与回收指标。
10. `TaskStop` B、`SHUTDOWN NOSAVE` 9574；确认 9560/9574/9575/9576 无监听、6379 仍 `PONG`、`DBSIZE` 不变；撤销演练 API Key，保留审计行。

清理与证据：

- 演练服务均已停止，端口已释放；开发 Redis 6379 未受影响（`DBSIZE=93`）。
- 原始日志、SSE 输出、指标快照保留在 `D:/tmp/stone-redis-drill/`（未纳入 git）；如需长期归档，复制到受控存储后再删除临时目录。
- 演练 API Key 已撤销；`audit_log` 中的 `apikey.*` 与任务审计行按既有保留策略保留，不手工删除。

## 11. 后续建议（v1.40 已处理 F1/F2/F5/F6，v1.41 处理 F7 与其余强依赖）

| 优先级 | 项 | 说明 |
|---|---|---|
| P0 | F1 限流 fail-open/降级 | **v1.40 部分修复**：auth fail-open；login/sales_action 503；**v1.41 已覆盖槽位/待确认动作/幂等/刷新令牌/取消等其余请求路径** |
| P0 | F6 限流原子化 | **v1.40 已修复**：`INCR + EXPIRE NX + TTL` 事务管道，旧无 TTL 键自动修复 |
| P1 | F5 service token 隔离 | **v1.40 已修复用户路由**：`get_principal` 中央拒绝；**v1.47 已清理 scope 语义**：claims 使用 `service:internal`，兼容期 introspect 双 scope |
| P1 | F2 API Key 缓存错误回退 | **v1.40 已修复**：读失败回退 DB，写/删除 best-effort |
| P1 | F7 流键原子化 | **v1.41 已修复**：`XADD + EXPIRE NX` 事务；aggregate registry 写事务化 |
| P1 | F8 刷新轮换原子化 | **v1.45 已解决**：refresh token 迁到 PostgreSQL，轮换/复用检测/撤销走单库事务；主从复制不再影响会话 |
| P1 | F9 幂等落库约束 | **v1.46 已解决**：video/orchestration 的 `agent_task` 写入幂等键哈希，DB 唯一约束兜底；sales 写操作仍只依赖 Redis |
| 后续 | Sentinel/Cluster 自动切换 | 6 节点、客户端拓扑刷新、RTO/RPO 重新测量 |
| 后续 | 滚动升级宽限期/时钟偏差 | 见风险文档 §3 |
