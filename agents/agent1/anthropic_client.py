import json

from llm import LLMResponse, ToolCall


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

