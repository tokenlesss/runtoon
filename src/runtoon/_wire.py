"""Reads the request and response formats of the common model APIs."""

from __future__ import annotations

import base64
import contextlib
import json
import re
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import unquote

JSON = dict[str, Any]


@dataclass
class ToolUse:
    name: str
    args: str = ""
    id: str = ""
    result: str | None = None
    ok: bool | None = None  # None: no result was seen
    seconds: float = 0.0


@dataclass
class Reply:
    model: str = ""
    text: str = ""
    tools: list[ToolUse] = field(default_factory=list)
    tokens: int = 0
    cut: bool = False  # it reached the limit on its length, such as max_tokens


@dataclass
class Result:
    id: str
    name: str
    text: str
    ok: bool


# Bedrock and Vertex have the name of the model in the address
_CLOUD = re.compile(r"/models?/(?!count-tokens[:/])(.+?)(?:/(?:invoke|invoke-with-response-stream|converse|converse-stream)|:(?:rawPredict|streamRawPredict))$")


def is_model_path(path: str) -> bool:
    """A quick look at the address, before anything is read."""
    return path.endswith(("/messages", "/chat/completions", "/responses", "/api/chat")) or "enerateContent" in path or bool(_CLOUD.search(path))


def is_stream(kind: str, path: str, body: JSON) -> bool:
    return bool(body.get("stream", kind == "ollama")) or path.endswith(("-stream", ":streamRawPredict")) or "streamGenerateContent" in path


def api_kind(path: str, body: Any) -> str | None:
    if not isinstance(body, dict):
        return None
    if _CLOUD.search(path) and "messages" in body:  # Claude's own form, or Amazon's, which from_amazon() turns into Claude's
        return "anthropic" if "anthropic_version" in body or not path.endswith("Predict") else None
    if "enerateContent" in path:
        return "gemini"
    if path.endswith("/messages") and "messages" in body:
        return "anthropic"
    if path.endswith("/chat/completions") and "messages" in body:
        return "chat"
    if path.endswith("/api/chat") and "messages" in body:
        return "ollama"
    if path.endswith("/responses") and ("input" in body or "previous_response_id" in body):
        return "responses"
    return None


def request_model(path: str, body: JSON) -> str:
    cloud = _CLOUD.search(path)
    if cloud:
        return unquote(cloud[1]).rsplit("/", 1)[-1]  # the last part of a long Amazon name, without the number of the account
    return str(body.get("model") or path.rsplit("/", 1)[-1].split(":", 1)[0])


def dicts(value: Any) -> list[JSON]:
    return [v for v in value if isinstance(v, dict)] if isinstance(value, list) else []


def as_json(value: Any) -> str:
    try:
        return json.dumps(json.loads(value or "{}") if isinstance(value, str) else value, ensure_ascii=False, default=str)
    except (ValueError, RecursionError):  # not JSON, or thousands of brackets inside each other
        return value if isinstance(value, str) else "(can't be shown)"


def as_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        return "\n".join(t for t in map(as_text, value) if t)
    if isinstance(value, dict):
        for k in ("text", "refusal"):
            if isinstance(value.get(k), str):
                return str(value[k])
        kind = str(value.get("type", ""))
        if "image" in kind or "audio" in kind or kind in ("document", "file", "input_file"):
            return f"[{kind}]"
        return as_json(value)
    return str(value)


_BAD = re.compile(
    r"""(?:
      [^\w{]*(?:error|exception|traceback|failed|failure|tool_use_error)\b
    | (?-i:[A-Z]\w*(?:Error|Exception))[:(]                                     # ValueError: ...
    | (?:command\s+|process\s+)?exit(?:ed)?(?:\s+with)?(?:\s+exit)?\s+(?:code|status)[:\s]+-?[1-9]
    | command\b[^\n]{0,300}\breturned\ non-zero\b
    | (?:permission|access)\b[^\n]{0,80}\bdenied\b
    | HTTP(?:/[\d.]+)?\s+[45]\d\d\b
    | \{[^{\[]*?["'](?:                                                         # JSON or a Python dict, not looking inside nested ones
          error["']\s*:(?!\s*(?:null|None|false|0\b|""|''|\[\s*\]|\{\s*\}))
        | (?:success|ok)["']\s*:\s*false\b
        | is_?error["']\s*:\s*true\b
        | (?:exit|return)_?code["']\s*:\s*-?[1-9]
        | status["']\s*:\s*["'](?:error|failed|failure)["']
      )
    )""",
    re.IGNORECASE | re.VERBOSE,
)


def looks_ok(text: str) -> bool:
    """APIs other than Anthropic's don't mark a tool result as an error, so go by how it starts."""
    return not _BAD.match(text.lstrip()[:2000])


