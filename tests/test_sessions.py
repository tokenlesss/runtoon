import json
import os
import shlex
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

import pytest
from test_record import ask, claude, result

import runtoon
from runtoon import __main__, _record, _sessions
from runtoon._run import outline


def at(s):
    return f"2026-12-24T10:{s // 60:02}:{s % 60:02}.000Z"


def claude_lines():
    def says(s, i, block, **kw):
        return {"type": "assistant", "timestamp": at(s), "message": {"id": i, "model": "claude-opus-5", "content": [block], "usage": {"input_tokens": 100, "output_tokens": 10}}, **kw}
    return [
        {"type": "file-history-snapshot"},
        {"type": "user", "timestamp": at(0), "message": {"role": "user", "content": "fix it"}},
        says(2, "m1", {"type": "text", "text": "Sure"}),
        says(3, "m1", {"type": "tool_use", "id": "a", "name": "Bash", "input": {"command": "ls"}}),
        says(4, "m1", {"type": "tool_use", "id": "b", "name": "Read", "input": {}}),
        {"type": "user", "timestamp": at(6), "message": {"content": [{"type": "tool_result", "tool_use_id": "a", "content": "Error: but it isn't marked as one"}]}},
        {"type": "user", "timestamp": at(7), "message": {"content": [{"type": "tool_result", "tool_use_id": "b", "content": "no", "is_error": True}]}},
        says(8, "side", {"type": "text", "text": "helper"}, isSidechain=True),
        says(9, "m2", {"type": "text", "text": "Done"}),
        {"type": "user", "timestamp": at(600), "message": {"content": "thanks"}},
        says(601, "m3", {"type": "text", "text": "Bye"}),
    ]


def codex_lines(cwd):
    def item(s, kind, **p):
        return {"type": "response_item", "timestamp": at(s), "payload": {"type": kind, **p}}
    def tokens(s, n):
        return {"type": "event_msg", "timestamp": at(s), "payload": {"type": "token_count", "info": {"last_token_usage": {"total_tokens": n}}}}
    return [
        {"type": "session_meta", "timestamp": at(0), "payload": {"cwd": cwd}},
        {"type": "turn_context", "timestamp": at(0), "payload": {"model": "gpt-5-codex"}},
        item(1, "message", role="user", content=[{"type": "input_text", "text": "fix it"}]),
        item(3, "reasoning"),
        item(4, "function_call", name="shell", arguments='{"command": "ls"}', call_id="a"),
        item(4, "web_search_call", status="completed", action={"query": "q"}),
        tokens(4, 50),
        item(6, "function_call_output", call_id="a", output="Chunk ID: x\nProcess exited with code 2\nOutput:\n"),
        item(8, "message", role="assistant", content=[{"type": "output_text", "text": "Done"}]),
        tokens(8, 60),
    ]


def write(path, lines):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(map(json.dumps, lines)) + '\n{"cut off')
    return path


def test_claude_code(tmp_path):
    o = outline(_sessions.read_session(write(tmp_path / "s.jsonl", claude_lines())), "t")
    assert [(b.think, b.work, b.tokens, len(b.uses)) for b in o.beats] == [(4, 3, 110, 2), (2, 0, 220, 0), (1, 0, 330, 0)]
    assert [u.ok for u in o.uses] == [True, False] and o.beats[-1].clock == 10  # the wait for the person doesn't count


def test_codex(tmp_path):
    run = _sessions.read_session(write(tmp_path / "s.jsonl", codex_lines("/x")))
    o = outline(run, "t")
    assert [(b.think, b.work, b.tokens) for b in o.beats] == [(3, 2, 50), (2, 0, 110)]
    assert [(s.name, s.kind) for s in o.signs] == [("shell", "computer"), ("web_search", "globe")] and [u.ok for u in o.uses] == [False, True]
    assert run.calls[1].reply.text == "Done" and run.calls[0].asked == "fix it"


@pytest.fixture
def home(tmp_path, monkeypatch):
    here = tmp_path / "my project"
    here.mkdir()
    monkeypatch.chdir(here)
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "claude"))
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / "codex"))
    return tmp_path


