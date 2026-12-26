"""The drawings. Each station stands on (0, 0) and is at most 100 wide and 120 tall."""

INK, WALL, WALL2, FLOOR, FLOOR2 = "#1d2742", "#bfe4e4", "#a3d3d5", "#f3c56f", "#dda94c"
RED, YELLOW, GREEN, BLUE, PINK, PURPLE, WHITE, PAPER = "#ff6a4d", "#ffd24a", "#3dbb80", "#3f6fe6", "#ff9fba", "#8a63dc", "#ffffff", "#fff6e4"
BAD = "#e5383b"


def rect(x: float, y: float, w: float, h: float, fill: str, r: float = 6, extra: str = "") -> str:
    return f'<rect x="{x:g}" y="{y:g}" width="{w:g}" height="{h:g}" rx="{r:g}" fill="{fill}"{extra}/>'


def circle(x: float, y: float, r: float, fill: str, extra: str = "") -> str:
    return f'<circle cx="{x:g}" cy="{y:g}" r="{r:g}" fill="{fill}"{extra}/>'


def path(d: str, fill: str = "none", extra: str = "") -> str:
    return f'<path d="{d}" fill="{fill}"{extra}/>'


THIN = ' stroke-width="2.5"'
NONE = ' stroke="none"'

STATIONS = {
    "computer": rect(-46, -34, 92, 34, YELLOW) + path("M-46-20h92", extra=THIN) + rect(-10, -48, 20, 16, BLUE, 2) + rect(-42, -112, 84, 66, BLUE, 9) + rect(-33, -103, 66, 48, INK, 5) + path("M-24-90l9 8-9 8M-9-72h16", extra=f' stroke="{GREEN}" stroke-width="5"'),
    "cabinet": rect(-34, -112, 68, 112, GREEN) + rect(-26, -104, 52, 28, "#8be0b5", 4) + rect(-26, -70, 52, 28, "#8be0b5", 4) + rect(-26, -36, 52, 28, "#8be0b5", 4) + path("M-8-90h16M-8-56h16M-8-22h16", extra=' stroke-width="5"'),
    "desk": path("M-36 0l6-46M36 0l-6-46") + rect(-46, -54, 92, 12, PURPLE, 4) + rect(-26, -106, 42, 52, WHITE, 3) + path("M-18-94h26M-18-84h26M-18-74h16", extra=THIN) + path("M12-66l22-40 9 5-22 40-11 6z", YELLOW, THIN),
    "globe": path("M0 0v-20M-24 0h48", extra=' stroke-width="7"') + circle(0, -66, 42, BLUE) + path("M-30-86c14-14 30-10 34 0s-10 12-6 22-16 8-22-2-10-14-6-20zM10-62c10-6 24-2 26 6s-12 24-20 20-12-22-6-26z", GREEN, THIN) + path("M-46-34a52 52 0 0 0 82 16", extra=' stroke-width="5"'),
    "data": "".join(path(f"M-36 {y}v24c0 16 72 16 72 0v-24z", c) + f'<ellipse cx="0" cy="{y}" rx="36" ry="11" fill="{c}"/>' for y, c in ((-34, PURPLE), (-64, PINK), (-94, YELLOW))),
    "mail": path("M0 0v-44", extra=' stroke-width="9"') + path("M-42-44v-32c0-34 44-34 44 0v32zM-20-101h42c22 0 22 25 22 25v32H2v-32c0-20-12-25-22-25z", RED) + path("M28-76v-34h18v13H28", YELLOW, THIN) + path("M-32-66h24", extra=' stroke-width="5"'),
    "calculator": rect(-36, -114, 72, 114, PINK, 10) + rect(-26, -103, 52, 24, "#d9f7c5", 4) + path("M4-91h14", extra=' stroke-width="5"') + "".join(circle(x, y, 6.5, c, THIN) for y, c in ((-62, WHITE), (-41, WHITE), (-20, YELLOW)) for x in (-19, 0, 19)),
    "clock": path("M-24-4l-8 8M24-4l8 8", extra=' stroke-width="7"') + circle(-26, -98, 14, YELLOW) + circle(26, -98, 14, YELLOW) + circle(0, -50, 44, YELLOW) + circle(0, -50, 33, WHITE) + path("M0-72v22l15 10", extra=' stroke-width="5"'),
    "weather": rect(-30, -14, 60, 14, PURPLE, 4) + path("M0-14v-24", extra=' stroke-width="6"') + circle(18, -88, 22, YELLOW) + path("M18-122v-6M44-104l5-5M50-86h6", extra=' stroke-width="5"') + path("M-30-38c-22 0-22-30-2-31 2-24 36-26 40-4 26-4 28 35 4 35z", WHITE),
    "shop": rect(-44, -36, 88, 36, RED) + rect(-12, -26, 24, 9, PAPER, 3, THIN) + path("M-34-36l8-42h52l8 42z", YELLOW) + rect(-24, -114, 48, 28, INK, 5) + path("M0-86v8", extra=' stroke-width="7"') + path("M6-106c-10-5-16 5-6 6s5 10-6 6M0-109v18", extra=f' stroke="{GREEN}" stroke-width="3"') + "".join(circle(x, y, 4, WHITE, THIN) for y in (-64, -49) for x in (-14, 0, 14)),
    "easel": path("M-30 4l18-112M30 4l-18-112M0 0v-30", extra=' stroke-width="6"') + rect(-42, -106, 84, 66, WHITE, 4) + path("M-38-44l24-30 16 18 14-12 22 24z", GREEN, THIN) + circle(20, -88, 8, YELLOW, THIN),
    "board": path("M-30 0v-30M30 0v-30", extra=' stroke-width="6"') + rect(-46, -112, 92, 84, "#d99a5b") + rect(-36, -102, 30, 30, YELLOW, 2, THIN) + rect(4, -98, 30, 30, PINK, 2, THIN) + rect(-24, -66, 30, 30, "#9be7c4", 2, THIN) + path("M-30-92h18M-30-84h12M10-88h18M10-80h12M-18-56h18M-18-48h12", extra=THIN),
    "friend": rect(-28, -6, 22, 8, INK, 4) + rect(6, -6, 22, 8, INK, 4) + rect(-26, -50, 52, 44, PURPLE, 12) + path("M0-104v-10") + circle(0, -117, 5, YELLOW, THIN) + rect(-34, -104, 68, 48, PURPLE, 16) + rect(-25, -95, 50, 30, PAPER, 11, THIN) + path("M-10-83v6M10-83v6M-5-73q5 4 10 0", extra=' stroke-width="4"'),
    "toolbox": path("M-18-62v-16h36v16", extra=' stroke-width="7"') + path("M-34-62l-4-40 10-6 8 8-2 38z", WHITE, THIN) + path("M14-62l6-46h10l2 46z", YELLOW, THIN) + rect(-46, -62, 92, 62, RED) + path("M-46-36h92", extra=THIN) + rect(-10, -45, 20, 18, YELLOW, 3),
}

