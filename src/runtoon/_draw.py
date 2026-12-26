"""Draws an outline as one animated SVG: no scripts, no fonts, no links, so it plays anywhere an image does."""

from __future__ import annotations

import hashlib
import math
import re
from html import escape

from . import _art as art
from ._run import ENDINGS, Beat, Outline

W, H, FLOOR_Y, STATION_Y, BAR_Y = 960, 500, 392, 326, 408
FONT = "cartoon,'Nunito','Quicksand','Segoe UI',system-ui,sans-serif"
MAX_BEATS = 40
EASE, OUT, STEP = "ease-in-out", "ease-out", "step-end"


def seconds(s: float) -> str:
    if s < 10:
        return f"{s:.1f} s"
    if s < 90:
        return f"{s:.0f} s"
    if s < 5400:
        return f"{s / 60:.0f} min"
    return f"{s / 3600:.1f} h"


def count(n: int, one: str, many: str = "") -> str:
    return f"{n:,} {one if n == 1 else many or one + 's'}"


def big(n: int) -> str:
    return f"{n / 1e9:.1f}B" if n >= 1e9 else f"{n / 1e6:.1f}M" if n >= 1e6 else f"{n / 1e3:.0f}k" if n >= 1e5 else f"{n:,}"


def text(x: float, y: float, s: str, size: float, fill: str = art.INK, anchor: str = "start", extra: str = "") -> str:
    clean = re.sub(r"[^\x20-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]", " ", s)
    return f'<text x="{x:g}" y="{y:g}" font-size="{size:g}" fill="{fill}" text-anchor="{anchor}"{extra}>{escape(clean)}</text>'


def fit(s: str, size: float, width: float, each: float = 0.6) -> str:
    room = int(width / (size * each))
    return s if len(s) <= room else s[: max(1, room - 1)].rstrip(" _-.") + "…"


def two_lines(name: str, size: float, width: float) -> list[str]:
    if fit(name, size, width) == name:
        return [name]
    parts = re.findall(r"[^\s_.-]+[\s_.-]*|[\s_.-]+", name)
    if len(parts) == 1:
        parts = re.findall(r"[A-Z]?[^A-Z]+|[A-Z]+", name)
    best = min(range(1, len(parts)), key=lambda i: abs(len("".join(parts[:i])) - len(name) / 2), default=0)
    lines = ["".join(parts[:best]), "".join(parts[best:])] if best else [name]
    return [fit(line.strip(), size, width) for line in lines]


class Film:
    """Collects keyframes. Every track runs for the whole film, so they stay in step and one can be moved to any moment."""

    def __init__(self) -> None:
        self.tracks: dict[str, list[tuple[float, str, str]]] = {}

    def at(self, track: str, t: float, css: str, ease: str = EASE) -> None:
        """At this moment the track looks like this. The easing is for the way to the next moment."""
        self.tracks.setdefault(track, []).append((t, css, ease))

    def css(self, prefix: str, total: float) -> str:
        out = []
        for name, keys in self.tracks.items():
            keys = sorted(keys, key=lambda k: k[0])
            kept: list[tuple[float, str, str]] = []
            for i, k in enumerate(keys):
                if 0 < i < len(keys) - 1 and keys[i - 1][1] == k[1] == keys[i + 1][1]:
                    continue
                kept.append(k)
            if kept[0][0] > 0:
                kept.insert(0, (0, kept[0][1], STEP))
            kept.append((total, kept[-1][1], STEP))
            frames, used = [], -1.0
            for t, css, ease in kept:
                p = min(100.0, max(t / total * 100, used + 0.002))
                used = p
                frames.append(f"{p:.3f}%{{{css};animation-timing-function:{ease}}}")
            out.append(f"@keyframes {prefix}{name}{{{''.join(frames)}}}.{prefix}{name}{{animation:{prefix}{name} {total:.2f}s infinite}}")
        return "".join(out)


