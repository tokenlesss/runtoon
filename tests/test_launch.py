"""`runtoon run`: the programs here know nothing about runtoon."""

import os
import subprocess
import sys
from pathlib import Path

import pytest
from test_record import claude

import runtoon
from runtoon import __main__, _launch

SRC = str(Path(runtoon.__file__).parent.parent)
AGENT = """
import sys, httpx2
def ask(url):
    return httpx2.post(url + "/v1/messages", json={"messages": [{"role": "user", "content": "a private question"}]}).json()
"""


@pytest.fixture
def run(service, tmp_path):
    service.answer = lambda body: claude("a private answer")

    def go(program, *options, python=(), args=(), **env):
        Path("my_agent.py").write_text(AGENT + program, encoding="utf-8")
        command = [sys.executable, "-m", "runtoon", "run", *options, sys.executable, *python, "my_agent.py", service.url, *args]
        return subprocess.run(command, cwd=tmp_path, env={**os.environ, "PYTHONPATH": SRC, **env}, capture_output=True, encoding="utf-8", timeout=60, check=False)

    return go


def test_a_program_that_knows_nothing(run):
    p = run("ask(sys.argv[1]); print(sys.argv[2:], 'runtoon' in dir()); sys.exit(3)", "-o", "docs/x.svg", "--title", "Says hi", args=("-o", "mine", "--title"))
    assert p.returncode == 3 and p.stdout == "['-o', 'mine', '--title'] False\n"
    svg, page = Path("docs/x.svg").read_text(encoding="utf-8"), Path("docs/.runtoon/x.html").read_text(encoding="utf-8")
    assert "Says hi" in svg and "private" not in svg and "a private answer" in page and p.stderr.count("runtoon:") == 1 and "1 step" in p.stderr


def test_a_program_that_breaks(run):
    p = run("ask(sys.argv[1]); raise ValueError('out of ideas')")
    assert p.returncode == 1 and "ValueError: out of ideas" in p.stderr and "sitecustomize" not in p.stderr
    assert ">It broke<" in Path("cartoon.svg").read_text(encoding="utf-8") and "ValueError: out of ideas" in Path(".runtoon/cartoon.html").read_text(encoding="utf-8")


@pytest.mark.parametrize("start", ["", "import runtoon; runtoon.start(); "])
def test_a_program_that_breaks_too_early(run, start):
    p = run(start + "1/0")
    assert p.returncode == 1 and p.stderr.count("runtoon: ") == 1 and "ended with an error before it asked a model" in p.stderr and "no model calls" not in p.stderr


def test_every_program_gets_its_own_cartoon(run):
    p = run("""
import subprocess
ask(sys.argv[1])
if len(sys.argv) < 3:
    subprocess.run([sys.executable, "-c", "print('no agent here')"])
    subprocess.run([sys.executable, __file__, sys.argv[1], "helper"])
""")
    assert p.returncode == 0 and p.stderr.count("safe to share") == 2 and "no model calls" not in p.stderr
    assert sorted(x.name for x in Path().glob("*.svg")) == ["cartoon-2.svg", "cartoon.svg"]


def test_the_program_has_the_last_word(run):
    p = run("import runtoon; runtoon.start('own.svg', title='My own'); ask(sys.argv[1])")
    assert p.returncode == 0 and "My own" in Path("own.svg").read_text(encoding="utf-8") and not Path("cartoon.svg").exists()
    p = run("import runtoon; runtoon.race({'A': lambda: ask(sys.argv[1]), 'B': lambda: ask(sys.argv[1])})")
    assert p.returncode == 0 and Path("race.svg").exists() and "no model calls" not in p.stderr


def test_no_cartoon_and_why(run, monkeypatch, capfd):
    p = run("import subprocess; subprocess.run([sys.executable, '-c', ''])")
    assert p.returncode == 0 and p.stderr.count("no model calls seen") == 1
    assert "didn't start a Python program" in run("", python=("-I",)).stderr
    p = run("ask(sys.argv[1])", RUNTOON="off")
    assert p.returncode == 0 and p.stderr == "" and not Path("cartoon.svg").exists()
    assert _launch.main(["no-such-command"]) == 127 and "no command 'no-such-command'" in capfd.readouterr().err


