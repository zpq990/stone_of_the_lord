# Stone Agent Web UI

Next.js 16 + React 19 + Tailwind CSS 4 + shadcn/ui。当前覆盖：

- 全局 Agent：指令路由控制台、最近销售/内容数据、Agent 状态
- 销售 Agent：客户名片、拜访计划、拜访记录
- 调研 Agent：SSE 流式生成、模型选择、历史与详情
- 文案 Agent：SSE 流式生成、平台/风格/受众、历史与详情
- 设置：账号信息、改密、API Key 管理

视频页面后续开放。

## 本地启动

后端需先运行在 `http://127.0.0.1:9560`（见仓库根 README）。

```bash
npm ci
cp .env.example .env.local
npm run dev
```

打开 **http://127.0.0.1:3000**（不要用 `localhost`，否则 CORS 与刷新 Cookie 不生效）。

## 质量门

```bash
npm run lint
npm run typecheck
npm test
npm run build
```

## API 类型

`lib/api/types.ts` 由后端 OpenAPI 快照生成：

```bash
npm run gen:api
```

后端契约变更后请重新生成并提交；CI 会校验生成文件无 diff。

## 认证

- Access Token 只存内存，不写 localStorage。
- 刷新令牌由后端写入 HttpOnly Cookie（`stone_refresh`）。
- 页面刷新时通过 `POST /api/v1/auth/refresh` 恢复会话。
- 仅 `invalid_token` 会触发一次单飞刷新后重试；登录失败的 `invalid_credentials` 不触发。
