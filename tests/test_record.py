"""What gets recorded, with plain HTTP calls in each API's format."""

import asyncio
import json
import os
import signal
import subprocess
import sys
import threading
from pathlib import Path

import httpx2
import pytest

import runtoon
from runtoon import _record
from runtoon._run import outline

JSON, SSE = "application/json", "text/event-stream"


def claude(text="", tools=(), tokens=(100, 10)):
    content = [{"type": "text", "text": text}] if text else []
    content += [{"type": "tool_use", "id": i, "name": n, "input": a} for i, n, a in tools]
    return 200, JSON, {"type": "message", "id": "m", "role": "assistant", "model": "claude-haiku-4-5", "content": content, "stop_reason": "tool_use" if tools else "end_turn", "stop_sequence": None, "usage": {"input_tokens": tokens[0], "output_tokens": tokens[1]}}


def sse(*events, done=False):
    return 200, SSE, ("".join((f"event: {e['type']}\n" if "type" in e else "") + f"data: {json.dumps(e)}\n\n" for e in events) + ("data: [DONE]\n\n" if done else "")).encode()


def result(i, text, bad=False):
    return {"role": "user", "content": [{"type": "tool_result", "tool_use_id": i, "content": text, "is_error": bad}]}


def ask(service, messages, path="/v1/messages", **kw):
    return httpx2.post(service.url + path, json={"model": "claude-haiku-4-5", "messages": messages}, headers={"x-api-key": "secret-key-123456"}, **kw)


def recorded():
    run = _record.current
    runtoon.stop()
    return outline(run, "t"), run


def test_a_run_from_start_to_end(service, capsys):
    service.replies = [claude("Looking", [("a", "read_file", {"path": "x"})]), claude("", [("b", "read_file", {"path": "y"}), ("c", "web_search", {"q": "z"})]), claude("All done")]
    runtoon.start(title="My run")
    m = [{"role": "user", "content": "hi"}]
    ask(service, m)
    m += [result("a", "no such file", bad=True)]
    ask(service, m)
    m += [result("b", "text"), result("c", "found")]
    ask(service, m)
    o = outline(_record.current, "My run")
    c = runtoon.stop()
    assert [s.name for s in o.signs] == ["read_file", "web_search"] and [s.kind for s in o.signs] == ["cabinet", "globe"]
    assert [[(u.sign, u.ok) for u in b.uses] for b in o.beats] == [[(0, False)], [(0, True), (1, True)], []]
    assert o.ending == "done" and o.beats[-1].tokens == 330
    assert c.path == Path("cartoon.svg").absolute() and c.steps == 3 and c._repr_svg_() == c.path.read_text(encoding="utf-8")
    assert "3 steps, 2 tools" not in c.svg and "3 steps in" in c.svg and "My run" in c.svg
    err = capsys.readouterr().err
    assert str(c.path) in err and c.private_page.as_uri() in err


def test_reused_ids_and_repeated_history(service):
    """Some local models call every tool "call_0", and each request repeats all the older results."""
    def reply(text="", calls=()):
        return 200, JSON, {"model": "llama", "choices": [{"message": {"content": text, "tool_calls": [{"id": "call_0", "function": {"name": n, "arguments": "{}"}} for n in calls]}}], "usage": {"prompt_tokens": 5, "completion_tokens": 1}}
    service.replies = [reply(calls=["one"]), reply(calls=["two"]), reply("end")]
    runtoon.start()
    m = [{"role": "user", "content": "go"}]
    for text in ("first fine", "Error: second is not", None):
        ask(service, m, "/v1/chat/completions")
        m += [{"role": "assistant", "tool_calls": [{"id": "call_0"}]}, {"role": "tool", "tool_call_id": "call_0", "content": text}]
    _, run = recorded()
    assert [(t.name, t.result, t.ok) for c in run.calls for t in c.reply.tools] == [("one", "first fine", True), ("two", "Error: second is not", False)]


