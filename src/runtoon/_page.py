"""The private page: the cartoon with everything that was said beside it."""

from __future__ import annotations

import json
from importlib import resources
from typing import Any

from ._draw import count, seconds
from ._keys import beginning, hide_keys
from ._run import Outline, Run, plain_name

_LONG, _ALL = 20_000, 6_000_000  # characters kept of one text, and about how many in all


def _clip(text: str | None, secrets: tuple[str, ...], most: int) -> str:
    text = (text or "").strip()
    shown = beginning(text, most, secrets)
    return shown if len(text) <= most else f"{shown}\n... ({len(text) - most:,} more characters)"


def page(run: Run, o: Outline, svg: str, marks: list[tuple[int, int, float]], total: float) -> str:
    calls = sorted(run.calls, key=lambda c: c.start)
    steps: list[dict[str, Any]] = []
    i, asked = 0, None
    texts = sum(3 + 2 * len(c.reply.tools) for c in calls)
    most = max(200, min(_LONG, _ALL // max(1, texts)))
    for b in o.beats:
        group = calls[i : i + b.asks]
        i += b.asks
        tools = [t for c in group for t in c.reply.tools]
        names = list(dict.fromkeys(plain_name(t.name) for t in tools))
        tokens = sum(c.reply.tokens for c in group)
        facts = [f"thought for {seconds(b.think)}"]
        if tools:
            facts.append(f"tools took {seconds(b.work)}")
        if tokens:
            facts.append(count(tokens, "token"))
        shown = []
        for c in group:
            new = c.asked if c.asked != asked else ""  # every request repeats the question
            asked = c.asked
            shown.append({"asked": _clip(new, c.secrets, most), "said": _clip(c.reply.text, c.secrets, most), "error": _clip(c.error, c.secrets, most), "cut": c.reply.cut, "tools": [{"name": plain_name(t.name), "args": _clip(t.args, c.secrets, most), "result": _clip(t.result, c.secrets, most), "ok": t.ok} for t in c.reply.tools]})
        title = "Got an error" if b.failed else "Used " + ", ".join(names[:3]) + (f" and {len(names) - 3} more" if len(names) > 3 else "") if names else "Answered"
        steps.append({"title": title, "facts": ", ".join(facts), "bad": b.failed or any(t.ok is False for t in tools) or any(c.reply.cut for c in group), "calls": shown})
    if run.why and steps:
        secrets = tuple({s for c in calls for s in c.secrets})
        steps[-1]["ended"] = hide_keys(run.why, secrets)[-_LONG:].strip()  # the end of a traceback says the most
    return _fill(svg, {"title": o.title, "marks": marks, "total": total, "steps": steps})


def race_page(title: str, svg: str, total: float) -> str:
    return _fill(svg, {"title": title, "marks": [], "total": total, "steps": []})


def _fill(svg: str, values: dict[str, Any]) -> str:
    data = json.dumps(values, ensure_ascii=False)
    for a, code in (("<", "\\u003c"), (">", "\\u003e"), ("&", "\\u0026"), ("\u2028", "\\u2028"), ("\u2029", "\\u2029")):
        data = data.replace(a, code)
    files = resources.files(__package__)
    template = files.joinpath("page.html").read_text("utf-8").replace("__FILM__", files.joinpath("film.js").read_text("utf-8"))
    before, rest = template.split("__SVG__")
    middle, after = rest.split("__DATA__")
    return before + svg + middle + data + after
