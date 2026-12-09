# Redis 高可用（Sentinel）

> 更新日期：2026-12-09  
> 对应版本：v1.45（refresh token 已迁至 PostgreSQL；Sentinel 接入与故障转移验证见 v1.44）
> 相关：`docs/风险与已知问题.md` §2.9、`docs/端口分配.md`、`verify-stone` §2.47/§2.48。

## 1. 结论

- **支持 Redis Sentinel**：应用通过 Sentinel 发现当前 master，客户端仍是 `redis.asyncio.Redis`，业务代码、WATCH/MULTI、Lua、Streams、槽位与租约语义不变。
- **不采用 Redis Cluster**：v1.45 把 refresh token 迁到 PostgreSQL 后，原先跨 key 的 `WATCH/MULTI`（`rt:{old_jti}`/`rt:{new_jti}`/`rt:u:{user_id}`）已消失；当前剩余 `WATCH` 都是单 key（幂等、熔断、生成进度），Streams/限流/槽位也按单 key 组织，Cluster 的 hash slot 约束不再构成硬阻塞。仍不采用的原因是：当前数据量与吞吐单 master + Sentinel 足够，Cluster 会引入分片键设计、跨 slot 多 key 操作限制（如未来聚合/批量操作）、客户端拓扑与迁移运维成本，收益不足；待单 master 容量或吞吐成为瓶颈时再评估。
- v1.44 在 6 个进程（1 master + 2 replicas + 3 sentinels，quorum 2）上完成真实故障转移验证：杀 master 后 Sentinel 自动提升 replica，应用**无需重启**即可继续读写，原 master 重启后自动作为 replica 重新加入。v1.45 起 refresh token 在 PostgreSQL，Redis 故障不再影响登录后的刷新。

## 2. 配置

`STONE_REDIS_SENTINEL_URLS` 非空时启用 Sentinel 模式；为空时沿用 `STONE_REDIS_URL` 单节点模式。

```bash
STONE_REDIS_SENTINEL_URLS=127.0.0.1:26379,127.0.0.1:26380,127.0.0.1:26381
STONE_REDIS_SENTINEL_MASTER=stone-master
# 可选：Sentinel 进程密码（Redis 6+ ACL 场景）
# STONE_REDIS_SENTINEL_PASSWORD=...
# 可选：业务数据 db，默认 0
# STONE_REDIS_SENTINEL_DB=0
# 连接/发现超时沿用现有操作上限
STONE_REDIS_OPERATION_TIMEOUT_SECONDS=0.5
```

- `STONE_REDIS_SENTINEL_URLS` 按逗号分隔 `host:port`，启动时校验主机/端口；空项忽略。
- Sentinel 模式下 `STONE_REDIS_URL` 不参与连接，仅保留给单节点模式与测试脚本。
- `Sentinel.master_for()` 使用 `SentinelConnectionPool`：每次建立新连接前向 Sentinel 查询当前 master；master 地址变化时断开空闲旧连接，后续命令连到新 master。
- 关闭应用时先关闭 Sentinel 连接，再关闭 master 客户端（`RedisClients.aclose()`）。

## 3. 故障转移语义

- **自动恢复**：master 死亡后，Sentinel 按 `down-after-milliseconds` 判定客观下线，达到 quorum 后选举并提升一个 replica；应用下一次建立连接时发现新 master，无需重启。
- **在途命令可能失败**：故障瞬间正在执行的命令可能得到 `ConnectionError`；应用不做命令级自动重试（重试 INCR/XADD 等非幂等命令会重复计数/重复写帧）。多数路径已按 v1.40/v1.41 降级为 503（`rate_limit_unavailable`/`slot_unavailable`/`cancellation_unavailable` 等），JWT-only 接口与 v1.45 的 refresh 继续可用；客户端在后续请求自动恢复。
- **RPO > 0**：复制是异步的，master 崩溃时未复制的写入会丢失；需要强一致的关键写（幂等完成、任务流帧、槽位/实例状态）应结合业务重试、幂等键或数据库兜底，而不是依赖 Redis 持久化。refresh token 自 v1.45 起不在 Redis，会话轮换不受此影响；video/orchestration 的 `agent_task` 幂等键自 v1.46 起有数据库唯一约束兜底。
- **Sentinel 自身需要 quorum**：建议至少 3 个 Sentinel 分布在不同主机，`quorum` 取多数；单机 3 进程只能验证流程，不能抵御主机故障。
- **不做读写分离**：应用只连 master，replica 仅用于故障转移。
- **/ready 语义**：Redis 检查通过 Sentinel 发现并 PING master；Sentinel 全部不可达或 master 不存在时返回 503，`checks.redis=false`。

