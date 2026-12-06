import json

import anthropic
from llm import LLMResponse, ToolCall

UNSUPPORTED_KEYWORDS = {"if", "then", "else", "not", "minimum", "maximum", "maxLength", "minLength", "maxItems", "uniqueItems"}


def simplify_schema(schema):
    """Copy of a JSON schema without keywords structured outputs don't support."""
    if isinstance(schema, dict):
        return {key: simplify_schema(value) for key, value in schema.items() if key not in UNSUPPORTED_KEYWORDS}
    if isinstance(schema, list):
        return [simplify_schema(item) for item in schema]
    return schema


def to_anthropic_messages(messages):
    """Translate message for anthropic"""
    system = None
    api_messages = []
    for message in messages:
        role = message["role"]
        if role == "system":
            system = message["content"] # store the content in system
        elif role == "user":
            api_messages.append(message) # append message unchanged
        elif role == "assistant":
            blocks = []
            for call in message["tool_calls"]:
                blocks.append({"type": "tool_use", "id": call.id, "name": call.name, "input": call.arguments})
            api_messages.append({"role": "assistant", "content": blocks})
        elif role == "tool":
            block = {"type": "tool_result", "tool_use_id": message["id"], "content": json.dumps(message["content"])} #builds result block text
            last = api_messages[-1] if api_messages else None #most recent translated message (None if there isn't one)
            if last and last["role"] == "user" and isinstance(last["content"], list): #is content a list? list = tool result, str =  user
                last["content"].append(block) #add block if list
            else:
                api_messages.append({"role": "user", "content": [block]}) #start new user with just this block if not a list
    return system, api_messages


def from_anthropic_response(response):
    text = None
    tool_calls = []
    for block in response.content:
        if block.type == "text":
            text = block.text
        elif block.type == "tool_use":
            tool_calls.append(ToolCall(name=block.name, arguments=block.input, id=block.id)) # append a ToolCall
    return LLMResponse(
        text=text,
        tool_calls=tool_calls,
        input_tokens=response.usage.input_tokens,
        output_tokens=response.usage.output_tokens
    )


class AnthropicClient:
    def __init__(self, model, api_key, output_schema, max_tokens=2048, timeout=30):
        self.client = anthropic.Anthropic(api_key=api_key, timeout=timeout)
        self.model = model
        self.output_schema = simplify_schema(output_schema)
        self.max_tokens = max_tokens

    def complete(self, messages, tools):
        system, api_messages = to_anthropic_messages(messages)
        request = {
            "model": self.model,
            "max_tokens": self.max_tokens,
            "messages": api_messages,
            "output_config": {"format": {"type": "json_schema", "schema": self.output_schema}}, #from anthropic docs
        }
        #only add system and tools when present to avoid rejection by API
        if system:
            request["system"] = system
        if tools:
            request["tools"] = tools
        response = self.client.messages.create(**request)
        return from_anthropic_response(response)

    