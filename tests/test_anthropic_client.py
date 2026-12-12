import asyncio
import sys
from types import SimpleNamespace as NS

import pytest

from triage_agent.agent import ToolCall
from triage_agent.anthropic_client import AnthropicClient
from triage_agent.tools import tool_schemas


class FakeSDK:
    def __init__(self, content, stop_reason="tool_use", usage=(11, 7)):
        self.response = NS(content=content, stop_reason=stop_reason,
                           usage=NS(input_tokens=usage[0], output_tokens=usage[1]))
        self.calls = []
        self.messages = self

    async def create(self, **kwargs):
        self.calls.append(kwargs)
        return self.response


def call(client, system="sys", messages=None, tools=None):
    return asyncio.run(client.create(system, messages or [{"role": "user", "content": "go"}], tools or tool_schemas()))


def test_tool_use_blocks_become_tool_calls():
    sdk = FakeSDK([NS(type="tool_use", id="tu_1", name="get_failure_report", input={"test_id": "t"}),
                   NS(type="tool_use", id="tu_2", name="get_run_history", input={"test_id": "t", "n": 3})])
    turn = call(AnthropicClient("claude-haiku-5-5", client=sdk))
    assert turn.tool_calls == [ToolCall("tu_1", "get_failure_report", {"test_id": "t"}),
                               ToolCall("tu_2", "get_run_history", {"test_id": "t", "n": 3})]


def test_text_blocks_are_joined():
    sdk = FakeSDK([NS(type="text", text="first"), NS(type="tool_use", id="a", name="n", input={}),
                   NS(type="text", text="second")])
    assert call(AnthropicClient("m", client=sdk)).text == "first\nsecond"


def test_raw_content_is_returned_unchanged_including_thinking_blocks():
    content = [NS(type="thinking", thinking="", signature="sig"), NS(type="tool_use", id="a", name="n", input={})]
    sdk = FakeSDK(content)
    assert call(AnthropicClient("m", client=sdk)).raw_content is content


def test_usage_maps_to_token_counts():
    turn = call(AnthropicClient("m", client=FakeSDK([], usage=(123, 45))))
    assert (turn.input_tokens, turn.output_tokens) == (123, 45)


@pytest.mark.parametrize("stop", ["tool_use", "end_turn", "refusal", "max_tokens"])
def test_stop_reason_is_passed_through(stop):
    assert call(AnthropicClient("m", client=FakeSDK([], stop_reason=stop))).stop_reason == stop


def test_request_has_system_messages_and_tools_but_no_sampling_or_tool_choice():
    sdk = FakeSDK([])
    messages = [{"role": "user", "content": "go"}]
    call(AnthropicClient("claude-haiku-5-5", max_tokens=777, client=sdk), system="the system", messages=messages)
    (sent,) = sdk.calls
    assert sent["model"] == "claude-haiku-5-5" and sent["max_tokens"] == 777
    assert sent["system"] == "the system" and sent["messages"] == messages and sent["tools"] == tool_schemas()
    assert not {"temperature", "top_p", "top_k", "tool_choice"} & set(sent)
    assert sent["messages"][-1]["role"] == "user"        # no assistant prefill


def test_name_identifies_the_provider_and_model():
    assert AnthropicClient("claude-haiku-5-5", client=FakeSDK([])).name == "anthropic:claude-haiku-5-5"


def test_sdk_is_not_imported_when_a_client_is_injected(monkeypatch):
    monkeypatch.setitem(sys.modules, "anthropic", None)   # any import of it would now raise ImportError
    AnthropicClient("m", client=FakeSDK([]))


def test_missing_sdk_without_a_client_raises_a_clear_error(monkeypatch):
    monkeypatch.setitem(sys.modules, "anthropic", None)
    with pytest.raises(ImportError, match=r"\.\[anthropic\]"):
        AnthropicClient("m")
