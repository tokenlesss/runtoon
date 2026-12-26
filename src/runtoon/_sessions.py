"""Reads the session files that Claude Code and Codex keep on this computer, and the runs that lookafter and runtoon save."""

from __future__ import annotations

import contextlib
import json
import os
import shlex
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from ._run import ENDINGS, Call, Run, tool_label
from ._wire import Reply, Result, ToolUse, anthropic_blocks, anthropic_tokens, as_json, as_text, dicts, looks_ok, read_request


def _lines(path: Path) -> Iterator[dict[str, Any]]:
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            try:
                item = json.loads(line)
            except (ValueError, RecursionError):
                continue
            if isinstance(item, dict):
                yield item


def _time(item: dict[str, Any], before: float) -> float:
    try:
        return datetime.fromisoformat(str(item["timestamp"])).timestamp()
    except (KeyError, ValueError):
        return before


def read_session(path: Path) -> Run:
    for item in _lines(path):
        if item.get("type") == "run" and "lookafter" in item:
            run = _lookafter(path)
            run.used.add("lookafter")
            return run
        if item.get("type") == "kept" and "runtoon" in item:
            run = _kept(path)
            run.used.add("kept")
            return run
        if item.get("type") in ("session_meta", "response_item", "turn_context"):
            run = _codex(path)
            run.used.add("codex")
            return run
        if item.get("type") in ("user", "assistant"):
            run = _claude(path)
            run.used.add("claude_code")
            return run
    raise ValueError(f"{path.name} doesn't look like a Claude Code or Codex session, or a run that lookafter or runtoon saved")


def _claude(path: Path, since: float | None = None) -> Run:
    """With `since`, only what an agent built on the Claude Agent SDK did from that moment on."""
    run, now, asked = Run(), 0.0, ""
    seen: dict[str, tuple[Call, list[dict[str, Any]]]] = {}
    for item in _lines(path):
        message = item.get("message")
        if item.get("isSidechain") or not isinstance(message, dict) or item.get("type") not in ("user", "assistant"):
            continue
        before, now = now, _time(item, now)
        if since is not None and (now < since or item.get("entrypoint") != "sdk-py"):
            continue
        content = message.get("content")
        if item["type"] == "user":
            for b in dicts(content):
                if b.get("type") == "tool_result":
                    text = as_text(b.get("content"))
                    run.result(now, Result(str(b.get("tool_use_id")), "", text, not b.get("is_error")))
            if not item.get("isMeta"):
                asked = (content if isinstance(content, str) else as_text([b for b in dicts(content) if b.get("type") == "text"])) or asked
            continue
        if message.get("model") == "<synthetic>":
            continue
        # One answer is spread over several lines that share an id.
        key = str(message.get("id"))
        if key not in seen:
            seen[key] = (run.ask(max(before, since or 0.0) or now, asked, []), [])
        call, blocks = seen[key]
        new = dicts(content)
        blocks += new
        text, _ = anthropic_blocks(blocks)
        _, tools = anthropic_blocks(new)
        call.end, call.reply.text, call.reply.model = now, text, str(message.get("model") or "")
        call.reply.tokens = max(call.reply.tokens, anthropic_tokens(message.get("usage")))
        call.reply.tools += tools
        call.reply.cut = message.get("stop_reason") == "max_tokens"
        run.waiting += [(call, t) for t in tools if t.result is None]
    return run


