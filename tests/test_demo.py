import sys
import tomllib
from pathlib import Path

import pytest

import runtoon
from runtoon import __main__, _demo
from runtoon._draw import draw
from runtoon._run import outline

PICTURE = Path(__file__).parent.parent / "docs" / "cartoon.svg"


@pytest.mark.skipif(not PICTURE.exists(), reason="the packed source has no pictures")
def test_the_picture_in_the_readme_is_the_demo():
    assert draw(outline(_demo.run(), _demo.TITLE))[0] == PICTURE.read_text(encoding="utf-8")


def test_the_demo(monkeypatch, capsys):
    opened = []
    monkeypatch.setattr("webbrowser.open", opened.append)
    monkeypatch.setenv("BROWSER", "x")
    monkeypatch.setattr(sys, "argv", ["runtoon", "demo"])
    assert __main__.main() == 0 and opened == [(Path.cwd() / ".runtoon/demo.html").as_uri()]
    out, page = capsys.readouterr().out, Path(".runtoon/demo.html").read_text(encoding="utf-8")
    assert "Done! 6 steps in 12 s, 7 tool uses, 1 went wrong." in out and "runtoon run python my_agent.py" in out
    assert "Hotel Example" in page and "Hotel Example" not in Path("demo.svg").read_text(encoding="utf-8")
    monkeypatch.setattr(sys, "argv", ["runtoon", "demo", "--no-open", "-o", "x/y.svg"])
    assert __main__.main() == 0 and Path("x/y.svg").exists() and len(opened) == 1


def test_the_version_is_the_same_everywhere():
    root = Path(__file__).parent.parent
    version = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
    assert runtoon.__version__ == version and f"\n## {version} (" in (root / "CHANGELOG.md").read_text(encoding="utf-8")
