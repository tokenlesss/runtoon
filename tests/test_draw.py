import json
import re
import xml.etree.ElementTree as ET
from dataclasses import replace
from itertools import pairwise

import pytest

from runtoon import _race
from runtoon._art import STATIONS
from runtoon._draw import big, draw, seconds, two_lines
from runtoon._page import page
from runtoon._run import _KIND_NAMES, _KINDS, Call, Run, kind_of, outline
from runtoon._wire import Reply, ToolUse, looks_ok


def run_of(*steps, tool_seconds=0.5):
    """Each step is a list of (tool name, ok), or None for an error from the model service."""
    r, t = Run(), 0.0
    for s in steps:
        c = Call(t)
        t += 1.5
        c.end = t
        if s is None:
            c.error = "error 500"
        else:
            c.reply = Reply("m", "said", [ToolUse(n, "{}", "i", "r", ok, tool_seconds) for n, ok in s], 1000)
            t += tool_seconds * bool(s)
        r.calls.append(c)
    return r


RUNS = {
    "empty": [[]],
    "error": [None],
    "ordinary": [[("get_weather", True)], [("search", False)], [("search", True), ("send_email", True)], []],
    "no_result": [[("answer_format", None)]],
    "many_tools": [[(f"tool{chr(65 + i)}x", True) for i in range(20)], []],
    "strange_names": [[('<script>alert("x")</script>', True), ("a" * 500, True), ("", True), ("\x00\ud800", False), ("naïve_工具", True)], []],
    "long": [[("Bash", i % 7 > 0), ("Read", True)][: i % 3] for i in range(3000)],
}


def check_svg(svg):
    """Sound, safe to put on any page, and with keyframes in the right order. Returns the texts in it."""
    root = ET.fromstring(svg.encode())
    assert {e.tag.split("}")[1] for e in root.iter()} <= {"svg", "title", "style", "g", "rect", "circle", "ellipse", "path", "text", "clipPath"}
    assert not re.search(r"https?://(?!www\.w3\.org/2000/svg)|url\((?!#)|@import|\son\w+=|javascript:", svg)
    ids = [e.get("id") for e in root.iter() if e.get("id")]
    assert len(ids) == len(set(ids))
    tracks = [f for f in re.findall(r"@keyframes \w+\{((?:[\d.]+%\{[^}]*\})+)\}", svg) if "animation-timing-function" in f]
    assert len(tracks) > 10
    for frames in tracks:
        at = [float(p) for p in re.findall(r"([\d.]+)%\{", frames)]
        assert at == sorted(at) and len(at) == len(set(at)) and at[0] == 0 and at[-1] == 100
    assert "nan" not in svg and len(svg) < 350_000
    texts = [e.text or "" for e in root.iter() if e.tag.endswith("text")]
    assert all(len(t) < 60 for t in texts)
    return texts


@pytest.mark.parametrize("name", RUNS)
def test_every_picture_is_a_safe_and_sound_svg(name):
    o = outline(run_of(*RUNS[name]), 'A "title" & <more>')
    svg, marks, total = draw(o)
    check_svg(svg)
    assert 6 < total <= 33
    assert marks[0][0] == 1 and marks[-1][1] == len(o.beats) and all(a[1] + 1 == b[0] and a[2] < b[2] for a, b in pairwise(marks))


def racer(*steps, **kw):
    return outline(run_of(*steps, **kw), "")


def test_every_run_can_race():
    svg, total = _race.draw('A "race" & <more>', [(f"<{name}>", racer(*steps)) for name, steps in list(RUNS.items())[-_race.MOST:]])
    check_svg(svg)
    assert 10 < total <= 25


def test_a_run_without_times_says_nothing_about_time():
    o = racer([("Bash", True)], [], tool_seconds=0)
    o = replace(o, beats=tuple(replace(b, think=0.0, work=0.0, clock=0.0) for b in o.beats))
    texts = check_svg(draw(o)[0])
    assert "2 steps" in texts and not [t for t in texts if re.search(r"\d s$", t)]


def test_who_is_first():
    ok, no = [("run_tests", True)], [("run_tests", False)]
    quick, slow, broken = racer(ok, []), racer(no, no, ok, [], tool_seconds=2), racer(None)

    def race(**runs):
        return check_svg(_race.draw("Fix it", list(runs.items()))[0])

    t = race(Slow=slow, Quick=quick, Broken=broken)
    assert "Quick is first" in t and [x for x in t if x in _race.PLACES] == ["2nd", "1st"] and t.count("Not finished") == 1
    assert [x for x in t if "wrong" in x or x == "no errors"] == ["2 went wrong", "no errors", "1 went wrong"]
    assert "It's a tie" in race(A=quick, B=quick) and "Nobody got to the end" in race(A=broken, B=broken)


