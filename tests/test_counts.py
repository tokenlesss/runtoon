"""What runtoon counts, for people who turned that on. How counting works is tested in test_usage.py."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from test_record import ask, claude
from test_sessions import claude_lines, codex_lines, write

import runtoon
from runtoon import __main__, _usage


@pytest.fixture
def store(tmp_path):
    return tmp_path / "config" / "runtoon" / "usage"


@pytest.fixture
def person(monkeypatch):
    """Someone at a terminal who answers the question."""

    def answer(text):
        monkeypatch.setattr(_usage, "_someone_is_there", lambda: True)
        monkeypatch.setattr("builtins.input", lambda prompt: text)
        return _usage.command(["on"])

    return answer


def test_off_means_nothing_is_stored(store, service):
    service.answer = lambda body: claude("Hi")
    runtoon.start()
    ask(service, [])
    runtoon.stop()
    _usage.count({"runs": 1})
    assert Path("cartoon.svg").exists() and not store.parent.exists()


def test_every_kind_of_cartoon_holds_only_known_names_and_numbers(person, store, service, capsys, tmp_path):
    service.answer = lambda body: claude("a private answer", [("t", "private_tool", {})])
    person("yes")
    runtoon.start(title="A private title", tool_names=False, private_page=False)
    ask(service, [{"role": "user", "content": "a private question"}])
    one = runtoon.stop()
    runtoon.start()
    runtoon.stop()  # nothing to draw
    a, b = write(tmp_path / "private.jsonl", claude_lines()), write(tmp_path / "b.jsonl", codex_lines("/private"))
    runtoon.from_session(a)
    runtoon.race({"Private name": one, "B": b})
    counts = [json.loads(x)["counts"] for x in (store / "counts").read_text(encoding="utf-8").splitlines()]
    assert counts == [
        {"runs": 1, "own_title": 1, "hidden_names": 1, "no_page": 1, "anthropic": 1},
        {"empty": 1},
        {"sessions": 1, "claude_code": 1},
        {"races": 1, "racers": 2, "codex": 1},
    ]
    assert "rivate" not in (store / "counts").read_text(encoding="utf-8")
    capsys.readouterr()
    assert _usage.command([]) == 0
    shown = capsys.readouterr().out
    report = json.loads(shown[shown.index("{") : shown.rindex("}") + 1])
    assert set(report) == {"package", "version", "python", "system", "counts"} and report["counts"]["racers"] == 2


def test_the_command(store, monkeypatch, capsys):
    monkeypatch.setattr("sys.argv", ["runtoon", "usage"])
    assert __main__.main() == 0 and "Usage counts are off" in capsys.readouterr().out and not store.exists()


def test_every_name_the_code_counts_is_explained():
    source = "".join(p.read_text("utf-8") for p in Path(runtoon.__file__).parent.glob("*.py") if p.name != "_usage.py")
    assert all(f'"{name}"' in source for name in _usage.COUNTS)


def test_a_program_that_is_killed_was_counted(person, store, service, tmp_path):
    """And each thing only once, however often it is used."""
    service.answer = lambda body: claude("Hi")
    person("y")
    script = """
import runtoon, os, sys, httpx2
runtoon.start()
for path in ("/v1/messages", "/v1/messages", "/api/chat"):
    httpx2.post(sys.argv[1] + path, json={"messages": []})
os._exit(9)
"""
    p = subprocess.run([sys.executable, "-c", script, service.url], cwd=tmp_path, timeout=30, check=False, env={**os.environ, "PYTHONPATH": str(Path(runtoon.__file__).parent.parent)})
    lines = [json.loads(x)["counts"] for x in (store / "counts").read_text(encoding="utf-8").splitlines()]
    assert p.returncode == 9 and not Path("cartoon.svg").exists() and lines == [{"runs": 1, "anthropic": 1}, {"ollama": 1}]
