"""The real packages that people build agents with, against the stand-in service."""

import asyncio
import importlib
import json
import os

import pytest
from test_record import JSON, claude, recorded, sse

import runtoon


def package(name):
    return importlib.import_module(name) if os.environ.get("ALL_SDKS") else pytest.importorskip(name)


def test_anthropic_agent_loop(service):
    sdk = package("anthropic")
    service.replies = [(529, JSON, {"type": "error", "error": {"type": "overloaded_error", "message": "Overloaded"}}), claude("Hm", [("t1", "get_weather", {"city": "Lisbon"})]), claude("Sunny")]
    client = sdk.Anthropic(api_key="secret-key-123456", base_url=service.url, max_retries=1)  # made before start()
    runtoon.start()
    m = [{"role": "user", "content": "weather?"}]
    r = client.messages.create(model="claude-haiku-4-5", max_tokens=99, messages=m)
    m += [{"role": "assistant", "content": r.content}, {"role": "user", "content": [{"type": "tool_result", "tool_use_id": r.content[1].id, "content": "24"}]}]
    with client.messages.stream(model="claude-haiku-4-5", max_tokens=99, messages=m) as s:
        s.until_done()
    o, _ = recorded()
    assert [b.failed for b in o.beats] == [True, False, False] and [u.ok for u in o.uses] == [True]


def test_openai_chat_stream_and_async(service):
    sdk = package("openai")
    chunk = {"id": "c", "object": "chat.completion.chunk", "created": 1, "model": "gpt-5-mini"}
    call = {"index": 0, "id": "k", "type": "function", "function": {"name": "add", "arguments": '{"a"'}}
    service.replies = [
        sse({**chunk, "choices": [{"index": 0, "delta": {"tool_calls": [call]}, "finish_reason": None}]}, {**chunk, "choices": [{"index": 0, "delta": {"tool_calls": [{"index": 0, "function": {"arguments": ": 1}"}}]}, "finish_reason": "tool_calls"}]}, done=True),
        (200, JSON, {"id": "c", "object": "chat.completion", "created": 1, "model": "gpt-5-mini", "choices": [{"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": "One"}}], "usage": {"prompt_tokens": 10, "completion_tokens": 1, "total_tokens": 11}}),
    ]
    runtoon.start()
    m = [{"role": "user", "content": "1?"}]
    client = sdk.OpenAI(api_key="secret-key-123456", base_url=service.url + "/v1")
    assert len(list(client.chat.completions.create(model="gpt-5-mini", messages=m, stream=True))) == 2
    m += [{"role": "assistant", "tool_calls": [{"id": "k", "type": "function", "function": {"name": "add", "arguments": '{"a": 1}'}}]}, {"role": "tool", "tool_call_id": "k", "content": "1"}]

    async def main():
        async with sdk.AsyncOpenAI(api_key="secret-key-123456", base_url=service.url + "/v1") as c:
            return await c.chat.completions.create(model="gpt-5-mini", messages=m)

    assert asyncio.run(main()).choices[0].message.content == "One"
    o, run = recorded()
    assert run.calls[0].reply.tools[0].args == '{"a": 1}' and [u.ok for u in o.uses] == [True] and o.beats[-1].tokens == 11


# The rest run where their packages are installed: ALL_SDKS=yes uv run --group sdks pytest tests/test_sdks.py

WEATHER = {"type": "function", "function": {"name": "get_weather", "description": "The weather", "parameters": {"type": "object", "properties": {"city": {"type": "string"}}}}}


def get_weather(city: str) -> str:
    """The weather in a city."""
    return "Error: no such city" if city == "Atlantis" else "24 degrees"


def chat(text="", city=None):
    message = {"role": "assistant", "content": text}
    if city:
        message["tool_calls"] = [{"id": f"call_{city}", "type": "function", "function": {"name": "get_weather", "arguments": f'{{"city": "{city}"}}'}}]
    return 200, JSON, {"id": "c", "object": "chat.completion", "created": 1, "model": "m", "choices": [{"index": 0, "finish_reason": "tool_calls" if city else "stop", "message": message}], "usage": {"prompt_tokens": 100, "completion_tokens": 10, "total_tokens": 110}}