def from_amazon(path: str, body: JSON) -> JSON:
    """The conversation in a request to Bedrock's Converse, in the form of the Anthropic API. They say the same with other names."""
    if not _CLOUD.search(path) or "anthropic_version" in body:
        return body
    return {"messages": [{"role": m.get("role"), "content": [_block(b) for b in dicts(m.get("content"))]} for m in dicts(body.get("messages"))]}


def _block(b: JSON) -> JSON:
    call, result = b.get("toolUse"), b.get("toolResult")
    if isinstance(b.get("text"), str):
        return {"type": "text", "text": b["text"]}
    if isinstance(call, dict):
        return {"type": "tool_use", "id": call.get("toolUseId"), "name": call.get("name"), "input": call.get("input")}
    if isinstance(result, dict):
        parts = [_block(p) if "json" not in p else {"type": "text", "text": as_json(p["json"])} for p in dicts(result.get("content"))]
        return {"type": "tool_result", "tool_use_id": result.get("toolUseId"), "content": parts, "is_error": result.get("status") == "error"}
    kind = next(iter(b), "unknown")  # thoughts, images and files, without what is in them
    return {"type": kind if kind != "video" else "file"}


def read_request(kind: str, body: JSON) -> tuple[str, list[Result]]:
    """The last thing the user said, and every tool result in the conversation, oldest first."""
    asked, found = "", []
    if kind == "anthropic":
        for m in dicts(body.get("messages")):
            if m.get("role") != "user":
                continue
            content = m.get("content")
            for b in dicts(content):
                if b.get("type") == "tool_result":
                    text = as_text(b.get("content"))
                    found.append(Result(str(b.get("tool_use_id")), "", text, not b.get("is_error") and looks_ok(text)))
            asked = (content if isinstance(content, str) else as_text([b for b in dicts(content) if b.get("type") != "tool_result"])) or asked
    elif kind == "chat":
        for m in dicts(body.get("messages")):
            text = as_text(m.get("content"))
            if m.get("role") == "tool":
                found.append(Result(str(m.get("tool_call_id")), "", text, looks_ok(text)))
            elif m.get("role") == "user":
                asked = text or asked
    elif kind == "ollama":
        names: list[str] = []  # results have no id, and not always a name, so they go by the order of the calls
        for m in dicts(body.get("messages")):
            text = as_text(m.get("content"))
            if m.get("role") == "assistant":
                names = [str((c.get("function") or {}).get("name")) for c in dicts(m.get("tool_calls"))]
            elif m.get("role") == "tool":
                next_one = names.pop(0) if names else ""
                found.append(Result("", str(m.get("tool_name") or m.get("name") or next_one), text, looks_ok(text)))
            elif m.get("role") == "user":
                asked = text or asked
    elif kind == "responses":
        items = body.get("input")
        asked = items if isinstance(items, str) else ""
        for m in dicts(items):
            if str(m.get("type")).endswith("_call_output"):
                text = as_text(m.get("output"))
                found.append(Result(str(m.get("call_id")), "", text, looks_ok(text)))
            elif m.get("role") == "user":
                asked = as_text(m.get("content")) or asked
    elif kind == "gemini":
        for m in dicts(body.get("contents")):
            parts = dicts(m.get("parts"))
            for p in parts:
                f = p.get("functionResponse") or p.get("function_response")
                if isinstance(f, dict):
                    response = f.get("response")
                    if isinstance(response, dict) and len(response) == 1:  # Google's package puts what a tool returned in {"result": ...}
                        response = response.get("result", response.get("output", response))
                    text = as_text(response)
                    found.append(Result(str(f.get("id") or ""), str(f.get("name")), text, looks_ok(text)))
            if m.get("role") != "model":
                asked = as_text([p for p in parts if "text" in p]) or asked
    return asked, found


def _amazon_events(raw: bytes) -> list[JSON]:
    """Amazon's own form of a stream: blocks of bytes, each with its length, some headers, and JSON. Checksums aren't checked."""
    out, at = [], 0
    while at + 16 <= len(raw):
        size, head = int.from_bytes(raw[at : at + 4], "big"), int.from_bytes(raw[at + 4 : at + 8], "big")
        if size < 16 + head or at + size > len(raw):
            break  # cut off in the middle
        headers, p, end = {}, at + 12, at + 12 + head
        while p < end:
            name, p = raw[p + 1 : p + 1 + raw[p]].decode("utf-8", "replace"), p + 1 + raw[p]
            kind, p = raw[p], p + 1
            length = {0: 0, 1: 0, 2: 1, 3: 2, 4: 4, 5: 8, 8: 8, 9: 16}.get(kind)
            if length is None:  # text or bytes, with their length in front
                length, p = int.from_bytes(raw[p : p + 2], "big"), p + 2
            headers[name], p = raw[p : p + length].decode("utf-8", "replace"), p + length
        with contextlib.suppress(ValueError, AttributeError):
            data = json.loads(raw[end : at + size - 4] or b"{}")
            if isinstance(data.get("bytes"), str):  # an event in the model's own form
                out.append(json.loads(base64.b64decode(data["bytes"])))
            else:
                out.append({headers.get(":event-type") or headers.get(":exception-type") or "": data})
        at += size
    return out


