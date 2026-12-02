"""
Spike 1：验证 FastAPI StreamingResponse 实现 SSE 流式（逐 token 推送）。
对应设计文档 §5.6 / §5.7（调研/文案改为 SSE 流式）。
"""
import asyncio
from fastapi import FastAPI
from fastapi.responses import StreamingResponse

app = FastAPI()


def fake_llm_tokens():
    """模拟调研/文案 Agent 的 LLM 逐 token 生成"""
    return ["调研", "报告", "：", "结论", "是", "A", "方案", "更", "优", "。"]


async def token_stream():
    for tok in fake_llm_tokens():
        yield f"data: {tok}\n\n"
        await asyncio.sleep(0.15)
    yield "data: [DONE]\n\n"


@app.post("/agents/research")
async def research():
    return StreamingResponse(
        token_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",   # 禁用 nginx 缓冲，保证逐帧到达
        },
    )


@app.get("/health")
async def health():
    return {"ok": True}
