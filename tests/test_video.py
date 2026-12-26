"""`runtoon video`: with a stand-in for the browser, and with a real one where there is one, as on GitHub's computers."""

import os
import re
import subprocess
import sys
import threading
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from runtoon import __main__, _demo, _make, _usage, _video
from runtoon._run import Run


@pytest.fixture
def picture():
    run = Run()
    run.calls = _demo.run().calls[:1]
    return _make(run, Path("cartoon.svg").absolute(), "One step", True, False).path


@pytest.fixture
def visits(monkeypatch):
    """The default browser, played by a function: it gets the page's address, and its answers go back to the command."""
    monkeypatch.setattr(_video, "find_browser", lambda: None)
    monkeypatch.setattr(_video, "_can_show", lambda: True)
    monkeypatch.setattr(_video, "_PATIENCE", 5)
    seen = []

    def plays(*answers):
        def visit(address):
            seen.append(urllib.request.urlopen(address).read().decode())
            for how, body in answers:
                urllib.request.urlopen(address + how, data=body).read()

        monkeypatch.setattr("webbrowser.open", lambda address: threading.Thread(target=visit, args=(address,)).start())
        return seen

    return plays


def command(monkeypatch, *words):
    monkeypatch.setattr(sys, "argv", ["runtoon", "video", *words])
    return __main__.main()


@pytest.mark.parametrize(("kind", "name"), [("video/mp4", "cartoon.mp4"), ("video/webm", "cartoon.webm")])
def test_your_own_browser_makes_it(picture, visits, monkeypatch, capsys, kind, name):
    seen = visits(("/at", b"0.5"), ("/done?" + kind, b"a film"))
    assert command(monkeypatch) == 0 and Path(name).read_bytes() == b"a film" and str(Path(name).absolute()) in capsys.readouterr().out
    assert "One step" in seen[0] and "</svg>" not in seen[0], "the picture is text for the page, never a part of it"


def test_it_says_where_and_counts_it(picture, visits, monkeypatch):
    counted = []
    monkeypatch.setattr(_usage, "count", counted.append)
    visits(("/done?video/mp4", b"a film"))
    assert command(monkeypatch, "cartoon.svg", "-o", "out/mine.mp4") == 0 and Path("out/mine.mp4").exists() and counted == [{"videos": 1}]


def test_when_the_browser_cannot(picture, visits, monkeypatch, capsys):
    visits(("/broke", b"no way to record one"))
    assert command(monkeypatch) == 1 and "no way to record one" in capsys.readouterr().err and not list(Path.cwd().glob("*.mp4"))
    monkeypatch.setattr(_video, "_PATIENCE", 0)
    monkeypatch.setattr("webbrowser.open", lambda address: None)
    assert command(monkeypatch) == 1 and "didn't start" in capsys.readouterr().err
    monkeypatch.setattr(_video, "_can_show", lambda: False)
    assert command(monkeypatch) == 1 and "RUNTOON_BROWSER" in capsys.readouterr().err


def test_nobody_else_gets_in():
    with _video._Studio("<svg/>", 1) as studio:
        threading.Thread(target=studio.serve_forever, daemon=True).start()
        root = f"http://127.0.0.1:{studio.server_port}"
        for address, body in ((root + "/", None), (root + "/wrong", None), (root + "/wrong/done?video/mp4", b"x"), (studio.address + "/other", b"x")):
            with pytest.raises(urllib.error.HTTPError, match="404"):
                urllib.request.urlopen(address, data=body)
        assert studio.server_address[0] == "127.0.0.1" and not studio.video and not studio.over.is_set()
        studio.shutdown()


def test_what_there_is_to_film(monkeypatch, capsys):
    assert command(monkeypatch) == 1 and "there is no cartoon.svg, race.svg or demo.svg" in capsys.readouterr().err
    Path("logo.svg").write_text("<svg xmlns='http://www.w3.org/2000/svg'/>", encoding="utf-8")
    assert command(monkeypatch, "logo.svg") == 1 and "isn't a cartoon from runtoon" in capsys.readouterr().err
    assert command(monkeypatch, "gone.svg") == 1 and "gone.svg" in capsys.readouterr().err


@pytest.mark.skipif(not _video.find_browser(), reason="there is no Chrome here")
def test_a_real_browser(picture):
    total = float(_video._LENGTH.search(picture.read_text(encoding="utf-8"))[1])
    p = subprocess.run([sys.executable, "-m", "runtoon", "video"], env={**os.environ, "PYTHONPATH": str(Path(_video.__file__).parent.parent)}, capture_output=True, encoding="utf-8", timeout=240, check=False)
    assert p.returncode == 0, p.stderr
    film = next(Path.cwd().glob("cartoon.mp4")).read_bytes()
    assert film[4:8] == b"ftyp" and film.index(b"moov") < film.index(b"mdat") and len(film) > 50_000
    if b"runtoon" in film:  # made frame by frame, and not recorded while it played
        sizes = film.index(b"stsz") + 12
        assert int.from_bytes(film[sizes : sizes + 4], "big") == round(total * 30)


def test_the_length_is_in_every_picture():
    pictures = list((Path(__file__).parent.parent / "docs").glob("*.svg"))
    assert all(re.search(_video._LENGTH, p.read_text(encoding="utf-8")) for p in pictures)