def test_the_newest_session_in_this_folder(home, monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["runtoon", "--title", "Fixing it"])
    assert __main__.main() == 1 and "there are no Claude Code or Codex sessions" in capsys.readouterr().err
    monkeypatch.setattr(sys, "argv", ["runtoon", "gone.jsonl"])
    assert __main__.main() == 1 and "there is no file or folder 'gone.jsonl' here" in capsys.readouterr().err
    monkeypatch.setattr(sys, "argv", ["runtoon", "--title", "Fixing it"])
    here = str(Path.cwd())
    folder = "".join(c if c.isalnum() else "-" for c in here)
    c = write(home / "claude/projects" / folder / "s.jsonl", claude_lines())
    x = write(home / "codex/sessions/2026/12/24/x.jsonl", codex_lines(here))
    other = write(home / "codex/sessions/2026/12/24/y.jsonl", codex_lines("/somewhere/else"))
    for age, p in enumerate((other, x, c)):
        os.utime(p, (1e9 - age, 1e9 - age))
    assert _sessions.newest_sessions(Path.cwd()) == [x]
    os.utime(c, (2e9, 2e9))
    assert _sessions.newest_sessions(Path.cwd()) == [c] and _sessions.newest_sessions(Path.cwd(), 5) == [x, c]
    assert __main__.main() == 0
    out = capsys.readouterr().out
    assert "cartoon.svg" in out and "3 steps" in out and "Fixing it" in Path("cartoon.svg").read_text(encoding="utf-8")


def test_a_folder_inside_the_project(home, monkeypatch, capsys):
    project = Path.cwd()
    write(home / "codex/sessions/2026/12/24/x.jsonl", codex_lines(str(project)))
    (project / "src").mkdir()
    monkeypatch.chdir(project / "src")
    monkeypatch.setattr(sys, "argv", ["runtoon"])
    assert __main__.main() == 1 and capsys.readouterr().err.rstrip().endswith(f"runtoon {shlex.quote(str(project))}")
    monkeypatch.setattr(sys, "argv", ["runtoon", str(project)])
    assert __main__.main() == 0 and Path("cartoon.svg").exists()


def test_two_sessions_race(home, monkeypatch, capsys):
    def run(*args):
        monkeypatch.setattr(sys, "argv", ["runtoon", *args])
        return __main__.main()

    here = str(Path.cwd())
    a = write(home / "claude/projects" / "".join(c if c.isalnum() else "-" for c in here) / "s.jsonl", claude_lines())
    assert run("--last", "2") == 1 and "only 1 " in capsys.readouterr().err
    b = write(home / "codex/sessions/2026/12/24/x.jsonl", codex_lines(here))
    os.utime(a, (1e9, 1e9))
    assert run("--last", "2", "-n", "Tortoise", "-n", "Hare", "-t", "Fix it") == 0
    out, svg = capsys.readouterr().out, Path("race.svg").read_text(encoding="utf-8")
    assert "race between 2 AI agents" in out and svg.index("Tortoise") < svg.index("Hare") and "Fix it" in svg
    page = Path(".runtoon/race.html").read_text(encoding="utf-8")
    assert "Sure" not in svg + page and "claude-opus" not in svg + page and "my project" not in svg + page
    assert run(str(a), str(b), "-o", "r.svg") == 0 and "Run 2" in Path("r.svg").read_text(encoding="utf-8")
    same = [{**x, "timestamp": at(5)} if "timestamp" in x else x for x in claude_lines()]
    assert run(str(a), str(write(home / "copy.jsonl", same))) == 1 and "has no times" in capsys.readouterr().err
    assert run("--last", "1", "-o", "newest.svg") == 0 and "2 steps" in capsys.readouterr().out
    for wrong in (["--last", "0"], ["--last", "2", str(a)], [str(a), str(b), "-n", "One"], [str(a), str(b), "-n", "Same", "-n", "Same"]):
        with pytest.raises(SystemExit):
            run(*wrong)