def loops(prefix: str) -> str:
    """The font, and the small movements that never stop."""
    return (
        f"@font-face{{font-family:cartoon;src:local('Arial Rounded MT Bold');font-weight:100 900}}"
        f"@keyframes {prefix}bob{{50%{{transform:translateY(-3px)}}}}.{prefix}bob{{animation:{prefix}bob 1.1s ease-in-out infinite}}"
        f"@keyframes {prefix}blink{{0%,94%,100%{{transform:scaleY(1)}}97%{{transform:scaleY(.1)}}}}.{prefix}blink{{transform-origin:0 -105px;animation:{prefix}blink 3.7s infinite}}"
        f"@keyframes {prefix}dot{{50%{{transform:translateY(-6px)}}}}.{prefix}dot{{animation:{prefix}dot .7s ease-in-out infinite}}"
        f"@keyframes {prefix}cloud{{from{{transform:translateX(0)}}to{{transform:translateX(130px)}}}}.{prefix}cloud{{animation:{prefix}cloud 24s linear infinite}}"
    )


def squeeze(beats: tuple[Beat, ...]) -> list[Beat]:
    """A long run is told in fewer beats: neighbours are joined, and a joined beat says which steps it covers."""
    out = list(beats)
    size = math.ceil(len(out) / MAX_BEATS)
    if size < 2:
        return out
    joined = []
    for i in range(0, len(out), size):
        g = out[i : i + size]
        joined.append(Beat(sum(b.think for b in g), tuple(u for b in g for u in b.uses), sum(b.work for b in g), g[-1].clock, g[-1].tokens, sum(b.asks for b in g), any(b.failed for b in g), g[0].first, g[-1].last))
    return joined


def draw(o: Outline) -> tuple[str, list[tuple[int, int, float]], float]:
    """The SVG, the moment at which each beat starts as (first step, last step, second), and the length in seconds."""
    beats = squeeze(o.beats)
    slow = _film(o, beats, 1.0)
    if slow[2] <= 32:
        return slow
    still = 6.0  # the start and the end aren't sped up
    return _film(o, beats, max(0.12, (30 - still) / (slow[2] - still)))


