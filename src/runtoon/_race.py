"""Draws several runs side by side as a race. Like every picture, it is drawn from outlines, which hold none of the text."""

from __future__ import annotations

import hashlib
from html import escape

from . import _art as art
from ._draw import EASE, FONT, OUT, STEP, Film, W, big, count, fit, loops, seconds, squeeze, text
from ._run import ENDINGS, Outline

MOST = 6
TOP, LANE, BAR = 14, 150, 80
FROM, GOAL = 262.0, 740.0
COLORS = (art.RED, art.BLUE, art.GREEN, art.PURPLE, art.PINK, art.YELLOW)
MEDALS = ("#ffcf33", "#cfd8e6", "#e0a06a")
PLACES = ("1st", "2nd", "3rd", "4th", "5th", "6th")


def compare(runners: list[tuple[str, Outline]]) -> str:
    """Of two finished runs, what the second one did better or worse than the first, in one sentence."""
    if len(runners) != 2 or any(o.ending != "done" or not o.beats for _, o in runners):
        return ""
    (old, a), (new, b) = runners
    x, y = a.beats[-1], b.beats[-1]

    def share(was: float, now: float, what: str, less: str, same: str) -> str:
        if now >= 2 * was:
            return f"{now / was:.1f} times the {what}"
        change = round(100 * (now - was) / was)
        return f"{abs(change)}% {less if change < 0 else 'more'} {what}" if change else same

    def number(was: int, now: int, what: str) -> str:
        return f"{count(abs(now - was), what)} {'fewer' if now < was else 'more'}" if now != was else f"as many {what}s"

    said = [share(x.clock, y.clock, "time", "less", "about the same time"), number(x.last, y.last, "step")]
    if x.tokens and y.tokens:
        said.append(share(x.tokens, y.tokens, "tokens", "fewer", "about as many tokens"))
    wrong = [sum(u.ok is False for u in o.uses) + sum(b.failed for b in o.beats) for o in (a, b)]
    if any(wrong):
        said.append(number(wrong[0], wrong[1], "error"))
    return f"{new} against {old}: {', '.join(said)}."