def responses(text="", city=None):
    item = {"type": "function_call", "id": f"fc_{city}", "call_id": f"call_{city}", "name": "get_weather", "arguments": f'{{"city": "{city}"}}', "status": "completed"} if city else {"type": "message", "id": "msg_1", "role": "assistant", "status": "completed", "content": [{"type": "output_text", "text": text, "annotations": []}]}
    return 200, JSON, {"id": "r", "object": "response", "created_at": 1, "status": "completed", "model": "m", "output": [item], "parallel_tool_calls": True, "tool_choice": "auto", "tools": [], "usage": {"input_tokens": 100, "output_tokens": 10, "total_tokens": 110, "input_tokens_details": {"cached_tokens": 0}, "output_tokens_details": {"reasoning_tokens": 0}}}


def check():
    """One wrong city, then a right one, then the answer."""
    o, _ = recorded()
    assert [s.name for s in o.signs] == ["get_weather"] and [u.ok for u in o.uses] == [False, True]
    assert len(o.beats) == 3 and o.beats[-1].tokens == 330 and o.ending == "done"


def chat_loop(ask):
    """The loop that people write by hand around a chat API."""
    m = [{"role": "user", "content": "weather?"}]
    for city in ("Atlantis", "Lisbon", None):
        ask(m)
        if city:
            m += [{"role": "assistant", "content": "", "tool_calls": [{"id": f"call_{city}", "type": "function", "function": {"name": "get_weather", "arguments": f'{{"city": "{city}"}}'}}]}, {"role": "tool", "tool_call_id": f"call_{city}", "name": "get_weather", "content": get_weather(city)}]


@pytest.mark.parametrize("wait", [False, True], ids=["plain", "async"])  # async uses aiohttp, if that is installed
def test_google(service, wait):
    genai = package("google.genai")

    def gemini(part):
        return 200, JSON, {"modelVersion": "m", "candidates": [{"content": {"role": "model", "parts": [part]}, "finishReason": "STOP"}], "usageMetadata": {"promptTokenCount": 100, "candidatesTokenCount": 10}}

    service.replies = [gemini({"functionCall": {"name": "get_weather", "args": {"city": c}}}) for c in ("Atlantis", "Lisbon")] + [gemini({"text": "Sunny"})]
    runtoon.start()
    client = genai.Client(api_key="secret-key-123456", http_options={"base_url": service.url})
    ask = {"model": "m", "contents": "weather?", "config": {"tools": [get_weather]}}
    if wait:

        async def main():
            return await client.aio.models.generate_content(**ask)

        assert asyncio.run(main()).text == "Sunny"
    else:
        assert client.models.generate_content(**ask).text == "Sunny"
    check()


def test_mistral(service):
    sdk = package("mistralai.client")
    service.replies = [chat(city="Atlantis"), chat(city="Lisbon"), chat("Sunny")]
    runtoon.start()
    client = sdk.Mistral(api_key="secret-key-123456", server_url=service.url)
    chat_loop(lambda m: client.chat.complete(model="m", messages=m, tools=[WEATHER]))
    check()


def test_groq(service):
    sdk = package("groq")
    service.replies = [chat(city="Atlantis"), chat(city="Lisbon"), chat("Sunny")]
    runtoon.start()
    client = sdk.Groq(api_key="secret-key-123456", base_url=service.url)
    chat_loop(lambda m: client.chat.completions.create(model="m", messages=m, tools=[WEATHER]))
    check()


@pytest.mark.parametrize("stream", [False, True])
def test_ollama(service, stream):
    sdk = package("ollama")

    def lines(text="", city=None):
        tools = {"tool_calls": [{"function": {"name": "get_weather", "arguments": {"city": city}}}]} if city else {}
        parts = [{"model": "m", "message": {"role": "assistant", "content": text, **tools}, "done": False}, {"model": "m", "message": {"role": "assistant", "content": ""}, "done": True, "prompt_eval_count": 100, "eval_count": 10}]
        if not stream:
            return 200, JSON, {**parts[1], "message": parts[0]["message"]}
        return 200, "application/x-ndjson", "".join(json.dumps(p) + "\n" for p in parts).encode()

    service.replies = [lines(city="Atlantis"), lines(city="Lisbon"), lines("Sunny")]
    runtoon.start()
    client, m = sdk.Client(host=service.url), [{"role": "user", "content": "weather?"}]
    for city in ("Atlantis", "Lisbon", None):
        answer = client.chat(model="m", messages=m, tools=[get_weather], stream=stream)
        assert (list(answer) if stream else [answer])[0].message.content == ("" if city else "Sunny")
        if city:
            m += [{"role": "assistant", "tool_calls": [{"function": {"name": "get_weather", "arguments": {"city": city}}}]}, {"role": "tool", "content": get_weather(city)}]
    check()