def test_openai_responses_with_previous_id(service):
    out = [{"type": "web_search_call", "id": "ws", "status": "completed", "action": {"query": "q"}}, {"type": "function_call", "call_id": "f1", "name": "add", "arguments": '{"a": 1}'}]
    service.replies = [(200, JSON, {"model": "gpt-5-mini", "output": out, "usage": {"input_tokens": 9, "output_tokens": 1}}), (200, JSON, {"model": "gpt-5-mini", "output": [{"type": "message", "content": [{"type": "output_text", "text": "2"}]}], "usage": {}})]
    runtoon.start()
    httpx2.post(service.url + "/v1/responses", json={"model": "gpt-5-mini", "input": "1+1?"})
    httpx2.post(service.url + "/v1/responses", json={"model": "gpt-5-mini", "previous_response_id": "r", "input": [{"type": "function_call_output", "call_id": "f1", "output": "2"}]})
    o, run = recorded()
    assert [(s.name, s.kind) for s in o.signs] == [("web_search", "globe"), ("add", "calculator")]
    assert [u.ok for u in o.uses] == [True, True] and run.calls[1].reply.text == "2"


def test_gemini(service):
    service.replies = [(200, JSON, {"modelVersion": "gemini-3", "candidates": [{"content": {"parts": [{"functionCall": {"name": "get_time", "args": {}}}]}}], "usageMetadata": {"promptTokenCount": 7}}), sse({"candidates": [{"content": {"parts": [{"text": "It's "}]}}]}, {"candidates": [{"content": {"parts": [{"text": "noon"}]}}], "usageMetadata": {"promptTokenCount": 8, "candidatesTokenCount": 2}})]
    runtoon.start()
    first = {"role": "user", "parts": [{"text": "time?"}]}
    httpx2.post(service.url + "/v1beta/models/gemini-3:generateContent", json={"contents": [first]})
    httpx2.post(service.url + "/v1beta/models/gemini-3:streamGenerateContent?alt=sse", json={"contents": [first, {"role": "user", "parts": [{"functionResponse": {"name": "get_time", "response": {"result": "12:00"}}}]}]})
    o, run = recorded()
    assert run.calls[0].reply.tools[0].ok is True and run.calls[1].reply.text == "It's noon" and o.beats[-1].tokens == 17


def test_ollama(service):
    """Its own format: one JSON object on each line, and results without an id."""
    def lines(*messages):
        return 200, "application/x-ndjson", "".join(json.dumps({"model": "m", "message": m, "done": False}) + "\n" for m in messages).encode() + b'{"model": "m", "message": {"content": ""}, "done": true, "prompt_eval_count": 100, "eval_count": 10}\n'

    calls = {"role": "assistant", "content": "", "tool_calls": [{"function": {"name": n, "arguments": {"x": 1}}} for n in ("add", "search")]}
    service.replies = [lines(calls), lines({"content": "All "}, {"content": "done"})]
    runtoon.start()
    m = [{"role": "user", "content": "go"}]
    ask(service, m, "/api/chat")
    ask(service, [*m, calls, {"role": "tool", "content": "Error: no"}, {"role": "tool", "content": "found"}], "/api/chat")
    o, run = recorded()
    assert [(s.name, u.ok) for s, u in zip(o.signs, o.uses, strict=True)] == [("add", False), ("search", True)]
    assert run.calls[1].reply.text == "All done" and run.calls[0].reply.tools[0].args == '{"x": 1}' and o.beats[-1].tokens == 220


def test_streams_reach_the_program_unchanged(service):
    events = [{"type": "message_start", "message": {"model": "claude-haiku-4-5", "usage": {"input_tokens": 5}}}, {"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}}, {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": "Héllo"}}, {"type": "content_block_start", "index": 1, "content_block": {"type": "tool_use", "id": "t", "name": "look", "input": {}}}, {"type": "content_block_delta", "index": 1, "delta": {"type": "input_json_delta", "partial_json": '{"q": 1}'}}, {"type": "message_delta", "usage": {"output_tokens": 3}}, {"type": "message_stop"}]
    service.replies = [sse(*events)] * 3
    plain = ask(service, []).content
    runtoon.start()
    with httpx2.stream("POST", service.url + "/v1/messages", json={"messages": []}) as r:
        assert b"".join(r.iter_bytes()) == plain

    async def main():
        async with httpx2.AsyncClient() as c, c.stream("POST", service.url + "/v1/messages", json={"messages": []}) as r:
            return b"".join([x async for x in r.aiter_bytes()])

    assert asyncio.run(main()) == plain
    _, run = recorded()
    assert [(c.reply.text, c.reply.tools[0].args, c.reply.tokens) for c in run.calls] == [("Héllo", '{"q": 1}', 8)] * 2