def _film(o: Outline, beats: list[Beat], pace: float) -> tuple[str, list[tuple[int, int, float]], float]:
    film = Film()
    at = film.at
    prefix = "c" + hashlib.sha256(repr(o).encode()).hexdigest()[:6]
    cls = lambda name: f' class="{prefix}{name}"'
    n = len(o.signs)
    left = 150.0
    gap = min(200.0, (W - left - 20) / max(1, n))
    spots = [left + gap * (i + 0.5) + (W - left - 20 - gap * n) / 2 for i in range(n)]
    steps_total = o.beats[-1].last if o.beats else 0
    timed = bool(o.beats and o.beats[-1].clock)  # a copied session can have the same time on every line

    # The bar at the bottom: lines of text on a roll, moved to show one at a time.
    rolls: dict[str, list[str]] = {"say": [], "step": [], "clock": [], "tokens": []}

    def show(roll: str, t: float, line: str) -> None:
        lines = rolls[roll]
        if not lines or lines[-1] != line:
            lines.append(line)
            at(roll, t, f"transform:translateY({-60 * (len(lines) - 1)}px)", STEP)

    x, now, spin = 74.0, 0.0, 0.0
    seen = [0] * n
    marks: list[tuple[int, int, float]] = []

    def face(t: float, mood: str) -> None:
        for m in art.MOUTHS:
            at(f"m{m}", t, f"opacity:{int(m == mood)}", STEP)

    def go(t: float, to: float, dur: float) -> None:
        nonlocal x, spin
        lean = 7 if to > x else -7
        at("x", t, f"transform:translateX({x:.1f}px)")
        spin += (to - x) / 18 * 57.3
        at("x", t + dur, f"transform:translateX({to:.1f}px)")
        at("wheel", t + dur, f"transform:rotate({spin:.0f}deg)")
        at("lean", t, "transform:rotate(0deg)", OUT)
        at("lean", t + dur * 0.3, f"transform:rotate({lean}deg)")
        at("lean", t + dur * 0.75, f"transform:rotate({lean * 0.6:.1f}deg)")
        at("lean", t + dur, "transform:rotate(0deg)")
        x = to

    def work(t: float, i: int, dur: float) -> None:
        bounces = 3 if pace > 0.6 else 1
        for k in range(bounces):
            at(f"s{i}", t + dur * k / bounces, "transform:scale(1,1)", OUT)
            at(f"s{i}", t + dur * (k + 0.5) / bounces, "transform:scale(1.05,.93)", EASE)
        at(f"s{i}", t + dur, "transform:scale(1,1)")
        at(f"h{i}", t, "opacity:1", STEP)
        at(f"h{i}", t + dur + 0.25 * pace, "opacity:0", STEP)

    def pop(t: float, i: int, ok: bool | None, many: int, dur: float) -> None:
        if ok is not None:
            name = f"{'t' if ok else 'f'}{i}"
            at(name, t, "opacity:0;transform:translateY(14px) scale(.2)", OUT)
            at(name, t + dur * 0.35, "opacity:1;transform:translateY(0) scale(1.15)")
            at(name, t + dur * 0.5, "opacity:1;transform:translateY(0) scale(1)", STEP)
            at(name, t + dur, "opacity:0;transform:translateY(14px) scale(.2)", STEP)
        seen[i] += many
        at(f"n{i}", t, f"transform:translateY({-30 * len(totals[i])}px)", STEP)
        totals[i].append(seen[i])

    totals: list[list[int]] = [[] for _ in o.signs]
    for i in range(n):
        at(f"n{i}", 0, "transform:translateY(30px)", STEP)
        at(f"s{i}", 0, "transform:scale(1,1)")
        at(f"h{i}", 0, "opacity:0", STEP)
    at("wheel", 0, "transform:rotate(0deg)")
    at("bubble", 0, "opacity:0;transform:scale(.3)", STEP)
    at("huh", 0, "opacity:0", STEP)
    at("dots", 0, "opacity:1", STEP)
    at("board", 0, "opacity:0;transform:scale(.6)", STEP)
    at("party", 0, "opacity:0", STEP)
    at("cover", 0, "transform:scaleX(1)", STEP)
    face(0, "calm")
    show("say", 0, o.title)
    show("step", 0, count(steps_total, "step"))
    show("clock", 0, "0.0 s" if timed else "")
    show("tokens", 0, "0 tokens")
    x = -60.0
    go(0, 74.0, 1.0)
    now = 1.3

    for k, b in enumerate(beats):
        marks.append((b.first, b.last, now))
        show("step", now, f"Step {b.last:,} of {steps_total:,}")
        # Think
        dur = min(1.7, 0.75 + 0.3 * math.log2(1 + b.think)) * pace
        joined = b.first != b.last
        show("say", now, "Working" if joined else f"Thinks about {b.asks} things at once" if b.asks > 1 else f"Thinks for {seconds(b.think)}" if timed else "Thinks")
        at("bubble", now, "opacity:0;transform:scale(.3)", OUT)
        at("bubble", now + min(0.2, dur * 0.3), "opacity:1;transform:scale(1)", STEP)
        if b.failed and not joined:
            at("dots", now + dur * 0.5, "opacity:0", STEP)
            at("huh", now + dur * 0.5, "opacity:1", STEP)
            face(now + dur * 0.5, "sad")
            show("say", now + dur * 0.5, "Asked the AI and got an error")
            dur += 0.7 * pace
            at("dots", now + dur, "opacity:1", STEP)
            at("huh", now + dur, "opacity:0", STEP)
        now += dur
        at("bubble", now, "opacity:0;transform:scale(.3)", STEP)
        face(now, "calm")
        # Act
        by_sign: dict[int, list[bool | None]] = {}
        for u in b.uses:
            by_sign.setdefault(u.sign, []).append(u.ok)
        fine = {i: False if False in oks else True if True in oks else None for i, oks in by_sign.items()}
        if by_sign:
            busiest = max(by_sign, key=lambda i: len(by_sign[i]))
            apart = len(by_sign) > 1 and not joined
            if apart:
                show("say", now, f"Uses {len(b.uses)} tools at once")
                go_t, work_t = 0.55 * pace, 0.7 * pace
                for d, i in enumerate(by_sign):
                    rest, dy = x + 26 * (d - (len(by_sign) - 1) / 2), STATION_Y - 128 - (FLOOR_Y - 190)
                    at(f"d{d}", now, "opacity:0;transform:translate(0,0)", STEP)
                    at(f"d{d}", now + 0.01, f"opacity:1;transform:translate({rest:.0f}px,0)", EASE)
                    at(f"d{d}", now + go_t, f"opacity:1;transform:translate({spots[i]:.0f}px,{dy}px)", STEP)
                    at(f"d{d}", now + go_t + work_t, f"opacity:1;transform:translate({spots[i]:.0f}px,{dy}px)", EASE)
                    at(f"d{d}", now + 2 * go_t + work_t, f"opacity:1;transform:translate({rest:.0f}px,0)", STEP)
                    at(f"d{d}", now + 2 * go_t + work_t + 0.01, "opacity:0;transform:translate(0,0)", STEP)
                now += go_t
                end = now + work_t + go_t
            else:
                many = len(by_sign[busiest])
                name = o.signs[busiest].name
                times = f" {many} times" if many > 1 else ""
                show("say", now, f"Uses {name}{' and more' if joined and len(by_sign) > 1 else times}")
                to = spots[busiest] - 62
                if abs(to - x) > 1:
                    dur = (0.35 + 0.5 * abs(to - x) / 600) * pace
                    go(now, to, dur)
                    now += dur
                work_t = 0.75 * pace
                end = now + work_t + 0.3 * pace
            for i in by_sign:
                work(now, i, work_t)
            now += work_t
            for i, oks in by_sign.items():
                pop(now, i, fine[i], len(oks), max(0.35, 1.0 * pace))
            bad = sum(ok is False for oks in by_sign.values() for ok in oks)
            if bad:
                face(now, "sad")
                if not joined:
                    show("say", now, f"{bad} of {len(b.uses)} didn't work" if apart else f"{o.signs[busiest].name} didn't work" + (f" {bad} of {len(b.uses)} times" if len(b.uses) > 1 else ""))
            elif True in fine.values():
                face(now, "happy")
            now = end
        show("clock", now, seconds(b.clock) if timed else "")
        show("tokens", now, big(b.tokens) + " tokens")
        at("cover", now, f"transform:scaleX({1 - (k + 1) / len(beats):.4f})", STEP)

    # The end
    done = o.ending == "done"
    board_x = 520.0
    home = board_x - 262
    if beats:
        show("step", now, "The end")
    show("say", now, o.title)
    dur = 0.4 + 0.5 * abs(home - x) / 600
    go(now, home, dur)
    now += dur
    face(now, ENDINGS[o.ending][1])
    at("board", now, "opacity:0;transform:scale(.6)", OUT)
    at("board", now + 0.25, "opacity:1;transform:scale(1.05)")
    at("board", now + 0.4, "opacity:1;transform:scale(1)", STEP)
    if done:
        at("party", now + 0.2, "opacity:1", STEP)
        for k in range(4):
            at(f"p{k}", now + 0.2, "transform:translate(0,-60px) rotate(0deg)", OUT)
            at(f"p{k}", now + 2.2 + k * 0.35, f"transform:translate({(-1) ** k * 18}px,{BAR_Y - 30}px) rotate({(-1) ** k * 200}deg)", STEP)
    total = now + 5.0

    svg = _scene(o, beats, film, prefix, cls, spots, gap, rolls, totals, home, spin, board_x, total)
    return svg, marks, total


