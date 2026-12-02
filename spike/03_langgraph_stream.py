"""
Spike 3：LangGraph 流式（调研/文案 Agent 的编排 + 逐 token 输出）—— 参考实现
依赖：pip install langgraph langchain-openai
需要：LiteLLM 端点 + API key（本环境无 key，此脚本需替换 TODO 后运行）
验证点：编排图节点调用 LLM 时，token 能逐条流出（对应设计 §8.2）
"""
import asyncio
from typing import TypedDict
from langgraph.graph import StateGraph, END
from langchain_openai import ChatOpenAI


class State(TypedDict):
    topic: str
    report: str


# TODO: 替换为 LiteLLM 的 base_url 与 key（key 走环境变量，勿硬编码）
llm = ChatOpenAI(
    base_url="http://127.0.0.1:4000/v1",   # LiteLLM 网关
    api_key="sk-xxxx",                     # TODO 从 Secret 注入
    model="llm/deepseek-chat",             # 只认"模型名"，不碰 provider key
    streaming=True,
)


def generate(state: State) -> State:
    """节点：流式调用 LLM 生成报告正文"""
    chunks = llm.stream(f"围绕主题撰写调研报告：{state['topic']}")
    text = ""
    for c in chunks:
        text += c.content
        yield {"report": text}   # 每收到一个 token 就 yield 一次（增量）
    # 注：LangGraph 节点内 yield 增量需用 stream_mode 配合；此处为示意
    return {"report": text}


def build_graph():
    g = StateGraph(State)
    g.add_node("generate", generate)
    g.set_entry_point("generate")
    g.add_edge("generate", END)
    return g.compile()


async def main():
    graph = build_graph()
    # stream_mode="updates" 可拿到节点每次 yield 的增量
    async for chunk in graph.astream(
        {"topic": "新能源车市场"},
        stream_mode="updates",
    ):
        print(chunk)


if __name__ == "__main__":
    asyncio.run(main())