def test_model_errors_and_no_connection(service):
    service.replies = [(529, JSON, {"error": {"message": "busy"}}), claude("ok")]
    runtoon.start()
    assert ask(service, []).status_code == 529
    ask(service, [])
    with pytest.raises(httpx2.ConnectError):
        httpx2.post("http://127.0.0.1:9/v1/messages", json={"messages": []})
    o, run = recorded()
    assert [b.failed for b in o.beats] == [True, False, True] and o.ending == "crashed"
    assert "busy" in run.calls[0].error and "ConnectError" in run.calls[2].error


def test_asked_at_the_same_moment_is_one_step(service):
    service.answer, service.delay = lambda body: claude("x"), 0.2
    runtoon.start()

    async def main():
        async with httpx2.AsyncClient() as c:
            await asyncio.gather(*(c.post(service.url + "/v1/messages", json={"messages": []}) for _ in range(5)))

    asyncio.run(main())
    ask(service, [])
    o, _ = recorded()
    assert [b.asks for b in o.beats] == [5, 1] and o.beats[-1].tokens == 660
    assert o.beats[-1].clock < 1.5  # five at once don't count five times


def test_one_picture_per_recording(service, tmp_path):
    """The rules checked in the model of a recording: one picture each, calls stay in theirs, open calls are drawn."""
    service.answer, service.delay = lambda body: claude("late"), 0.5
    runtoon.start("one.svg", private_page=False)
    t = threading.Thread(target=ask, args=(service, []))
    t.start()
    while not _record.current.calls:
        pass
    runtoon.start("two.svg", private_page=False)  # ends the first one while its call is open
    assert "To be continued" in Path("one.svg").read_text(encoding="utf-8")
    before = Path("one.svg").stat().st_mtime_ns
    t.join()
    assert not _record.current.calls and runtoon.stop() is None and not Path("two.svg").exists()
    assert Path("one.svg").stat().st_mtime_ns == before
    ask(service, [])
    assert runtoon.stop() is None and sorted(p.name for p in tmp_path.iterdir()) == ["one.svg"]


def test_a_race_runs_and_records_each_one(service, capsys):
    service.answer = lambda body: claude("Hi") if body["messages"] != "broken" else (500, JSON, {})

    async def slow():
        async with httpx2.AsyncClient() as c:
            for _ in range(2):
                await c.post(service.url + "/v1/messages", json={"messages": []})

    def breaks():
        ask(service, [])
        raise RuntimeError("out of ideas, sk-ant-" + "k3y" * 10)

    c = runtoon.race({"Quick": lambda: ask(service, []), "Slow": slow, "Broken": breaks}, title="Say hi")
    assert c.steps == 4 and c.svg.count("Not finished") == 1 and "Say hi" in c.svg and "out of ideas" not in c.svg
    err = capsys.readouterr().err
    assert "'Broken' broke: RuntimeError: out of ideas, [key hidden]" in err and "k3y" not in err
    assert _record.current is None and not Path("cartoon.svg").exists()

    async def notebook():  # there is a running loop already
        return runtoon.race({"A": slow, "B": slow})

    assert asyncio.run(notebook()).steps == 4
    with pytest.raises(ZeroDivisionError):
        runtoon.race({"A": lambda: 1 / 0, "B": slow})
    with pytest.raises(ValueError, match="no recorded run for 'A'"):
        runtoon.race({"A": lambda: None, "B": slow})
    with pytest.raises(ValueError, match="2 to 6"):
        runtoon.race({"A": slow})


def test_a_race_inside_a_recording(service):
    """The path that broke a rule in the model: the racers call start() themselves, and the first picture has to survive."""
    service.answer = lambda body: claude("Hi")
    runtoon.start("first.svg", title="The first")

    def racer():
        ask(service, [])
        runtoon.start("own.svg")
        ask(service, [])

    ask(service, [])
    c = runtoon.race({"A": racer, "B": racer})
    first = Path("first.svg").read_text(encoding="utf-8")
    assert "1 step in" in first and "The first" in first and c.steps == 2
    ask(service, [])  # not recorded any more
    assert runtoon.stop() is None and Path("first.svg").read_text(encoding="utf-8") == first and not Path("own.svg").exists()


