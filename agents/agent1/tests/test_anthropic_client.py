from types import SimpleNamespace as NS

from anthropic_client import from_anthropic_response, to_anthropic_messages
from llm import ToolCall


# test: the system prompt is pulled out and user messages pass through unchanged
def test_system_and_user_messages():
    system, api_messages = to_anthropic_messages([
        {"role": "system", "content": "You judge."},
        {"role": "user", "content": "hi"},
    ])
    assert system == "You judge."
    assert api_messages == [{"role": "user", "content": "hi"}]


# test: a tool request becomes an assistant message with tool_use blocks
def test_assistant_tool_request():
    _, api_messages = to_anthropic_messages([
        {"role": "assistant", "tool_calls": [ToolCall(name="rollout_status", arguments={}, id="c1")]},
    ])
    assert api_messages == [{
        "role": "assistant",
        "content": [{"type": "tool_use", "id": "c1", "name": "rollout_status", "input": {}}],
    }]


# test: results from one round are grouped into a single user message
def test_tool_results_grouped():
    _, api_messages = to_anthropic_messages([
        {"role": "user", "content": "hi"},
        {"role": "assistant", "tool_calls": [
            ToolCall(name="a", arguments={}, id="c1"),
            ToolCall(name="b", arguments={}, id="c2"),
        ]},
        {"role": "tool", "name": "a", "content": {"x": 1}, "id": "c1"},
        {"role": "tool", "name": "b", "content": {"y": 2}, "id": "c2"},
    ])
    assert len(api_messages) == 3
    results = api_messages[-1]["content"]
    assert [r["tool_use_id"] for r in results] == ["c1", "c2"]
    assert results[0]["content"] == '{"x": 1}'


# test: a text answer comes back as LLMResponse text, with tokens
def test_response_text():
    response = NS(content=[NS(type="text", text="promote")], usage=NS(input_tokens=1000, output_tokens=50))
    result = from_anthropic_response(response)
    assert result.text == "promote"
    assert result.tool_calls == []
    assert result.input_tokens == 1000
    assert result.output_tokens == 50


# test: a tool_use block comes back as a ToolCall, keeping its id
def test_response_tool_use():
    response = NS(
        content=[NS(type="tool_use", id="toolu_1", name="rollout_status", input={"name": "parcelpost"})],
        usage=NS(input_tokens=500, output_tokens=20),
    )
    result = from_anthropic_response(response)
    assert result.text is None
    assert result.tool_calls == [ToolCall(name="rollout_status", arguments={"name": "parcelpost"}, id="toolu_1")]