def _from_converse(events: list[JSON]) -> list[JSON]:
    """The answer of Bedrock's Converse in the form of the Anthropic API, as one message or as a stream."""

    def usage(u: Any) -> JSON:
        names = {"input_tokens": "inputTokens", "output_tokens": "outputTokens", "cache_read_input_tokens": "cacheReadInputTokens", "cache_creation_input_tokens": "cacheWriteInputTokens"}
        return {ours: u[theirs] for ours, theirs in names.items() if theirs in u} if isinstance(u, dict) else {}

    first = events[0]
    if "output" in first and "stopReason" in first:
        message = (first["output"] or {}).get("message") or {}
        return [{"content": [_block(b) for b in dicts(message.get("content"))], "stop_reason": first["stopReason"], "usage": usage(first.get("usage"))}]
    out: list[JSON] = []
    for e in events:
        kind, data = next(iter(e.items()), ("", None))
        if not isinstance(data, dict):
            continue
        n, d = data.get("contentBlockIndex"), data.get("delta") or {}
        if kind == "contentBlockStart":
            out.append({"type": "content_block_start", "index": n, "content_block": _block(data.get("start") or {"text": ""})})
        elif kind == "contentBlockDelta" and isinstance(d.get("text"), str):
            out.append({"type": "content_block_delta", "index": n, "delta": {"type": "text_delta", "text": d["text"]}})
        elif kind == "contentBlockDelta" and isinstance(d.get("toolUse"), dict):
            out.append({"type": "content_block_delta", "index": n, "delta": {"type": "input_json_delta", "partial_json": d["toolUse"].get("input") or ""}})
        elif kind == "messageStop":
            out.append({"type": "message_delta", "delta": {"stop_reason": data.get("stopReason")}})
        elif kind == "metadata":
            out.append({"type": "message_delta", "usage": usage(data.get("usage"))})
    return out or events


def _events(raw: bytes) -> list[JSON]:
    if raw[:1] == b"\0":
        return _amazon_events(raw)
    text = raw.decode("utf-8", "replace")
    if text.lstrip()[:1] in ("{", "["):
        try:
            data = json.loads(text)
        except ValueError:  # one JSON object on each line
            data = [json.loads(line) for line in text.splitlines() if line.strip()]
        return dicts(data) if isinstance(data, list) else [data]
    out = []
    for line in text.splitlines():
        if line.startswith("data:"):
            try:
                event = json.loads(line[5:])
            except (ValueError, RecursionError):
                continue
            if isinstance(event, dict):
                out.append(event)
    return out


def _num(d: Any, *keys: str) -> int:
    for k in keys:
        d = d.get(k) if isinstance(d, dict) else None
    return d if isinstance(d, int) else 0


def read_reply(kind: str, raw: bytes, streamed: bool) -> Reply:
    try:
        return _READERS[kind](_events(raw), streamed)
    except Exception:
        return Reply()


