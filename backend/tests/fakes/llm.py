"""Scripted LLM double for video storyboard tests."""

from __future__ import annotations

from collections.abc import AsyncIterator, Sequence

from app.llm.base import ChatMessage, ModelInfo


class ScriptedLLMClient:
    """Returns fixed script, storyboard or material-selection payloads."""

    def __init__(
        self,
        *,
        script: str,
        storyboard: str | None = None,
        storyboard_error: Exception | None = None,
        selection: str | None = None,
        selection_error: Exception | None = None,
    ) -> None:
        self.script = script
        self.storyboard = storyboard
        self.storyboard_error = storyboard_error
        self.selection = selection
        self.selection_error = selection_error

    async def stream_chat(
        self,
        messages: Sequence[ChatMessage],
        *,
        model: ModelInfo,
        temperature: float,
        max_tokens: int,
    ) -> AsyncIterator[str]:
        joined = "\n".join(message.content for message in messages)
        if "候选图片" in joined:
            if self.selection_error is not None:
                raise self.selection_error
            text = self.selection or ""
        elif "分镜" in joined:
            if self.storyboard_error is not None:
                raise self.storyboard_error
            text = self.storyboard or ""
        else:
            text = self.script
        for index in range(0, len(text), 7):
            yield text[index : index + 7]