## 4. 本地验证记录（v1.44，2026-12-09）

拓扑（隔离端口，未触碰开发 Redis 6379）：

| 角色 | 端口 | 配置 |
|---|---|---|
| master | 6380 | `save ""`、`appendonly no`，空库 |
| replica | 6381 / 6382 | `replicaof 127.0.0.1 6380` |
| sentinel | 26379 / 26380 / 26381 | quorum 2、`down-after 2000ms`、`failover-timeout 10000ms` |

验证步骤与结果（v1.44 演练记录；其中 `rt:*` 为当时 refresh token 的 Redis 键，v1.45 起该数据已在 PostgreSQL）：

1. **拓扑就绪**：master `connected_slaves:2`，两个 replica `master_link_status:up`；三个 Sentinel 均返回 master `127.0.0.1:6380`，互相发现（每个已知 2 个其它 Sentinel）。
2. **应用连接**：以 `STONE_REDIS_SENTINEL_URLS=...:26379,...:26380,...:26381`、`STONE_REDIS_SENTINEL_MASTER=stone-master` 启动 9560；`/ready` 四项全绿（`redis=true`）。
3. **故障前写入**：登录、`/auth/refresh` 轮换、research（mock LLM）均 200；master `dbsize=6`（`rt:*`、`rt:u:*`、`rl:*`、`task:stream:*`、`instance:live:*`），两个 replica 同步为 6。
4. **杀 master**：`taskkill /F` 6380。三个 Sentinel 在 `down-after 2000ms` 后判定下线，quorum=2 达成后提升 6381；6382 自动改为复制 6381，三个 Sentinel 均报告 master=`127.0.0.1:6381`。
5. **应用自动恢复（未重启）**：`/ready` 200（`redis=true`）、`/auth/me` 200、`/auth/refresh` 200、research 200；新 master 上可见刷新令牌（v1.44 时）、任务流、实例 guard 键。
6. **原 master 重新加入**：重启 6380 后，Sentinel 将其重配置为 replica；`INFO replication` 显示 `role:slave`、`master_port:6381`、`master_link_status:up`。
7. **清理**：停止 9560 与 6380-6382/26379-26381，删除临时数据目录；开发 Redis 6379 全程 `PONG` 未受影响。

未覆盖：跨主机/网络分区、Sentinel 进程自身故障与脑裂、ACL/密码、TLS、AOF/RDB 持久化与重启恢复、Cluster 模式、真实多实例应用与长连接压测。

## 5. 部署清单

1. 至少 3 个 Sentinel（不同主机），配置 `sentinel monitor <master> <ip> <port> <quorum>`，`quorum` 取多数。
2. master/replica 开启合适的 `appendonly`/`save` 与认证；Sentinel 配置中同步 `sentinel auth-pass`。
3. 应用只配置 `STONE_REDIS_SENTINEL_URLS` 与 `STONE_REDIS_SENTINEL_MASTER`，不要写死 master IP。
4. 故障演练至少覆盖：杀 master、原 master 回归、Sentinel 全部不可用（预期 `/ready` 503、业务按既有降级返回 503）、持续写入后的 RPO 观测。
5. 监控：Sentinel 的 `sentinel_master`/`sentinel_slaves` 指标、Redis `role`/`master_link_status` 与 `/ready`；详见 `docs/告警规则.md`（当前告警规则只覆盖应用侧，Redis/Sentinel 侧指标待接 exporter）。