def draw(title: str, runners: list[tuple[str, Outline]]) -> tuple[str, float]:
    """The SVG and its length in seconds. Everyone starts together, and one second is equally long for all of them."""
    film = Film()
    at = film.at
    prefix = "r" + hashlib.sha256(repr((title, runners)).encode()).hexdigest()[:6]
    cls = lambda name: f' class="{prefix}{name}"'
    clocks = [o.beats[-1].clock if o.beats else 0.0 for _, o in runners]
    slowest = max(0.1, *clocks)
    lasts = min(18.0, max(8.0, slowest))
    pace = lasts / slowest
    go = 1.6
    done = [o.ending == "done" for _, o in runners]
    places = [1 + sum(d and c < clocks[i] for d, c in zip(done, clocks, strict=True)) if done[i] else None for i in range(len(runners))]
    rolls: dict[str, list[str]] = {}

    def show(roll: str, t: float, line: str) -> None:
        lines = rolls.setdefault(roll, [])
        if not lines or lines[-1] != line:
            lines.append(line)
            at(roll, t, f"transform:translateY({-60 * (len(lines) - 1)}px)", STEP)

    show("say", 0, "Ready?")
    show("say", go, "Go!")
    stops, tiles = [], []
    for i, (_, o) in enumerate(runners):
        beats = squeeze(o.beats)
        steps = beats[-1].last if beats else 0
        reach = (GOAL - FROM) * (1 if done[i] else 0.86)  # a run that didn't finish stops before the line
        x, spin, before = FROM, 0.0, go
        row: list[tuple[float, float, str]] = []

        def face(t: float, mood: str, i: int = i) -> None:
            for m in art.MOUTHS:
                at(f"m{m}{i}", t, f"opacity:{int(m == mood)}", STEP)

        def move(t: float, x: float, spin: float, ease: str = "linear", i: int = i) -> None:
            at(f"x{i}", t, f"transform:translateX({x:.1f}px)", ease)
            at(f"v{i}", t, f"transform:translateX({x - FROM:.1f}px)", ease)
            at(f"w{i}", t, f"transform:rotate({spin:.0f}deg)", ease)

        face(0, "calm")
        move(0, x, spin, STEP)
        move(go, x, spin)
        show(f"step{i}", 0, count(steps, "step") + " to go")
        show(f"now{i}", 0, "Waits for the start")
        at(f"b{i}", 0, "opacity:0", STEP)
        at(f"f{i}", 0, "opacity:0;transform:scale(.2)", STEP)
        at(f"r{i}", 0, "opacity:0;transform:scale(.5)", STEP)
        for k, b in enumerate(beats):
            over = go + b.clock * pace
            thought = min(over, before + b.think * pace)
            show(f"step{i}", before, f"Step {b.last:,} of {steps:,}")
            used = list(dict.fromkeys(o.signs[u.sign].name for u in b.uses))
            if b.first != b.last:
                show(f"now{i}", before, "Working")
            else:
                show(f"now{i}", before, "Thinks")
                at(f"b{i}", before, "opacity:1", STEP)
                at(f"b{i}", thought, "opacity:0", STEP)
                if used:
                    show(f"now{i}", thought, used[0] + (f" and {len(used) - 1} more" if len(used) > 1 else ""))
            new = FROM + reach * (k + 1) / len(beats)
            wrong = b.failed or any(u.ok is False for u in b.uses)
            row.append((x - FROM, new - x, art.BAD if wrong else art.GREEN if any(u.ok for u in b.uses) else art.YELLOW))
            spin += (new - x) / 11 * 57.3
            x = new
            move(over, x, spin)
            if wrong:
                at(f"f{i}", over, "opacity:0;transform:scale(.2)", OUT)
                at(f"f{i}", over + 0.15, "opacity:1;transform:scale(1)", STEP)
                at(f"f{i}", over + 0.7, "opacity:0;transform:scale(.2)", STEP)
                face(over, "sad")
                face(over + 0.7, "calm")
            before = over
        if done[i]:
            spin += 46 / 11 * 57.3
            x += 46
            move(before + 0.35, x, spin, STEP)
        face(before + 0.71, "happy" if done[i] else "sad")
        show(f"now{i}", before, ENDINGS["stopped" if o.ending == "cut" else o.ending][0])
        at(f"r{i}", before, "opacity:0;transform:scale(.5)", OUT)
        at(f"r{i}", before + 0.25, "opacity:1;transform:scale(1.08)", EASE)
        at(f"r{i}", before + 0.4, "opacity:1;transform:scale(1)", STEP)
        stops.append((x, spin))
        tiles.append(row)

    first = [name for (name, _), p in zip(runners, places, strict=True) if p == 1]
    result = "Nobody got to the end" if not first else f"{first[0]} is first" if len(first) == 1 else "It's a tie"
    show("say", go + (min(c for c, d in zip(clocks, done, strict=True) if d) if first else slowest) * pace + 0.2, result)
    total = go + lasts + 5.0

    # Everything is drawn as it stands at the end, for image viewers that don't animate.
    high = TOP + LANE * len(runners) + BAR
    out = [f'<rect width="{W}" height="{high}" fill="{art.WALL}"{art.NONE}/>']
    put = out.append
    heard = []

    def roll(name: str, x: float, y: float, w: float, size: float, fill: str) -> None:
        lines = rolls[name]
        inner = "".join(text(0, 30 + 60 * j, fit(line, size, w, 0.56), size, fill) for j, line in enumerate(lines))
        put(f'<svg x="{x:g}" y="{y:g}" width="{w:g}" height="40" overflow="hidden"{art.NONE}><g{cls(name)} style="transform:translateY({-60 * (len(lines) - 1)}px)">{inner}</g></svg>')

    for i, (name, o) in enumerate(runners):
        color, (x, spin) = COLORS[i], stops[i]
        put(f'<g transform="translate(0 {TOP + LANE * i})">')
        put(art.rect(-5, 92, W + 10, 58, art.FLOOR, 0))
        put(art.path(f"M{GOAL + 70:g} 122h{W}", extra=f' stroke="{art.FLOOR2}" stroke-width="3"'))
        # Name, step and what it is doing
        put(art.rect(18, 8, 200, 42, color, 10) + text(118, 36, fit(name, 20, 184), 20, art.INK if color in (art.YELLOW, art.PINK) else art.WHITE, "middle", art.NONE))
        roll(f"step{i}", 26, 46, 192, 17, art.INK)
        roll(f"now{i}", 26, 92, 192, 17, art.INK)
        # The track, painted as the robot passes
        wide = GOAL - FROM
        put(f'<svg x="{FROM}" y="122" width="{wide}" height="14" overflow="hidden"{art.NONE}><rect width="{wide}" height="14" fill="{art.WHITE}"/>')
        put("".join(f'<rect x="{a:.1f}" y="0" width="{max(1.0, w - 2):.1f}" height="14" fill="{c}"/>' for a, w, c in tiles[i]))
        put(f'<g{cls(f"v{i}")} style="transform:translateX({x - FROM:.1f}px)"><rect width="{wide}" height="14" fill="{art.WHITE}"/></g></svg>')
        put(art.rect(FROM, 122, wide, 14, "none", 3, art.THIN))
        # The finish line
        put(art.rect(GOAL, 14, 18, 126, art.WHITE, 2, art.THIN))
        put(f'<g fill="{art.INK}"{art.NONE}>' + "".join(f'<rect x="{GOAL + 9 * (j % 2):g}" y="{14 + 9 * j}" width="9" height="9"/>' for j in range(14)) + "</g>")
        # The robot
        put(f'<g{cls(f"x{i}")} style="transform:translateX({x:.1f}px)"><g transform="translate(0 120) scale(.62)">')
        put(f'<ellipse cx="0" cy="1" rx="34" ry="6" fill="{art.INK}" opacity=".2" stroke="none"/><g class="{prefix}bob">{art.ROBOT_BACK}{art.ROBOT.replace(art.RED, color)}<g class="{prefix}blink">{art.EYES}</g>')
        mood = "happy" if done[i] else "sad"
        for m, mouth in art.MOUTHS.items():
            put(f'<g{cls(f"m{m}{i}")} opacity="{int(m == mood)}">{mouth}</g>')
        put(f'{art.ARM}</g><g transform="translate(0 -18)"><g{cls(f"w{i}")} style="transform:rotate({spin:.0f}deg)">{art.WHEEL}</g></g>')
        put(f'<g transform="translate(44 -128)"><g{cls(f"b{i}")} opacity="0">{art.circle(-6, 16, 5, art.WHITE, art.THIN)}{art.path("M14 8c-18 0-18-26 0-28 2-22 40-24 46-6 24-4 28 34 2 34z", art.WHITE)}')
        put("".join(f'<circle cx="{24 + 14 * j}" cy="-11" r="4.5" fill="{art.INK}" stroke="none" class="{prefix}dot" style="animation-delay:{j * 0.18:.2f}s"/>' for j in range(3)) + "</g></g>")
        put(f'<g transform="translate(-52 -128)"><g{cls(f"f{i}")} opacity="0">{art.CROSS}</g></g></g></g>')
        # The result
        steps = o.beats[-1].last if o.beats else 0
        wrong = sum(u.ok is False for u in o.uses) + sum(b.failed for b in o.beats)
        place = places[i]
        lines = [count(steps, "step"), f"{big(o.beats[-1].tokens if o.beats else 0)} tokens", f"{wrong:,} went wrong" if wrong else "no errors"]
        put(f'<g transform="translate(884 70)"><g{cls(f"r{i}")}>{art.rect(-64, -56, 128, 124, art.WHITE, 12)}')
        if place:
            put(art.circle(-40, -30, 17, MEDALS[place - 1] if place < 4 else art.WHITE, art.THIN) + text(-40, -25, PLACES[place - 1], 13, anchor="middle", extra=art.NONE))
        put(text(56 if place else 0, -22, seconds(clocks[i]) if place else "Not finished", 23 if place else 17, art.INK if place else art.BAD, "end" if place else "middle", art.NONE))
        put("".join(text(0, 8 + 21 * j, fit(line, 14.5, 116, 0.56), 14.5, art.BAD if j == 2 and wrong else art.INK, "middle", art.NONE) for j, line in enumerate(lines)))
        put("</g></g></g>")
        ending = f"{PLACES[place - 1]}, {seconds(clocks[i])}" if place else "didn't finish"
        heard.append(f"{name}: {ending}, {', '.join(lines)}.")

    put(f'<rect x="-5" y="{high - BAR}" width="{W + 10}" height="{BAR + 5}" fill="{art.INK}"/>')
    put(text(24, high - BAR + 36, fit(title, 25, 620, 0.56), 25, art.WHITE, extra=art.NONE))
    roll("say", 24, high - BAR + 33, 560, 18, art.YELLOW)
    each = slowest / lasts
    if not 0.95 < each < 1.05:
        put(text(W - 24, high - BAR + 34, f"1 s here is {seconds(each)} for them", 16, "#b9c6e6", "end", art.NONE))
    put(text(W - 24, high - BAR + 63, "made with runtoon", 14, "#b9c6e6", "end", art.NONE))

    label = f"{title}. A race between {len(runners)} AI agents. {' '.join(heard)}"
    calm = f"@media (prefers-reduced-motion:reduce){{.{prefix} *{{animation:none!important}}}}"
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {high}" width="{W}" height="{high}" role="img" aria-label="{escape(label)}" class="{prefix}">'
        f"<title>{escape(label)}</title><style>{loops(prefix)}{film.css(prefix, total)}{calm}</style>"
        f'<clipPath id="{prefix}r"><rect width="{W}" height="{high}" rx="20"/></clipPath>'
        f'<g clip-path="url(#{prefix}r)" stroke="{art.INK}" stroke-width="4" stroke-linecap="round" stroke-linejoin="round" font-family="{FONT}" font-weight="700">{"".join(out)}</g></svg>\n'
    ), total
