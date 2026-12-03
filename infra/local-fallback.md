# 本地回退方案（Docker 不可用时）

> 目标：在没有 Docker Desktop 的机器上完成 M0 开发与集成测试。
> 注意：这是开发回退，不代表生产部署形态。

## 1. PostgreSQL

本机已有 PostgreSQL 18 服务（`postgresql-x64-18`，端口 5432，二进制 `D:\env\PgSQL18\bin`）。

```bash
PGPASSWORD=<你的密码> "D:/env/PgSQL18/bin/psql.exe" -U postgres -h 127.0.0.1 -p 5432 \
  -c "CREATE DATABASE stone_agent_dev;"
PGPASSWORD=<你的密码> "D:/env/PgSQL18/bin/psql.exe" -U postgres -h 127.0.0.1 -p 5432 \
  -c "CREATE DATABASE stone_agent_test;"
```

`.env` 中把 `STONE_DATABASE_URL` 改为：

```text
postgresql+asyncpg://postgres:<你的密码>@127.0.0.1:5432/stone_agent_dev
```

> 不要复用本机已有的 `stone` 库（可能是其它项目的），始终使用独立的 `stone_agent_dev` / `stone_agent_test`。

不要使用 PG18 专属的 `uuidv7()` 服务器默认值；主键在应用侧生成，保证与 PG16 兼容。

## 2. Redis

> **本机已安装（2026-12-03）**：Redis 8.12.0（社区构建 `redis-windows/redis-windows`，msys2 + `RedisService`），位于 `D:\env\redis`；Windows 服务名 `Redis`（开机自启、`LocalSystem`），监听 `127.0.0.1:6379`，**无密码**，AOF 持久化。验证：`D:\env\redis\redis-cli.exe ping` 返回 `PONG`。

其他环境任选其一：

- `winget install -e --id Memurai.MemuraiDeveloper`（Redis 兼容，开发免费；需要管理员权限）
- WSL2 内 `apt install redis-server` 并 `redis-server --daemonize yes`
- 开发兜底（无需管理员）：`cd backend && uv run python -m scripts.run_fake_redis --port 6379`

验证：`redis-cli ping` 返回 `PONG`。

> fakeredis TCP 服务仅用于本地开发，不支持持久化与高并发，**不要用于生产或压测**。

## 3. MinIO（可选）

下载官方 `minio.exe` 后：

```bash
mkdir -p backend/.data/minio
minio.exe server backend/.data/minio --address ":9561" --console-address ":9562"
```

MinIO API 为 `127.0.0.1:9561`，控制台为 `127.0.0.1:9562`。

若不安装 MinIO，设置：

```text
STONE_STORAGE_BACKEND=local
```

文件将落在 `backend/.data/objects/`，接口与 MinIO 后端一致。

## 4. 测试

无 Redis 时集成测试会自动使用 `fakeredis`（见 `backend/tests/conftest.py`）。
无 MinIO 时文件测试使用 local 后端。