def test_an_agent_on_the_claude_agent_sdk(home, monkeypatch, capsys):
    """It runs as a program of its own, so its work is read from its session file, and only from there."""
    def line(second, entry, **message):
        when = datetime.fromtimestamp(time.time() + second, UTC).isoformat().replace("+00:00", "Z")
        return {"type": message["role"], "timestamp": when, "entrypoint": entry, "message": message}

    def answer(second, entry, i, *content):
        return line(second, entry, role="assistant", id=i, model="m", content=list(content), usage={"input_tokens": 9, "output_tokens": 1})

    folder = home / "claude/projects" / "".join(c if c.isalnum() else "-" for c in str(Path.cwd()))
    runtoon.start()
    session = [
        line(-50, "sdk-py", role="user", content="before the recording"), answer(-40, "sdk-py", "m0", {"type": "tool_use", "id": "z", "name": "Older", "input": {}}),
        line(1, "sdk-py", role="user", content="go"), answer(2, "sdk-py", "m1", {"type": "tool_use", "id": "a", "name": "Read", "input": {}}),
        line(3, "sdk-py", role="user", content=[{"type": "tool_result", "tool_use_id": "a", "content": "ok"}]), answer(4, "sdk-py", "m2", {"type": "text", "text": "Done"}),
    ]
    write(folder / "sdk.jsonl", session)
    write(folder / "mine.jsonl", [line(1, "cli", role="user", content="hi"), answer(2, "cli", "x", {"type": "tool_use", "id": "b", "name": "Unrelated", "input": {}})])
    monkeypatch.setitem(sys.modules, "claude_agent_sdk", sys)
    run = _record.current
    c = runtoon.stop()
    assert run.used == {"agent_sdk"} and c.steps == 2 and [s.name for s in c.outline.signs] == ["Read"] and [round(b.clock) for b in c.outline.beats] == [2, 3]
    runtoon.start()
    monkeypatch.setattr(_record.current, "wall", time.time() + 60)  # later, with nothing new in the file
    assert runtoon.stop() is None and "Claude Agent SDK" in capsys.readouterr().err


@pytest.mark.parametrize("lines", [[], [{"hello": 1}], [{"type": "user", "message": {"content": "hi"}}]])
def test_files_that_arent_sessions(tmp_path, lines):
    with pytest.raises(ValueError, match="session|no answers"):
        runtoon.from_session(write(tmp_path / "f.jsonl", lines))


def lookafter_lines(*end, api="anthropic", seconds=1.0):
    """As lookafter 0.4.0 writes them: a call holds only the new messages, and `keep` says how many it leaves out."""
    def call(n, at, messages, keep=0, **kw):
        return {"type": "call", "at": at, "n": n, "api": api, "model": "m-1", "after": n - 1 or None, "keep": keep, "messages": messages, "options": {}, **kw}
    def answer(n, at, text="", *tools):
        return {"type": "answer", "at": at + seconds, "n": n, "seconds": seconds, "status": 200, "model": "m-1", "text": text, "tools": [{"id": i, "name": name, "args": "{}"} for i, name in tools], "usage": {"input": 90, "output": 10, "cache_read": 0, "cache_write": 0}, "usd": None}
    results = {
        "anthropic": [{"role": "user", "content": [{"type": "tool_result", "tool_use_id": "a", "content": "Sunny"}, {"type": "tool_result", "tool_use_id": "b", "content": "no", "is_error": True}]}],
        "chat": [{"role": "tool", "tool_call_id": "a", "content": "Sunny"}, {"role": "tool", "tool_call_id": "b", "content": "Error: no"}],
        "responses": [{"type": "function_call_output", "call_id": "a", "output": "Sunny"}, {"type": "function_call_output", "call_id": "b", "output": "Error: no"}],
        "gemini": [{"role": "user", "parts": [{"functionResponse": {"name": "get_weather", "response": {"result": "Sunny"}}}, {"functionResponse": {"name": "send_mail", "response": {"error": "no"}}}]}],
        "ollama": [{"role": "tool", "tool_name": "get_weather", "content": "Sunny"}, {"role": "tool", "tool_name": "send_mail", "content": "Error: no"}],
    }[api]
    question = {"role": "user", "parts": [{"text": "a private question"}]} if api == "gemini" else {"role": "user", "content": "a private question"}
    ids = ("", "") if api in ("gemini", "ollama") else ("a", "b")
    return [
        {"type": "run", "v": 1, "at": 100.0, "id": "1", "python": "3.13", "program": "agent.py", "lookafter": "0.4.0"},
        call(1, 100.0, [question]),
        answer(1, 100.0, "", (ids[0], "get_weather"), (ids[1], "send_mail")),
        {"type": "note", "at": 101.0, "n": 1, "text": "a note"},
        {"type": "something new", "at": 101.0, "n": 1},
        call(2, 103.0, results, keep=1),
        answer(2, 103.0, "a private answer"),
        *end,
    ]