def _codex(path: Path) -> Run:
    run, now, asked, model = Run(), 0.0, "", ""
    call: Call | None = None
    for item in _lines(path):
        before, now = now, _time(item, now)
        p = item.get("payload")
        if not isinstance(p, dict):
            continue
        kind = str(p.get("type"))
        if item.get("type") == "turn_context":
            model = str(p.get("model") or model)
        elif kind == "token_count" and call:  # comes at the end of each answer
            usage = (p.get("info") or {}).get("last_token_usage") or {}
            call.reply.tokens = usage.get("total_tokens") or 0
            call = None
        elif item.get("type") != "response_item":
            continue
        elif kind == "message" and p.get("role") == "user":
            asked, call = as_text(p.get("content")) or asked, None
        elif kind.endswith("_output"):
            text = as_text(p.get("output"))
            run.result(now, Result(str(p.get("call_id")), "", text, _codex_ok(text)))
        elif (kind == "message" and p.get("role") == "assistant") or kind == "reasoning" or kind.endswith("_call"):
            if call is None:
                call = run.ask(before or now, asked, [])
                call.reply = Reply(model)
            call.end = now
            if kind == "message":
                call.reply.text += as_text(p.get("content"))
            elif kind.endswith("_call"):
                name = str(p.get("name") or kind.removesuffix("_call"))
                tool = ToolUse(name, as_json(p.get("arguments") or p.get("input") or p.get("action")), str(p.get("call_id") or ""))
                call.reply.tools.append(tool)
                if tool.id:
                    run.waiting.append((call, tool))
                else:
                    tool.ok = p.get("status") == "completed"
    return run


def _codex_ok(text: str) -> bool:
    for line in text[:600].splitlines():
        if line.startswith(("Exit code: ", "Process exited with code ")):
            return line.rsplit(" ", 1)[-1] == "0"
    return looks_ok(text)


_WHERE = {"responses": "input", "gemini": "contents"}  # the conversation in a request. Elsewhere it is "messages".
_STOPS = {"loop": "loop", "money": "budget", "day": "budget", "calls": "steps"}


def _lookafter(path: Path) -> Run:
    """A run from .lookafter/runs. Each line is an event, and a call holds only the messages that are new."""
    run, asked, over = Run(), "", False
    calls: dict[Any, Call] = {}
    for item in _lines(path):
        try:
            kind, now, call = item["type"], float(item["at"]), calls.get(item.get("n"))
            if kind == "call":
                asked_now, results = read_request(item["api"], {_WHERE.get(item["api"], "messages"): item["messages"]})
                asked = asked_now or asked
                calls[item["n"]] = run.ask(now, asked, results)
                calls[item["n"]].reply.model = str(item.get("model") or "")
            elif kind == "answer" and call:
                usage = item.get("usage") or {}
                tools = [ToolUse(str(t["name"]), as_json(t.get("args") or ""), str(t.get("id") or "")) for t in dicts(item.get("tools"))]
                reply = Reply(str(item.get("model") or call.reply.model), str(item.get("text") or ""), tools, int(usage.get("input") or 0) + int(usage.get("output") or 0), bool(item.get("cut_off")))
                run.answer(call, call.start + float(item["seconds"]), reply)
            elif kind == "error" and call:
                run.fail(call, call.start + float(item["seconds"]), str(item.get("text") or ""))
            elif kind == "stop":
                run.ending, run.why = _STOPS.get(item.get("why"), "stopped"), str(item.get("text") or "")
            elif kind == "crash" and not run.ending:
                run.ending, run.why = "crashed", str(item.get("trace") or item.get("text") or "")
            elif kind == "end":
                over = True
        except (AttributeError, KeyError, TypeError, ValueError):
            continue  # a line from a newer version
    if not over and not run.ending:
        run.ending = "cut"  # it is still running, or it was killed
    return run


_KEEP = 20  # runs


def keep(run: Run, folder: Path, tool_names: bool) -> None:
    """Save the times, counts and tool names of a run, so that later runs can race it. Nothing that was said is in it."""
    first = min(c.start for c in run.calls)
    lines: list[dict[str, Any]] = [{"type": "kept", "runtoon": 1, "ending": run.ending}]
    for c in run.calls:
        tools = [[tool_label(t.name, tool_names), t.ok, round(t.seconds, 6)] for t in c.reply.tools]
        lines.append({"start": round(c.start - first, 6), "end": None if c.end is None else round(c.end - first, 6), "tokens": c.reply.tokens, "failed": bool(c.error), "cut": c.reply.cut, "tools": tools})
    folder.mkdir(parents=True, exist_ok=True)
    name = f"{datetime.now(UTC):%Y-%m-%d-%H%M%S-%f}-{os.getpid()}.jsonl"
    (folder / name).write_text("".join(json.dumps(line) + "\n" for line in lines), encoding="utf-8")
    for old in sorted(folder.glob("*.jsonl"))[:-_KEEP]:
        with contextlib.suppress(OSError):  # another program can be tidying up too
            old.unlink()