def test_the_difference_in_words():
    ok, no = [("run_tests", True)], [("run_tests", False)]
    quick, slow, broken = racer(ok, []), racer(no, no, ok, [], tool_seconds=2), racer(None)

    def compare(**runs):
        return _race.compare(list(runs.items()))

    assert compare(Before=slow, After=quick) == "After against Before: 71% less time, 2 steps fewer, 50% fewer tokens, 2 errors fewer."
    assert compare(Before=quick, After=slow) == "After against Before: 3.4 times the time, 2 steps more, 2.0 times the tokens, 2 errors more."
    assert compare(A=quick, B=quick) == "B against A: about the same time, as many steps, about as many tokens."
    assert compare(A=quick, B=broken) == compare(A=quick, B=quick, C=quick) == ""


def test_the_end_tells_what_happened():
    def end(run):
        return draw(outline(run, "t"))[0]
    ordinary = end(run_of(*RUNS["ordinary"]))
    assert "Done!" in ordinary and "4 tool uses, 1 went wrong" in ordinary and "4 steps in 7.5 s" in ordinary
    assert "all fine" in end(run_of([("a", True)], [])) and "all fine" not in end(run_of([("a", None)]))
    assert "It broke" in end(run_of([], None)) and "1 error from the AI service" in end(run_of(None, []))
    assert "no tools used" in end(run_of([]))
    cut = run_of([("a", True)], [])
    cut.calls[-1].reply.cut = True
    assert "Answer cut off" in end(cut) and "1 tool use" in end(cut) and "all fine" not in end(cut)


def test_same_run_same_picture():
    assert draw(outline(run_of(*RUNS["ordinary"]), "t")) == draw(outline(run_of(*RUNS["ordinary"]), "t"))


def test_the_page_can_hold_any_text():
    r = run_of([("read", True)], [])
    nasty = "</script><script>alert(1)</script><!-- \u2028 & ' \" \ud800"
    r.calls[0].reply.text = r.calls[0].asked = r.calls[0].reply.tools[0].result = nasty
    r.calls[1].reply.text = "x" * 30_000
    o = outline(r, "__DATA__ __SVG__")
    svg, marks, total = draw(o)
    html = page(r, o, svg, marks, total)
    assert html.count("<script") == 2 and "alert(1)</script>" not in html
    data = json.loads(html.split('id="data">')[1].split("</script>")[0])
    assert data["steps"][0]["calls"][0]["said"] == nasty.strip() and "10,000 more characters" in data["steps"][1]["calls"][0]["said"]
    assert data["title"] == "__DATA__ __SVG__"


@pytest.mark.parametrize("name,kind", [("Bash", "computer"), ("Read", "cabinet"), ("write_file", "desk"), ("WebSearch", "globe"), ("getWeather", "weather"), ("run_sql", "data"), ("sendEmail", "mail"), ("TodoWrite", "board"), ("TaskUpdate", "board"), ("Task", "friend"), ("generate_image", "easel"), ("get_stock_price", "shop"), ("create_calendar_event", "clock"), ("frobnicate", "toolbox"), ("", "toolbox")])
def test_tools_get_a_fitting_picture(name, kind):
    assert kind_of(name) == kind


def test_every_kind_has_a_picture_and_a_name():
    assert {k for k, _ in _KINDS} | {"toolbox"} == set(STATIONS) == set(_KIND_NAMES)


@pytest.mark.parametrize("text,ok", [("Error: no", False), ("  Traceback (most recent call last)", False), ('{"error": "x"}', False), ('{"error": null, "a": 1}', True), ("[ERROR] bad", False), ("errors: 0", True), ("The error rate is 3%", True), ("", True),
    ("Exit code 1\nno such file", False), ("Process exited with code 2", False), ("exit status: 127", False), ("Exit code 0", True), ("Exit code: 0\nerror: none", True),
    ("ValueError: bad city", False), ("<tool_use_error>No such file</tool_use_error>", False), ("Command '['ls']' returned non-zero exit status 1.", False), ("Permission for this action was denied.", False),
    ("HTTP 404 Not Found", False), ("HTTP 200 OK", True), ("Terror: a novel", True), ("Status: 3 open orders", True),
    ('{"success": false, "why": "x"}', False), ('{"city": "x", "ok": true}', True), ("{'status': 'error', 'reason': 'x'}", False), ('{"stdout": "", "returncode": 1}', False), ('{"exit_code": 0}', True),
    ('{"isError": true}', False), ('{"a": 1, "error": "x"}', False), ('{"a": 1, "error": []}', True), ('{"rows": [{"ok": false}], "ok": true}', True), ('{"error": 0}', True),
])
def test_results_that_look_like_errors(text, ok):
    assert looks_ok(text) is ok


def test_words_for_numbers():
    assert [seconds(s) for s in (0, 9.94, 12.4, 600, 7200)] == ["0.0 s", "9.9 s", "12 s", "10 min", "2.0 h"]
    assert [big(n) for n in (0, 99_999, 123_456, 4_200_000, 3_000_000_000)] == ["0", "99,999", "123k", "4.2M", "3.0B"]
    assert two_lines("search_hotels", 15, 100) == ["search_", "hotels"] and two_lines("readTheCalendar", 15, 100) == ["readThe", "Calendar"]