def test_other_requests_are_left_alone(service):
    service.answer = lambda body: (200, JSON, {"fine": True})
    runtoon.start()
    assert httpx2.post(service.url + "/orders", json={"a": 1}).json() == {"fine": True}
    assert httpx2.post(service.url + "/v1/messages", json=[1]).json() == {"fine": True}  # not a model call after all
    assert ask(service, "odd").json() == {"fine": True}
    assert len(_record.current.calls) == 1


SCRIPT = """
import runtoon, sys
runtoon.start({args})
import httpx2
httpx2.post(sys.argv[1] + "/v1/messages", json={{"messages": [{{"role": "user", "content": "hi"}}]}})
{then}
"""


@pytest.mark.parametrize("args,then,says", [("", "", "Done!"), ("", "raise RuntimeError('private words')", "It broke"), ("", "raise SystemExit(3)", "Done!"), ("quiet=True", "import os; os.chdir('/')", "Done!")])
def test_the_picture_is_drawn_when_the_program_ends(service, tmp_path, args, then, says):
    service.answer = lambda body: claude("Hi")
    p = subprocess.run([sys.executable, "-c", SCRIPT.format(args=args, then=then), service.url], cwd=tmp_path, capture_output=True, text=True, env={**os.environ, "PYTHONPATH": str(Path(runtoon.__file__).parent.parent)}, timeout=30, check=False)
    svg = (tmp_path / "cartoon.svg").read_text(encoding="utf-8")
    assert says in svg and "private words" not in svg
    assert ("Traceback" in p.stderr) == ("Runtime" in then) and ("runtoon:" in p.stderr) == ("quiet" not in args)


def test_worker_processes_stay_quiet(service, tmp_path):
    service.answer = lambda body: claude("Hi")
    (tmp_path / "main.py").write_text("""
import runtoon, sys
runtoon.start()
import httpx2, multiprocessing
if __name__ == "__main__":
    httpx2.post(sys.argv[1] + "/v1/messages", json={"messages": []})
    p = multiprocessing.get_context("spawn").Process(target=print, args=("worker",))
    p.start(); p.join()
""")
    p = subprocess.run([sys.executable, "main.py", service.url], cwd=tmp_path, capture_output=True, text=True, env={**os.environ, "PYTHONPATH": str(Path(runtoon.__file__).parent.parent)}, timeout=30, check=False)
    assert "worker" in p.stdout and p.stderr.count("runtoon:") == 1 and "Done!" in (tmp_path / "cartoon.svg").read_text(encoding="utf-8")


def test_off_switch_and_nothing_to_draw(service, monkeypatch, capsys):
    runtoon.start()
    assert runtoon.stop() is None and "no model calls seen" in capsys.readouterr().err
    monkeypatch.setenv("RUNTOON", "off")
    service.answer = lambda body: claude("x")
    runtoon.start()
    ask(service, [])
    assert runtoon.stop() is None and not Path("cartoon.svg").exists()


def test_a_folder_that_cant_be_written(service, capsys):
    service.answer = lambda body: claude("x")
    Path("file").write_text("")
    runtoon.start("file/cartoon.svg")
    ask(service, [])
    assert runtoon.stop() is None and "can't write" in capsys.readouterr().err


@pytest.mark.skipif(sys.platform == "win32", reason="a program there can't send itself Ctrl-C")
def test_ctrl_c_waits_until_the_files_are_whole(service, monkeypatch):
    service.replies = [claude("x")]
    runtoon.start()
    ask(service, [])
    draw = runtoon._draw
    monkeypatch.setattr(runtoon, "_draw", lambda o: (signal.raise_signal(signal.SIGINT), draw(o))[1])
    before = signal.signal(signal.SIGINT, signal.default_int_handler)  # a shell can start tests with Ctrl-C ignored
    try:
        with pytest.raises(KeyboardInterrupt):
            runtoon.stop()
        assert signal.getsignal(signal.SIGINT) is signal.default_int_handler
    finally:
        signal.signal(signal.SIGINT, before)
    assert "</svg>" in Path("cartoon.svg").read_text(encoding="utf-8") and Path(".runtoon/cartoon.html").exists() and not list(Path().rglob("*.part"))


