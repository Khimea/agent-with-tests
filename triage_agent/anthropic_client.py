"""Model client for the Anthropic Messages API (optional extra: pip install -e '.[anthropic]')."""
from __future__ import annotations

from triage_agent.agent import ModelTurn, ToolCall


class AnthropicClient:
    def __init__(self, model: str, max_tokens: int = 4096, client=None):
        self.model = model
        self.max_tokens = max_tokens
        self.name = f"anthropic:{model}"
        if client is None:
            try:
                import anthropic
            except ImportError as exc:
                raise ImportError("The Anthropic SDK is not installed: pip install -e '.[anthropic]'") from exc
            client = anthropic.AsyncAnthropic()
        self._client = client

    async def create(self, system: str, messages: list[dict], tools: list[dict]) -> ModelTurn:
        # Only model, max_tokens, system, messages and tools are sent: no sampling parameters and no forced
        # tool_choice, which current models reject.
        response = await self._client.messages.create(
            model=self.model, max_tokens=self.max_tokens, system=system, messages=messages, tools=tools)
        blocks = response.content
        text = "\n".join(b.text for b in blocks if b.type == "text")
        tool_calls = [ToolCall(b.id, b.name, b.input) for b in blocks if b.type == "tool_use"]
        return ModelTurn(text, tool_calls, response.usage.input_tokens, response.usage.output_tokens,
                         response.stop_reason, blocks)  # blocks go back unchanged, thinking blocks included