END = {"type": "end", "at": 104.0, "calls": 2}


@pytest.mark.parametrize("api", ["anthropic", "chat", "responses", "gemini", "ollama"])
def test_a_run_that_lookafter_saved(tmp_path, api):
    run = _sessions.read_session(write(tmp_path / "r.jsonl", lookafter_lines(END, api=api)))
    o = outline(run, "")
    assert [s.name for s in o.signs] == ["get_weather", "send_mail"] and [u.ok for u in o.uses] == [True, False]
    assert (o.ending, len(o.beats), o.beats[-1].tokens, o.beats[-1].clock) == ("done", 2, 200, 4.0)
    assert run.calls[0].asked == "a private question" and run.calls[1].reply.text == "a private answer" and run.used == {"lookafter"}


@pytest.mark.parametrize("end,ending,head", [
    ([{"type": "stop", "at": 104.0, "why": "loop", "text": "a private reason"}, END], "loop", "Went in circles"),
    ([{"type": "stop", "at": 104.0, "why": "day", "text": "a private reason"}, {"type": "crash", "at": 104.0, "kind": "Stopped", "text": "x", "trace": "x"}, END], "budget", "Out of budget"),
    ([{"type": "stop", "at": 104.0, "why": "calls", "text": "a private reason"}, END], "steps", "Too many steps"),
    ([{"type": "stop", "at": 104.0, "why": "not known yet", "text": "a private reason"}, END], "stopped", "Was stopped"),
    ([{"type": "crash", "at": 104.0, "kind": "ValueError", "text": "x", "trace": "ValueError: a private reason"}, END], "crashed", "It broke"),
    ([], "cut", "To be continued"),
])
def test_how_a_saved_run_ended(tmp_path, end, ending, head):
    c = runtoon.from_session(write(tmp_path / "r.jsonl", lookafter_lines(*end)))
    assert c.outline.ending == ending and f">{head}<" in c.svg and "private" not in c.svg
    page = c.private_page.read_text(encoding="utf-8")
    assert ("a private reason" in page) == bool(end) and "a private answer" in page


def test_the_lookafter_folder_stands_for_its_newest_runs(tmp_path, monkeypatch, capsys):
    def run(*args):
        monkeypatch.setattr(sys, "argv", ["runtoon", *args])
        return __main__.main()
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "none"))
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / "none"))
    runs = tmp_path / ".lookafter" / "runs"
    for i, seconds in enumerate((3.0, 1.0)):
        os.utime(write(runs / f"{i}.jsonl", lookafter_lines(END, seconds=seconds)), (1000 + i, 1000 + i))
    assert runtoon.from_session(".lookafter").outline.beats[0].think == 1.0
    assert runtoon.race({"Old": runs / "0.jsonl", "New": ".lookafter"}).steps == 4
    assert run(".lookafter", "--last", "2", "-n", "Old", "-n", "New") == 0
    out = capsys.readouterr().out
    assert "Same agent, different runs. A race between 2 AI agents" in out and "\n  New against Old: " in out
    assert run() == 1 and "give the folder .lookafter" in capsys.readouterr().err
    assert run(".lookafter", "--last", "3") == 1 and "only 2 runs in .lookafter" in capsys.readouterr().err
    with pytest.raises(SystemExit):
        run(str(runs / "0.jsonl"), "--last", "2")
    assert run(".runtoon", "--last", "2") == 1 and "no runs in .runtoon. Go to the folder" in capsys.readouterr().err
    for old in runs.iterdir():
        old.unlink()
    assert run(".lookafter") == 1 and "from version 0.4.0 on" in capsys.readouterr().err