def test_openai_agents(service):
    sdk = package("agents")
    openai = package("openai")
    sdk.set_tracing_disabled(True)
    service.replies = [responses(city="Atlantis"), responses(city="Lisbon"), responses("Sunny")]
    runtoon.start()
    model = sdk.OpenAIResponsesModel(model="m", openai_client=openai.AsyncOpenAI(api_key="secret-key-123456", base_url=service.url))
    assert sdk.Runner.run_sync(sdk.Agent(name="Helper", model=model, tools=[sdk.function_tool(get_weather)]), "weather?").final_output == "Sunny"
    check()


def test_pydantic_ai(service):
    ai = package("pydantic_ai")
    from pydantic_ai.models.anthropic import AnthropicModel
    from pydantic_ai.providers.anthropic import AnthropicProvider

    def stream(block, delta):
        usage = {"input_tokens": 100, "output_tokens": 1}
        message = {"id": "m", "type": "message", "role": "assistant", "model": "claude-haiku-4-5", "content": [], "stop_reason": None, "stop_sequence": None, "usage": usage}
        return sse({"type": "message_start", "message": message}, {"type": "content_block_start", "index": 0, "content_block": block}, {"type": "content_block_delta", "index": 0, "delta": delta}, {"type": "content_block_stop", "index": 0}, {"type": "message_delta", "delta": {"stop_reason": "end_turn", "stop_sequence": None}, "usage": {"output_tokens": 10}}, {"type": "message_stop"})

    service.replies = [stream({"type": "tool_use", "id": c, "name": "get_weather", "input": {}}, {"type": "input_json_delta", "partial_json": f'{{"city": "{c}"}}'}) for c in ("Atlantis", "Lisbon")]
    service.replies += [stream({"type": "text", "text": ""}, {"type": "text_delta", "text": "Sunny"})]
    runtoon.start()
    model = AnthropicModel("claude-haiku-4-5", provider=AnthropicProvider(api_key="secret-key-123456", base_url=service.url))
    assert ai.Agent(model, tools=[get_weather]).run_sync("weather?").output == "Sunny"
    check()


@pytest.mark.parametrize("maker", ["langchain_openai.ChatOpenAI", "langchain_anthropic.ChatAnthropic"])
def test_langchain(service, maker):
    module, name = maker.split(".")
    make = getattr(package(module), name)
    from langchain_core.messages import HumanMessage, ToolMessage

    if name == "ChatOpenAI":
        service.replies = [chat(city="Atlantis"), chat(city="Lisbon"), chat("Sunny")]
    else:
        service.replies = [claude("", [("a", "get_weather", {"city": "Atlantis"})]), claude("", [("b", "get_weather", {"city": "Lisbon"})]), claude("Sunny")]
    runtoon.start()
    model, m = make(model="m", api_key="secret-key-123456", base_url=service.url).bind_tools([get_weather]), [HumanMessage("weather?")]
    while (m := [*m, model.invoke(m)])[-1].tool_calls:
        m += [ToolMessage(get_weather(**t["args"]), tool_call_id=t["id"]) for t in m[-1].tool_calls]
    check()


@pytest.mark.parametrize("model", ["openai/m", "anthropic/m"])
@pytest.mark.parametrize("wait", [False, True])
def test_litellm(service, model, wait, monkeypatch):
    monkeypatch.setenv("LITELLM_LOCAL_MODEL_COST_MAP", "True")
    sdk = package("litellm")
    if model == "openai/m":
        service.replies = [chat(city="Atlantis"), chat(city="Lisbon"), chat("Sunny")]
    else:
        service.replies = [claude("", [("call_Atlantis", "get_weather", {"city": "Atlantis"})]), claude("", [("call_Lisbon", "get_weather", {"city": "Lisbon"})]), claude("Sunny")]
    runtoon.start()
    kw = {"model": model, "api_key": "secret-key-123456", "api_base": service.url, "tools": [WEATHER]}
    chat_loop(lambda m: asyncio.run(sdk.acompletion(messages=m, **kw)) if wait else sdk.completion(messages=m, **kw))
    check()