def anthropic_tokens(usage: Any) -> int:
    return sum(_num(usage, k) for k in ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens", "output_tokens"))


def anthropic_blocks(blocks: list[JSON]) -> tuple[str, list[ToolUse]]:
    """What was said and which tools were used, with the results of tools that ran on the provider's side."""
    tools = {}
    for b in blocks:
        kind = str(b.get("type"))
        if kind in ("tool_use", "server_tool_use", "mcp_tool_use"):
            tools[b.get("id")] = ToolUse(str(b.get("name")), as_json(b.get("input")), str(b.get("id")))
        elif kind.endswith("_tool_result") and b.get("tool_use_id") in tools:
            t, content = tools[b.get("tool_use_id")], b.get("content")
            t.result = as_text(content)
            t.ok = not (b.get("is_error") or (isinstance(content, dict) and str(content.get("type")).endswith("_error")))
    return "".join(str(b.get("text", "")) for b in blocks if b.get("type") == "text"), list(tools.values())


def _anthropic(events: list[JSON], streamed: bool) -> Reply:
    if events and not any("type" in e for e in events):
        events = _from_converse(events)
    if not streamed:
        m, usage, stop = events[0], events[0].get("usage"), events[0].get("stop_reason")
        blocks = dicts(m.get("content"))
    else:
        m, usage, by_index, stop = {}, {}, {}, None
        for e in events:
            t = e.get("type")
            if t == "message_start":
                m = e.get("message") or {}
                usage.update(m.get("usage") or {})
            elif t == "content_block_start":
                by_index[e.get("index")] = {**(e.get("content_block") or {}), "json": ""}
            elif t == "content_block_delta":
                b, d = by_index.setdefault(e.get("index"), {"json": ""}), e.get("delta") or {}
                if d.get("type") == "text_delta":
                    b.setdefault("type", "text")  # Amazon doesn't announce it
                    b["text"] = b.get("text", "") + d.get("text", "")
                elif d.get("type") == "input_json_delta":
                    b["json"] += d.get("partial_json", "")
            elif t == "message_delta":
                stop = (e.get("delta") or {}).get("stop_reason") or stop
                usage.update({k: v for k, v in (e.get("usage") or {}).items() if v is not None})
        blocks = [{**b, "input": b["json"] or b.get("input")} for b in by_index.values()]
    text, tools = anthropic_blocks(blocks)
    return Reply(str(m.get("model") or ""), text, tools, anthropic_tokens(usage), stop == "max_tokens")


def _chat(events: list[JSON], streamed: bool) -> Reply:
    r, parts = Reply(), {}
    for e in events:
        r.model = str(e.get("model") or r.model)
        if e.get("usage"):
            r.tokens = _num(e, "usage", "prompt_tokens") + _num(e, "usage", "completion_tokens")
        for choice in dicts(e.get("choices"))[:1]:
            m = choice.get("delta" if streamed else "message") or {}
            r.cut = r.cut or choice.get("finish_reason") == "length"
            r.text += as_text(m.get("content")) or as_text(m.get("refusal"))
            for i, c in enumerate(dicts(m.get("tool_calls"))):
                f = c.get("function") or c.get("custom") or {}
                p = parts.setdefault(c.get("index", i), {"name": "", "args": "", "id": ""})
                p["name"] += f.get("name") or ""
                p["args"] += as_text(f.get("arguments") or f.get("input"))
                p["id"] = p["id"] or c.get("id") or ""
    r.tools = [ToolUse(p["name"], as_json(p["args"]), p["id"]) for p in parts.values()]
    return r


def _responses(events: list[JSON], streamed: bool) -> Reply:
    m = {} if streamed else events[0]
    for e in events if streamed else ():
        if e.get("type") in ("response.completed", "response.incomplete", "response.failed"):
            m = e.get("response") or {}
    r = Reply(str(m.get("model") or ""), tokens=_num(m, "usage", "input_tokens") + _num(m, "usage", "output_tokens"))
    r.cut = (m.get("incomplete_details") or {}).get("reason") == "max_output_tokens"
    for item in dicts(m.get("output")):
        kind = str(item.get("type"))
        if kind == "message":
            r.text += "".join(map(as_text, dicts(item.get("content"))))
        elif kind in ("function_call", "custom_tool_call"):
            r.tools.append(ToolUse(str(item.get("name")), as_json(item.get("arguments") or item.get("input")), str(item.get("call_id"))))
        elif kind.endswith("_call") and item.get("status") in ("completed", "failed"):  # ran on the provider's side
            name = str(item.get("name") or kind.removesuffix("_call"))
            r.tools.append(ToolUse(name, as_json({k: v for k, v in item.items() if k in ("action", "queries", "code", "arguments")}), str(item.get("id")), as_text(item.get("output")), item["status"] == "completed"))
    return r


def _gemini(events: list[JSON], streamed: bool) -> Reply:
    r = Reply()
    for e in events:
        r.model = str(e.get("modelVersion") or r.model)
        for c in dicts(e.get("candidates"))[:1]:
            r.cut = r.cut or c.get("finishReason") == "MAX_TOKENS"
            for p in dicts((c.get("content") or {}).get("parts")):
                f = p.get("functionCall")
                if isinstance(f, dict):
                    r.tools.append(ToolUse(str(f.get("name")), as_json(f.get("args")), str(f.get("id") or "")))
                elif not p.get("thought"):
                    r.text += p.get("text") or ""
        u = e.get("usageMetadata")
        if u:
            r.tokens = _num(u, "promptTokenCount") + _num(u, "candidatesTokenCount") + _num(u, "thoughtsTokenCount")
    return r


def _ollama(events: list[JSON], streamed: bool) -> Reply:
    r = Reply()
    for e in events:
        m = e.get("message") or {}
        r.model = str(e.get("model") or r.model)
        r.text += as_text(m.get("content"))
        r.cut = r.cut or e.get("done_reason") == "length"
        r.tools += [ToolUse(str(f.get("name")), as_json(f.get("arguments"))) for f in (c.get("function") or {} for c in dicts(m.get("tool_calls")))]
        r.tokens += _num(e, "prompt_eval_count") + _num(e, "eval_count")
    return r


_READERS = {"anthropic": _anthropic, "chat": _chat, "responses": _responses, "gemini": _gemini, "ollama": _ollama}