# Runs that runtoon kept


def one_run(service, tool_names=True):
    service.replies = [claude("answer-zebra", [("a", "acme_read_file", {"path": "argument-zebra"})]), (500, "application/json", {"error": "failure-zebra"}), claude("bye")]
    runtoon.start(title="title-zebra", tool_names=tool_names)
    for m in ([{"role": "user", "content": "prompt-zebra"}], [result("a", "result-zebra", bad=True)], []):
        ask(service, m)
    return runtoon.stop()


def test_a_kept_run_draws_the_same_and_holds_no_text(service):
    c = one_run(service)
    page = c.private_page.read_text(encoding="utf-8")
    [kept] = Path(".runtoon/runs").glob("*.jsonl")
    assert "zebra" not in kept.read_text(encoding="utf-8")
    again = runtoon.from_session(".runtoon")
    assert again.private_page is None and c.private_page.read_text(encoding="utf-8") == page
    assert (again.outline.signs, again.outline.ending, again.steps) == (c.outline.signs, "done", 3)
    for a, b in zip(again.outline.beats, c.outline.beats, strict=True):
        assert (a.uses, a.tokens, a.failed) == (b.uses, b.tokens, b.failed) and a.clock == pytest.approx(b.clock, abs=0.01)
    one_run(service)
    runtoon.race(dict(zip(("Before", "After"), _sessions.find(".runtoon", 2), strict=True)))
    assert "Before" in Path("race.svg").read_text(encoding="utf-8")


def test_hidden_tool_names_stay_hidden_in_a_kept_run(service):
    one_run(service, tool_names=False)
    [kept] = Path(".runtoon/runs").glob("*.jsonl")
    assert "acme" not in kept.read_text(encoding="utf-8")


def test_only_the_newest_runs_are_kept(service):
    for _ in range(_sessions._KEEP + 2):
        service.replies = [claude("x")]
        runtoon.start(quiet=True)
        ask(service, [])
        runtoon.stop()
    assert len(list(Path(".runtoon/runs").iterdir())) == _sessions._KEEP


def test_open_in_the_browser(service, monkeypatch, tmp_path, capsys):
    seen = []
    monkeypatch.setattr("webbrowser.open", seen.append)
    monkeypatch.setenv("BROWSER", "x")
    one_run(service)
    assert not seen
    monkeypatch.setattr(sys, "argv", ["runtoon", ".runtoon", "--open"])
    assert __main__.main() == 0 and seen == [(Path.cwd() / "cartoon.svg").as_uri()]


def test_an_answer_that_was_cut_off(tmp_path):
    lines = claude_lines()
    last = next(line for line in reversed(lines) if line["type"] == "assistant" and line["message"]["content"][0]["type"] == "text")
    last["message"]["stop_reason"] = "max_tokens"
    lines = lines[: lines.index(last) + 1]
    assert runtoon.from_session(write(tmp_path / "c.jsonl", lines)).outline.ending == "length"
    lines = lookafter_lines(END)
    [line for line in lines if line["type"] == "answer"][-1]["cut_off"] = True
    assert runtoon.from_session(write(tmp_path / "b.jsonl", lines)).outline.ending == "length"


def test_a_line_with_thousands_of_brackets(tmp_path):
    path = write(tmp_path / "c.jsonl", claude_lines())
    steps = runtoon.from_session(path).steps
    path.write_text("[" * 100_000 + "\n" + path.read_text(encoding="utf-8"), encoding="utf-8")
    assert runtoon.from_session(path).steps == steps
