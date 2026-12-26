"""Calls made with requests, aiohttp and boto3 are recorded too, and the program gets the same answers as without it."""

import asyncio
import base64
import json
import os
import struct
import threading
import zlib

import httpx
import pytest
from test_record import JSON, claude

import runtoon
from runtoon import _hooks, _record, _wire

MODEL = "us.anthropic.claude-haiku-4-5-20251001-v1:0"
QUESTION = [{"role": "user", "content": "hi"}]
TOLD = [*QUESTION, {"role": "assistant", "content": [{"type": "tool_use", "id": "t1", "name": "read_file", "input": {}}]}, {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t1", "content": "no such file", "is_error": True}]}]
EVENTS = [
    {"type": "message_start", "message": {"model": "m", "usage": {"input_tokens": 10, "output_tokens": 1}}},
    {"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}},
    {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": "Hi there"}},
    {"type": "content_block_start", "index": 1, "content_block": {"type": "tool_use", "id": "t1", "name": "read_file", "input": {}}},
    {"type": "content_block_delta", "index": 1, "delta": {"type": "input_json_delta", "partial_json": '{"path": "a"}'}},
    {"type": "message_delta", "usage": {"output_tokens": 5}},
    {"type": "message_stop"},
]
STREAM = 200, "text/event-stream", "".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in EVENTS).encode()


def package(name):
    return __import__(name) if os.environ.get("ALL_SDKS") else pytest.importorskip(name)


def with_requests(url, stream=False, messages=QUESTION):
    requests = package("requests")
    r = requests.post(url + "/v1/messages", json={"model": "m", "messages": messages, "stream": stream}, stream=stream, timeout=20)
    return r.status_code, b"".join(r.iter_content(7)) if stream else r.content


def with_aiohttp(url, stream=False, messages=QUESTION):
    aiohttp = package("aiohttp")

    async def go():
        async with aiohttp.ClientSession() as s, s.post(url + "/v1/messages", json={"model": "m", "messages": messages, "stream": stream}) as r:
            return r.status, b"".join([line async for line in r.content]) if stream else await r.read()

    return asyncio.run(go())


@pytest.fixture(params=[with_requests, with_aiohttp], ids=["requests", "aiohttp"])
def post(request):
    package(request.param.__name__.removeprefix("with_"))
    return request.param


def calls():
    return _record.current.calls


def test_the_same_answers(service, post):
    for stream, reply in ((False, claude("Hi there", [("t1", "read_file", {"path": "a"})])), (True, STREAM)):
        service.replies = [reply, reply]
        plain = post(service.url, stream)
        runtoon.start()
        assert post(service.url, stream) == plain
        [call] = calls()
        assert (call.asked, call.reply.text, [t.name for t in call.reply.tools], call.error) == ("hi", "Hi there", ["read_file"], "") and call.end and call.reply.tokens
        service.replies = [claude("Bye")]
        post(service.url, messages=TOLD)
        assert calls()[0].reply.tools[0].ok is False and len(calls()) == 2


def test_errors_and_other_requests(service, post):
    runtoon.start()
    service.replies = [(529, JSON, {"error": "overloaded"})] * 2
    assert post(service.url)[0] == 529 and post(service.url, True)[0] == 529
    assert "error 529" in calls()[0].error and "error 529" in calls()[1].error
    with pytest.raises(Exception, match=r"(?i)connect"):
        post("http://127.0.0.1:9")
    assert "Connect" in calls()[2].error
    service.replies = [claude("Hi")] * 2
    assert post(service.url + "/something/else?x=")[0] == 200 and len(calls()) == 3


def test_httpx_on_top_of_aiohttp_counts_once(service):
    aiohttp = package("aiohttp")

    class Transport(httpx.AsyncBaseTransport):
        async def handle_async_request(self, request):
            async with aiohttp.ClientSession() as s, s.post(str(request.url), data=request.content) as r:
                return httpx.Response(r.status, headers={"content-type": r.headers["content-type"]}, content=await r.read())

    async def go():
        async with httpx.AsyncClient(transport=Transport()) as c:
            return await c.post(service.url + "/v1/messages", json={"messages": QUESTION})

    service.replies = [claude("Hi")]
    runtoon.start()
    assert asyncio.run(go()).status_code == 200 and [c.reply.text for c in calls()] == ["Hi"]


# Amazon Bedrock


def frame(kind, data):
    """One event of an Amazon stream, with the checksums that boto3 looks at."""
    head = b"".join(bytes([len(k)]) + k.encode() + b"\7" + struct.pack(">H", len(v)) + v.encode() for k, v in ((":event-type", kind), (":content-type", "application/json"), (":message-type", "event")))
    body = json.dumps(data).encode()
    start = struct.pack(">II", 16 + len(head) + len(body), len(head))
    start += struct.pack(">I", zlib.crc32(start))
    return start + head + body + struct.pack(">I", zlib.crc32(start + head + body))


USAGE = {"inputTokens": 100, "outputTokens": 20, "totalTokens": 120}
CALL = {"toolUse": {"toolUseId": "t1", "name": "read_file", "input": {"path": "a"}}}
CONVERSE = 200, JSON, {"output": {"message": {"role": "assistant", "content": [{"text": "Hi there"}, CALL]}}, "stopReason": "tool_use", "usage": USAGE}
CONVERSE_STREAM = 200, "application/vnd.amazon.eventstream", b"".join(frame(k, d) for k, d in [
    ("messageStart", {"role": "assistant"}),
    ("contentBlockDelta", {"contentBlockIndex": 0, "delta": {"reasoningContent": {"text": "Hm."}}}),
    ("contentBlockDelta", {"contentBlockIndex": 1, "delta": {"text": "Hi "}}),
    ("contentBlockDelta", {"contentBlockIndex": 1, "delta": {"text": "there"}}),
    ("contentBlockStart", {"contentBlockIndex": 2, "start": {"toolUse": {"toolUseId": "t1", "name": "read_file"}}}),
    ("contentBlockDelta", {"contentBlockIndex": 2, "delta": {"toolUse": {"input": '{"path": "a"}'}}}),
    ("messageStop", {"stopReason": "tool_use"}),
    ("metadata", {"usage": USAGE}),
])  # fmt: skip
CLAUDE_STREAM = 200, "application/vnd.amazon.eventstream", b"".join(frame("chunk", {"bytes": base64.b64encode(json.dumps(e).encode()).decode()}) for e in EVENTS)


@pytest.fixture
def bedrock(service, monkeypatch):
    boto3 = package("boto3")
    from botocore.config import Config

    for name in ("AWS_PROFILE", "AWS_BEARER_TOKEN_BEDROCK"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("AWS_CONFIG_FILE", "none")
    monkeypatch.setenv("AWS_SHARED_CREDENTIALS_FILE", "none")
    return boto3.client("bedrock-runtime", endpoint_url=service.url, region_name="us-east-1", aws_access_key_id="a", aws_secret_access_key="b", config=Config(retries={"total_max_attempts": 1}))


def seen(ask, service, reply):
    """What a call gives with and without a recording."""
    service.replies = [reply, reply]
    plain = ask()
    runtoon.start()
    assert ask() == plain
    [call] = calls()
    assert (call.asked, call.reply.text, [(t.name, t.args) for t in call.reply.tools]) == ("hi", "Hi there", [("read_file", '{"path": "a"}')])
    return call


def test_converse(service, bedrock):
    ask = {"modelId": MODEL, "messages": [{"role": "user", "content": [{"text": "hi"}]}]}
    assert seen(lambda: bedrock.converse(**ask)["output"], service, CONVERSE).reply.tokens == 120
    assert seen(lambda: list(bedrock.converse_stream(**ask)["stream"]), service, CONVERSE_STREAM).reply.tokens == 120
    service.replies = [CONVERSE]
    bedrock.converse(modelId=MODEL, messages=[*ask["messages"], {"role": "assistant", "content": [CALL]}, {"role": "user", "content": [{"toolResult": {"toolUseId": "t1", "content": [{"text": "no such file"}], "status": "error"}}]}])
    assert calls()[0].reply.tools[0].ok is False


def test_claude_on_bedrock(service, bedrock):
    ask = {"modelId": MODEL, "body": json.dumps({"anthropic_version": "bedrock-2023-05-31", "messages": QUESTION})}
    seen(lambda: bedrock.invoke_model(**ask)["body"].read(), service, claude("Hi there", [("t1", "read_file", {"path": "a"})]))
    seen(lambda: list(bedrock.invoke_model_with_response_stream(**ask)["body"]), service, CLAUDE_STREAM)
    service.replies = [(403, JSON, {"message": "no access"})]
    with pytest.raises(bedrock.exceptions.ClientError, match="no access"):
        bedrock.invoke_model(**ask)
    assert "no access" in calls()[1].error


def test_which_addresses_are_models():
    claude_body = {"anthropic_version": "x", "messages": []}
    vertex = "/v1/projects/p/locations/l/publishers/anthropic/models/claude-haiku-4-5@20251001"
    assert _wire.api_kind(f"{vertex}:rawPredict", claude_body) == _wire.api_kind(f"{vertex}:streamRawPredict", claude_body) == "anthropic"
    assert _wire.request_model(f"{vertex}:rawPredict", claude_body) == "claude-haiku-4-5@20251001"
    assert _wire.api_kind("/v1/projects/p/models/other:rawPredict", {"messages": []}) is None and not _wire.is_model_path("/v1/models/count-tokens:rawPredict")
    assert _wire.request_model("/model/arn%3Aaws%3A1234%3Ainference-profile%2Fmine/converse", {}) == "mine"


@pytest.mark.parametrize("where", ["bedrock", "vertex"])
@pytest.mark.parametrize("stream", [False, True])
def test_the_clients_of_the_anthropic_package(service, where, stream):
    package("boto3" if where == "bedrock" else "google.auth")
    sdk = package("anthropic")
    if where == "bedrock":
        client = sdk.AnthropicBedrock(base_url=service.url, aws_region="us-east-1", aws_access_key="a", aws_secret_key="b", max_retries=0)
    else:
        client = sdk.AnthropicVertex(base_url=service.url, region="global", project_id="p", access_token="t", max_retries=0)

    def ask():
        reply = client.messages.create(model=MODEL, max_tokens=9, messages=QUESTION, stream=stream)
        return [e.model_dump() for e in reply] if stream else reply.model_dump()

    seen(ask, service, (CLAUDE_STREAM if where == "bedrock" else STREAM) if stream else claude("Hi there", [("t1", "read_file", {"path": "a"})]))


def test_two_threads_load_a_package_at_once():
    seen = []
    _hooks._late.busy = True
    try:
        t = threading.Thread(target=lambda: seen.append(_hooks._late.busy))
        t.start()
        t.join()
    finally:
        _hooks._late.busy = False
    assert seen == [False]