def test_an_error_in_a_notebook(service, monkeypatch):
    def cell(error=None):
        ask(service, [])
        if error:  # what Jupyter and Python's prompt do after they showed an error
            monkeypatch.setattr(sys, "last_value", error, raising=False)

    service.answer = lambda body: claude("x")
    monkeypatch.setattr(sys, "last_value", ValueError("from before"), raising=False)
    for cells, ending in (([None], "done"), ([ValueError("broke-zebra")], "crashed"), ([ValueError("a"), None], "done"), ([KeyboardInterrupt()], "cut")):
        runtoon.start()
        for error in cells:
            cell(error)
        o, run = recorded()
        assert o.ending == ending and ("broke-zebra" in run.why) == (ending == "crashed")


def test_the_summary_says_what_happened(service, capsys):
    service.replies = [claude("", [("a", "read_file", {})]), claude("", [("b", "read_file", {})]), (500, JSON, {"error": "secret-zebra"})]
    runtoon.start(title="Tom & <Jerry>")
    for m in ([], [result("a", "x", bad=True)], [result("a", "x", bad=True), result("b", "y")]):
        ask(service, m)
    c = runtoon.stop()
    assert c.summary.startswith("Tom & <Jerry>. It broke. 3 steps in ") and c.summary.endswith("2 tool uses, 1 went wrong, 1 error from the AI service. Tools: read_file.")
    said = capsys.readouterr().err
    assert said.startswith("runtoon: It broke. 3 steps in ") and str(c.path) in said and "zebra" not in said


SAID = "Your weekend is"


@pytest.mark.parametrize(("path", "body", "reply"), [
    ("/v1/messages", {}, {"content": [{"type": "text", "text": SAID}], "stop_reason": "max_tokens"}),
    ("/v1/messages", {"stream": True}, sse({"type": "message_start", "message": {}}, {"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": SAID}}, {"type": "message_delta", "delta": {"stop_reason": "max_tokens"}, "usage": {}}, {"type": "message_stop"})[2]),
    ("/v1/chat/completions", {}, {"choices": [{"message": {"content": SAID}, "finish_reason": "length"}]}),
    ("/v1/chat/completions", {"stream": True}, sse({"choices": [{"delta": {"content": SAID}, "finish_reason": None}]}, {"choices": [{"delta": {}, "finish_reason": "length"}]}, done=True)[2]),
    ("/v1/responses", {}, {"status": "incomplete", "incomplete_details": {"reason": "max_output_tokens"}, "output": [{"type": "message", "content": [{"type": "output_text", "text": SAID}]}]}),
    ("/v1beta/models/m:generateContent", {}, {"candidates": [{"content": {"parts": [{"text": SAID}]}, "finishReason": "MAX_TOKENS"}]}),
    ("/api/chat", {"stream": False}, {"message": {"content": SAID}, "done": True, "done_reason": "length"}),
    ("/model/m/converse", {}, {"output": {"message": {"content": [{"text": SAID}]}}, "stopReason": "max_tokens"}),
])
def test_an_answer_that_was_cut_off(service, path, body, reply):
    service.replies = [(200, SSE if isinstance(reply, bytes) else JSON, reply)]
    runtoon.start()
    httpx2.post(service.url + path, json={"messages": [], "input": "", "contents": [], **body})
    c = runtoon.stop()
    assert c.outline.ending == "length" and "Answer cut off. 1 step" in c.summary and SAID in c.private_page.read_text(encoding="utf-8")
    assert runtoon.from_session(".runtoon").outline.ending == "length"


def test_thousands_of_brackets(service):
    deep = "[" * 100_000
    service.replies = [(200, JSON, {"choices": [{"message": {"tool_calls": [{"id": "a", "function": {"name": "f", "arguments": deep}}]}}], "usage": {"prompt_tokens": 5, "completion_tokens": 1}}), claude("bye")]
    runtoon.start()
    httpx2.post(service.url + "/v1/chat/completions", json={"messages": []})
    ask(service, [result("a", deep)])
    c = runtoon.stop()
    assert c.steps == 2 and [(s.name, u.ok) for s, u in zip(c.outline.signs, c.outline.uses, strict=True)] == [("f", True)] and c.outline.beats[0].tokens == 6