def test_another_sitecustomize_still_runs(run, tmp_path):
    (tmp_path / "theirs").mkdir()
    (tmp_path / "theirs" / "sitecustomize.py").write_text("import builtins; builtins.theirs = 'it ran'", encoding="utf-8")
    p = run("ask(sys.argv[1]); import sitecustomize; print(theirs, sitecustomize.__file__)", PYTHONPATH=os.pathsep.join((SRC, str(tmp_path / "theirs"))))
    assert p.stdout.startswith("it ran ") and "theirs" in p.stdout and Path("cartoon.svg").exists()


def test_uvx_puts_its_own_python_first(tmp_path, monkeypatch):
    """It has no httpx in it, so the program can't be meant to run there."""
    seen = {}

    class Child:
        def __init__(self, command, env):
            seen.update(command=command, path=env["PATH"])

        def wait(self):
            return -9

    own = str(Path(sys.executable).parent)
    monkeypatch.setenv("PATH", os.pathsep.join((own, "/usr/bin")))
    monkeypatch.setattr(_launch.shutil, "which", lambda name, path: name)
    monkeypatch.setattr(_launch.subprocess, "Popen", Child)
    monkeypatch.setattr(_launch.signal, "signal", lambda *a: None)
    assert _launch.main(["python", "x.py"]) == 137 and seen["path"].split(os.pathsep)[0] == own
    monkeypatch.setattr(_launch._hooks, "can_record", lambda: False)
    monkeypatch.setenv("VIRTUAL_ENV", str(tmp_path))
    _launch.main(["python", "x.py"])
    assert seen == {"command": ["python", "x.py"], "path": "/usr/bin"}
    monkeypatch.setenv("VIRTUAL_ENV", sys.prefix)  # installed in the person's own environment, with nothing to record in it
    _launch.main(["python", "x.py"])
    assert seen["path"].split(os.pathsep)[0] == own


@pytest.mark.skipif(sys.platform == "win32", reason="the browser can't be a script there")
def test_open_in_the_browser(run, tmp_path):
    browser = tmp_path / "browser"
    browser.write_text(f'#!/bin/sh\necho "$1" >> "{tmp_path}/opened"\n', encoding="utf-8")
    browser.chmod(0o755)
    run("ask(sys.argv[1])", BROWSER=str(browser))
    assert not Path("opened").exists()
    run("ask(sys.argv[1])", "--open", BROWSER=str(browser))
    assert Path("opened").read_text(encoding="utf-8").strip() == (tmp_path / ".runtoon/cartoon.html").resolve().as_uri()


@pytest.mark.skipif(sys.platform == "win32", reason="Windows ends a program at once, without telling it")
def test_a_program_that_is_killed(run):
    p = run("ask(sys.argv[1]); import os, signal; os.kill(os.getpid(), signal.SIGTERM); print('still here')")
    assert p.returncode == 128 + 15 and p.stdout == "" and "1 step" in p.stderr and Path("cartoon.svg").exists()
    p = run("ask(sys.argv[1]); import os; os._exit(4)", "-o", "b.svg")
    early = run("import os, signal; os.kill(os.getpid(), signal.SIGTERM)", "-o", "c.svg")
    assert early.returncode == 128 + 15 and "stopped before it asked a model" in early.stderr
    assert p.returncode == 4 and "cut off before the cartoon could be drawn" in p.stderr and "no model calls" not in p.stderr


def test_a_file_without_python_in_front(run, tmp_path):
    run("pass")
    go = lambda *words: subprocess.run([sys.executable, "-m", "runtoon", *words], cwd=tmp_path, env={**os.environ, "PYTHONPATH": SRC, "PATH": os.pathsep.join([str(Path(sys.executable).parent), os.environ["PATH"]])}, capture_output=True, encoding="utf-8", timeout=60, check=False)
    Path("hello.py").write_text("import sys; print('hello', sys.argv[1:])", encoding="utf-8")
    assert go("run", "hello.py", "--fast").stdout == "hello ['--fast']\n"
    p = go("run", "gone.py")
    assert p.returncode == 127 and "there is no file 'gone.py' here" in p.stderr


@pytest.mark.parametrize(("words", "better"), [
    (["python", "my_agent.py", "--fast"], "runtoon run python my_agent.py --fast"),
    (["my_agent.py"], "runtoon run my_agent.py"),
    (["uv", "run", "my_agent.py"], "runtoon run uv run my_agent.py"),
    (["demos"], "runtoon demo"),
    (["vidoe", "docs/run.svg"], "runtoon video docs/run.svg"),
])
def test_what_to_type_instead(monkeypatch, capsys, words, better):
    monkeypatch.setattr(sys, "argv", ["runtoon", *words])
    assert __main__.main() == 2 and capsys.readouterr().err.rstrip().endswith(better)