def _scene(o, beats, film, prefix, cls, spots, gap, rolls, totals, home, spin, board_x, total) -> str:  # type: ignore[no-untyped-def]
    """Everything is drawn as it stands at the end, so an image viewer that doesn't animate still shows the result."""
    out = []
    put = out.append
    uses = o.uses
    bad = sum(u.ok is False for u in uses)
    errors = sum(b.failed for b in o.beats)
    steps = o.beats[-1].last if o.beats else 0
    clock = o.beats[-1].clock if o.beats else 0.0
    head, mood = ENDINGS[o.ending]
    facts = [count(steps, "step") + (f" in {seconds(clock)}" if clock else "")]
    if uses:
        known = all(u.ok is not None for u in uses)
        facts.append(count(len(uses), "tool use") + (f", {bad} went wrong" if bad else ", all fine" if known and mood != "sad" else ""))
    else:
        facts.append("no tools used")
    if errors:
        facts.append(count(errors, "error") + " from the AI service")

    # The room
    put(f'<rect width="{W}" height="{H}" fill="{art.WALL}"{art.NONE}/>')
    put(art.rect(0, 250, W, 90, art.WALL2, 0, art.NONE))
    put(art.path(f"M0 250h{W}", extra=' stroke-width="3" stroke="#86bfc4"'))
    put(art.rect(-5, 334, W + 10, 90, art.FLOOR, 0))
    put(art.path(f"M0 362h{W}M0 390h{W}M120 336l-24 26M330 336l-10 26M560 336l6 26M800 336l18 26M210 362l-24 28M470 362v28M690 362l12 28M900 362l26 28", extra=f' stroke="{art.FLOOR2}" stroke-width="3"'))
    put(f'<g transform="translate(74 34)">{art.rect(-46, 0, 92, 116, art.WHITE, 8)}<clipPath id="{prefix}w"><rect x="-38" y="8" width="76" height="100" rx="4"/></clipPath><g clip-path="url(#{prefix}w)">{art.rect(-38, 8, 76, 100, "#7cc7f2", 4, art.NONE)}{art.circle(20, 34, 12, art.YELLOW, art.NONE)}<g class="{prefix}cloud">{art.path("M-40 66c-14 0-14-18-2-19 1-14 22-16 25-3 16-2 17 22 2 22z", art.WHITE, art.NONE)}</g></g>{art.path("M0 8v100M-38 58h76")}</g>')
    if len(o.signs) < 5:
        put(f'<g transform="translate({W - 44} {STATION_Y + 8})">{art.PLANT}</g>')

    # The stations and their signs
    size = 17.0 if gap > 125 else 15.0
    for i, s in enumerate(o.signs):
        wide = gap - 14
        lines = two_lines(s.name, size, wide - 16)
        tall = 18 + 20 * len(lines)
        half = min(wide, max(len(line) for line in lines) * size * 0.6 + 26) / 2
        put(f'<g transform="translate({spots[i]:.1f} 0)">')
        put(art.path(f"M{-half + 12:.0f} 0v92M{half - 12:.0f} 0v92", extra=art.THIN))
        put(f'<g transform="translate(0 {STATION_Y})"><ellipse cx="0" cy="3" rx="52" ry="8" fill="{art.INK}" opacity=".18" stroke="none"/><g{cls(f"s{i}")}>{art.STATIONS[s.kind]}</g></g>')
        put(art.rect(-half, 90, 2 * half, tall, art.PAPER, 8))
        put(f'<rect x="{-half:.1f}" y="90" width="{2 * half:.1f}" height="{tall}" rx="8" fill="{art.YELLOW}" opacity="0"{cls(f"h{i}")}/>')
        for j, line in enumerate(lines):
            put(text(0, 90 + 15 + 20 * j + size * 0.52, line, size, anchor="middle", extra=art.NONE))
        if totals[i]:
            chip = 28 + 9 * len(str(totals[i][-1]))
            put(f'<svg x="{half - chip + 10:.1f}" y="72" width="{chip}" height="26" overflow="hidden"><g{cls(f"n{i}")} style="transform:translateY({-30 * (len(totals[i]) - 1)}px)">')
            put("".join(f'<g transform="translate(0 {30 * j})">{art.rect(1.5, 1.5, chip - 3, 23, art.BLUE, 11, art.THIN)}{text(chip / 2, 18.5, f"×{c}", 15, art.WHITE, "middle", art.NONE)}</g>' for j, c in enumerate(totals[i])))
            put("</g></svg>")
        for name, mark in (("t", art.TICK), ("f", art.CROSS)):
            if f"{name}{i}" in film.tracks:
                put(f'<g transform="translate(34 {STATION_Y - 116})"><g{cls(f"{name}{i}")} opacity="0">{mark}</g></g>')
        put("</g>")

    # The board at the end
    put(f'<g transform="translate({board_x} 236)"><g{cls("board")}>')
    put(art.path("M-90 120l-12 34M90 120l12 34", extra=' stroke-width="8"'))
    put(art.rect(-190, -88, 380, 214, "#d99a5b", 16) + art.rect(-174, -72, 348, 182, art.WHITE, 8))
    put(text(0, -22, head, 46 if len(head) < 12 else 36, {"happy": art.GREEN, "sad": art.BAD, "calm": art.BLUE}[mood], "middle", art.NONE))
    top = 14 if len(facts) == 2 else 8
    for j, fact in enumerate(facts):
        put(text(0, top + 28 * j, fact, 21, anchor="middle", extra=art.NONE))
    put(text(0, 96, "made with runtoon", 14, "#6b7690", "middle", art.NONE))
    put("</g></g>")

    # The robot
    put(f'<g{cls("x")} style="transform:translateX({home}px)"><g transform="translate(0 {FLOOR_Y})">')
    put(f'<ellipse cx="0" cy="1" rx="34" ry="6" fill="{art.INK}" opacity=".2" stroke="none"/>')
    put(f'<g{cls("lean")}><g class="{prefix}bob">{art.ROBOT_BACK}{art.ROBOT}<g class="{prefix}blink">{art.EYES}</g>')
    for m, mouth in art.MOUTHS.items():
        put(f'<g{cls(f"m{m}")} opacity="{int(m == mood)}">{mouth}</g>')
    put(f'{art.ARM}</g><g transform="translate(0 -18)"><g{cls("wheel")} style="transform:rotate({spin:.0f}deg)">{art.WHEEL}</g></g></g>')
    put(f'<g transform="translate(44 -158)"><g{cls("bubble")} opacity="0">{art.circle(-6, 16, 5, art.WHITE, art.THIN)}{art.path("M14 8c-18 0-18-26 0-28 2-22 40-24 46-6 24-4 28 34 2 34z", art.WHITE)}')
    put(f'<g{cls("dots")}>' + "".join(f'<circle cx="{24 + 14 * j}" cy="-11" r="4.5" fill="{art.INK}" stroke="none" class="{prefix}dot" style="animation-delay:{j * 0.18:.2f}s"/>' for j in range(3)) + "</g>")
    put(f'<g{cls("huh")} opacity="0">{text(38, -1, "?!", 28, art.BAD, "middle", art.NONE)}</g></g></g></g></g>')
    for d in range(len(o.signs)):
        if f"d{d}" in film.tracks:
            put(f'<g transform="translate(0 {FLOOR_Y - 190})"><g{cls(f"d{d}")} opacity="0">{art.DRONE}</g></g>')
    if o.ending == "done":
        colors = (art.RED, art.YELLOW, art.BLUE, art.PINK, art.PURPLE, art.GREEN)
        put(f'<g{cls("party")} opacity="0"{art.NONE}>')
        for k in range(4):
            bits = "".join(f'<rect x="{(j * 173 + k * 61) % W}" y="{(j * 47 + k * 23) % 90 - 70}" width="9" height="15" rx="2" fill="{colors[(j + k) % 6]}" transform="rotate({(j * 40 + k * 25) % 90} {(j * 173 + k * 61) % W} {(j * 47 + k * 23) % 90 - 70})"/>' for j in range(9))
            put(f'<g{cls(f"p{k}")}>{bits}</g>')
        put("</g>")

    # The bar
    put(f'<rect x="-5" y="{BAR_Y}" width="{W + 10}" height="{H - BAR_Y + 5}" fill="{art.INK}"/>')
    def roll(name: str, x: float, y: float, w: float, size: float, fill: str, anchor: str = "start") -> None:
        lines = rolls[name]
        inner = "".join(text({"start": 0, "end": w}[anchor], 30 + 60 * j, fit(line, size, w, 0.56), size, fill, anchor) for j, line in enumerate(lines))
        put(f'<svg x="{x}" y="{y}" width="{w}" height="40" overflow="hidden"{art.NONE}><g{cls(name)} style="transform:translateY({-60 * (len(lines) - 1)}px)">{inner}</g></svg>')
    roll("say", 24, BAR_Y + 10, 510, 26, art.WHITE)
    roll("step", 530, BAR_Y + 11, 196, 17, "#b9c6e6", "end")
    roll("clock", 730, BAR_Y + 11, 66, 17, "#b9c6e6", "end")
    roll("tokens", 800, BAR_Y + 11, 136, 17, "#b9c6e6", "end")
    if beats:
        cell = (W - 48) / len(beats)
        cells = []
        for k, b in enumerate(beats):
            oks = [u.ok for u in b.uses]
            wide, x = cell - 3, 24 + cell * k + 1.5
            color = art.BAD if b.failed and not oks else art.GREEN if True in oks else art.YELLOW
            cells.append(f'<rect x="{x:.1f}" y="{BAR_Y + 60}" width="{wide:.1f}" height="14" rx="{min(5, cell / 4):.1f}" fill="{color}"/>')
            if False in oks:  # as much red as there was trouble
                part = max(4.0, wide * oks.count(False) / len(oks))
                cells.append(f'<rect x="{x + wide - part:.1f}" y="{BAR_Y + 60}" width="{part:.1f}" height="14" rx="{min(5, cell / 4):.1f}" fill="{art.BAD}"/>')
        put(f'<g{art.NONE}>{"".join(cells)}<g transform="translate({W - 24} 0)"><g{cls("cover")} style="transform:scaleX(0)"><rect x="{48 - W}" y="{BAR_Y + 58}" width="{W - 48}" height="18" fill="{art.INK}" opacity=".78"/></g></g></g>')

    names = ", ".join(s.name for s in o.signs)
    label = f"{o.title}. {head}{'' if head.endswith('!') else '.'} {', '.join(facts)}." + (f" Tools: {names}." if names else "")
    calm = f"@media (prefers-reduced-motion:reduce){{.{prefix} *{{animation:none!important}}}}"
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}" role="img" aria-label="{escape(label)}" class="{prefix}">'
        f"<title>{escape(label)}</title><style>{loops(prefix)}{film.css(prefix, total)}{calm}</style>"
        f'<clipPath id="{prefix}r"><rect width="{W}" height="{H}" rx="20"/></clipPath>'
        f'<g clip-path="url(#{prefix}r)" stroke="{art.INK}" stroke-width="4" stroke-linecap="round" stroke-linejoin="round" font-family="{FONT}" font-weight="700">{"".join(out)}</g></svg>\n'
    )