def _kept(path: Path) -> Run:
    run = Run()
    for item in _lines(path):
        if item.get("type") == "kept":
            run.ending = item["ending"] if item.get("ending") in ENDINGS else ""
            continue
        try:
            tools = [ToolUse(str(name), "", "", "", ok, float(seconds)) for name, ok, seconds in item["tools"]]
            reply = Reply("", "", tools, int(item["tokens"]), bool(item.get("cut")))
            run.calls.append(Call(float(item["start"]), "", None if item["end"] is None else float(item["end"]), reply, "error" if item["failed"] else ""))
        except (KeyError, TypeError, ValueError):
            continue  # a line from a newer version
    return run


def _claude_files(folder: Path) -> list[Path]:
    root = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude") / "projects"
    name = "".join(c if c.isalnum() and c.isascii() else "-" * (1 + (ord(c) > 0xFFFF)) for c in str(folder))
    return list(root.glob(f"{name[:200]}*/*.jsonl" if len(name) > 200 else f"{name}/*.jsonl"))


def newest_sessions(folder: Path, many: int = 1) -> list[Path]:
    """The latest Claude Code and Codex sessions that were started in this folder, oldest first."""
    changed = lambda p: p.stat().st_mtime
    codex = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex") / "sessions"
    found: list[Path] = []
    for p in sorted(codex.glob("*/*/*/*.jsonl"), key=changed, reverse=True)[:200]:
        first = next(_lines(p), {})
        if (first.get("payload") or {}).get("cwd") == str(folder):
            found.append(p)
            if len(found) == many:
                break
    return sorted(_claude_files(folder) + found, key=changed)[-many:]


def find(session: str | Path | None = None, many: int = 1) -> list[Path]:
    """The files that somebody means: a file, the newest ones in a .lookafter or .runtoon folder, or the newest sessions of this folder."""
    where = Path(session) if session else Path.cwd()
    saved = where if where.name == "runs" else where / "runs" if where.name in (".lookafter", ".runtoon") else None
    if session and not saved and not where.is_dir():
        if not where.exists():
            raise FileNotFoundError(f"there is no file or folder {str(where)!r} here.")
        return [where]
    if saved:
        found, what = sorted(saved.glob("*.jsonl"), key=lambda p: p.stat().st_mtime)[-many:], f"runs in {where}"
    else:
        found, what = newest_sessions(where.resolve(), many), f"Claude Code or Codex sessions that were started in {'that' if session else 'this'} folder"
    if len(found) == many:
        return found
    if found:
        hint = ""
    elif where.name == ".lookafter" and where.is_dir():
        hint = " lookafter saves them from version 0.4.0 on."
    elif saved:
        hint = " Go to the folder that you ran your program from."
    else:
        near = next((p for p in where.resolve().parents if p not in (Path.home(), *Path.home().parents) and newest_sessions(p)), None)
        hint = f" There are some for {near}, and this draws the newest one: runtoon {shlex.quote(str(near))}" if near else " Give the session's .jsonl file instead. For an agent of your own: runtoon run python my_agent.py. For an example: runtoon demo"
        for name in (".lookafter", ".runtoon"):
            if (where / name / "runs").is_dir():
                hint = f" For the runs of your own program there, give the folder {where / name if session else name}."
    raise FileNotFoundError((f"there are only {len(found)} {what}." if found else f"there are no {what}.") + hint)


def sdk_calls(run: Run) -> list[Call]:
    """What agents built on the Claude Agent SDK did during this recording. They run as a program of their own, which
    keeps a session file, so there are no requests to see from here. Marked "sdk-py", so an open Claude Code isn't mixed in."""
    calls = []
    for path in {p for folder in {run.folder, Path.cwd()} for p in _claude_files(folder)}:
        if path.stat().st_mtime >= run.wall - 2:
            calls += _claude(path, run.wall).calls
    for c in calls:  # from the time of day to the clock that the other calls use
        c.start += run.began - run.wall
        c.end = None if c.end is None else c.end + run.began - run.wall
    return calls