ROBOT_BACK = path("M0-20v-22", extra=' stroke-width="8"')
WHEEL = circle(0, 0, 18, INK) + circle(0, 0, 8, YELLOW, THIN) + path("M0-14v-3M0 14v3M-14 0h-3M14 0h3", extra=f' stroke="{WHITE}" stroke-width="3"')
ROBOT = (
    path("M-26-62q-16 4-14 20", extra=' stroke-width="7"') + rect(-28, -82, 56, 46, RED, 13) + circle(0, -58, 9, YELLOW, THIN)
    + path("M0-134v-12") + circle(0, -151, 6, YELLOW) + rect(-39, -134, 78, 56, RED, 19) + rect(-28, -123, 56, 34, PAPER, 13, THIN)
)
EYES = path("M-12-109v8M12-109v8", extra=' stroke-width="6"')
MOUTHS = {"calm": path("M-5-95h10", extra=' stroke-width="3.5"'), "happy": path("M-8-98q8 8 16 0", extra=' stroke-width="3.5"'), "sad": path("M-8-94q8-7 16 0", extra=' stroke-width="3.5"')}
ARM = path("M26-62q18 6 22-8", extra=' stroke-width="7"')
DRONE = path("M0-14v-7M-15-22h30", extra=' stroke-width="4"') + circle(0, 0, 14, RED) + path("M-5-3v5M5-3v5", extra=' stroke-width="4"')
PLANT = path("M0-26c-4-26-24-30-26-50 20 0 28 20 26 50zM0-26c0-34 14-46 26-60 8 24-6 46-26 60zM0-26c-2-30-4-50 2-68 12 20 8 46-2 68z", GREEN, THIN) + path("M-18-30h36l-5 30h-26z", RED)
TICK = circle(0, 0, 19, GREEN) + path("M-8 1l6 6 11-13", extra=f' stroke="{WHITE}" stroke-width="5"')
CROSS = path("M0-26l6 12 13-5-4 13 12 6-12 6 4 13-13-5-6 12-6-12-13 5 4-13-12-6 12-6-4-13 13 5z", BAD) + path("M0-8v8M0 7v.5", extra=f' stroke="{WHITE}" stroke-width="5.5"')
