"""What happened in a run, and the outline of it that a cartoon is drawn from."""

from __future__ import annotations

import re
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

from ._wire import Reply, Result, ToolUse


@dataclass
class Call:
    """One time the program asked the model."""

    start: float
    asked: str = ""
    end: float | None = None  # None: no answer was seen
    reply: Reply = field(default_factory=Reply)
    error: str = ""
    secrets: tuple[str, ...] = ()

    @property
    def last(self) -> float:
        return max([self.end or self.start, *((self.end or self.start) + t.seconds for t in self.reply.tools)])


class Run:
    """Calls in the order they started. Safe to use from several threads."""

    def __init__(self) -> None:
        self.calls: list[Call] = []
        self.waiting: list[tuple[Call, ToolUse]] = []
        self.closed = False
        self.ending = ""  # one of ENDINGS, when it is known. Otherwise it follows from the last call.
        self.why = ""  # why it ended that way, only for the private page
        self.used: set[str] = set()  # for the usage counts: the kinds of API or session it came from,
        self.options: dict[str, int] = {}  # and how the cartoon was asked for
        self.seen_error: BaseException | None = None  # the last one that Python showed before the last call, in a notebook
        self.lock = threading.RLock()
        self.began, self.wall = time.monotonic(), time.time()
        self.folder = Path.cwd()

    def ask(self, now: float, asked: str, results: list[Result], secrets: tuple[str, ...] = ()) -> Call:
        with self.lock:
            # Newest first: some APIs reuse ids, and every request repeats the older results.
            for r in reversed(results):
                self.result(now, r)
            call = Call(now, asked, secrets=secrets)
            if not self.closed:
                self.calls.append(call)
            return call

    def result(self, now: float, r: Result) -> None:
        for i in range(len(self.waiting) - 1, -1, -1):
            call, tool = self.waiting[i]
            if (r.id and tool.id == r.id) or (not (r.id and tool.id) and r.name and tool.name == r.name):
                tool.result, tool.ok, tool.seconds = r.text, r.ok, max(0.0, now - (call.end or now))
                del self.waiting[i]
                return

    def answer(self, call: Call, now: float, reply: Reply) -> None:
        with self.lock:
            if call.end is None and not self.closed:
                call.end, call.reply = now, reply
                self.waiting += [(call, t) for t in reply.tools if t.result is None]

    def fail(self, call: Call, now: float, error: str) -> None:
        with self.lock:
            if call.end is None and not self.closed:
                call.end, call.error = now, error or "no answer"


# What the picture says at the end, and the robot's face. A picture only gets one of these, never the reason in full.
ENDINGS = {
    "done": ("Done!", "happy"),
    "crashed": ("It broke", "sad"),
    "cut": ("To be continued", "calm"),  # the recording ended before the last answer
    "length": ("Answer cut off", "sad"),  # the last answer reached the limit on its length
    "loop": ("Went in circles", "sad"),
    "budget": ("Out of budget", "calm"),
    "steps": ("Too many steps", "calm"),
    "stopped": ("Was stopped", "calm"),
}


# The outline is all that a cartoon is drawn from. It has no field for a prompt, an answer, a tool's
# arguments or its result, so none of them can end up in a picture that gets shared.


@dataclass(frozen=True)
class Sign:
    name: str
    kind: str


@dataclass(frozen=True)
class Use:
    sign: int
    ok: bool | None


@dataclass(frozen=True)
class Beat:
    think: float
    uses: tuple[Use, ...]
    work: float
    clock: float  # seconds of work since the start, when this beat is over
    tokens: int  # tokens since the start
    asks: int = 1  # how many times the model was asked at the same moment
    failed: bool = False
    first: int = 1  # the steps this beat covers
    last: int = 1


@dataclass(frozen=True)
class Outline:
    title: str
    signs: tuple[Sign, ...]
    beats: tuple[Beat, ...]
    ending: str  # one of ENDINGS

    @property
    def uses(self) -> list[Use]:
        return [u for b in self.beats for u in b.uses]


MAX_SIGNS = 6

# The first line with a matching word decides which picture a tool gets.
_KINDS = [
    ("weather", "weather forecast temperature climate"),
    ("mail", "email mail gmail message slack sms notify notification inbox reply chat telegram whatsapp send"),
    ("board", "todo todowrite note notes remember memory recall plan taskcreate taskupdate tasklist reminder"),
    ("data", "sql query db database table sqlite postgres redis bigquery vector retrieve retrieval rag dataset csv"),
    ("shop", "stock price order orders buy pay payment cart checkout invoice shop product refund customer money currency"),
    ("clock", "time date calendar schedule event meeting clock timer wait sleep now today"),
    ("calculator", "calc calculate calculator math add sum multiply divide subtract convert compute count percent"),
    ("easel", "image photo picture draw paint render video chart plot design"),
    ("friend", "agent subagent delegate handoff task transfer spawn"),
    ("desk", "write edit multiedit save create update replace patch insert append delete remove rename notebookedit"),
    ("cabinet", "read file files glob grep ls list dir directory folder open load cat find document doc docs pdf view"),
    ("computer", "bash shell run exec execute terminal command code python script interpreter test tests build git stdin process"),
    ("globe", "web search google browse browser fetch http url page wiki wikipedia websearch webfetch crawl scrape map maps internet news api request get flights hotels"),
]


def words(name: str) -> list[str]:
    return [w.lower() for w in re.findall(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+|\d+", name)]


def kind_of(name: str) -> str:
    seen = {*words(name), name.lower()}
    if "task" in seen and seen & {"create", "update", "list", "get"}:
        return "board"
    return next((kind for kind, known in _KINDS if seen & set(known.split())), "toolbox")


def plain_name(name: str) -> str:
    """A tool's name as it goes on a sign. Models can invent names, so keep only what a name is made of."""
    if name.startswith("mcp__"):
        name = name.rsplit("__", 1)[-1]
    return re.sub(r"[^\w .-]", "", name).strip()[:40] or "tool"


_KIND_NAMES = {"weather": "weather", "mail": "messages", "board": "notes", "data": "data", "shop": "orders", "clock": "calendar", "calculator": "maths", "easel": "pictures", "friend": "helper", "desk": "writing", "cabinet": "files", "computer": "computer", "globe": "web", "toolbox": "tool"}


def tool_label(name: str, tool_names: bool = True) -> str:
    return plain_name(name) if tool_names else _KIND_NAMES[kind_of(plain_name(name))]


def outline(run: Run, title: str, tool_names: bool = True) -> Outline:
    calls = sorted(run.calls, key=lambda c: c.start)
    counts: dict[str, int] = {}
    kinds: dict[str, str] = {}
    for c in calls:
        for t in c.reply.tools:
            name = tool_label(t.name, tool_names)
            counts[name] = counts.get(name, 0) + 1
            kinds.setdefault(name, kind_of(plain_name(t.name)))
    names = list(counts)  # in the order they were first used
    if len(names) > MAX_SIGNS:
        top = sorted(names, key=lambda n: -counts[n])[: MAX_SIGNS - 1]
        names = [n for n in names if n in top]
    place = {n: i for i, n in enumerate(names)}
    signs = [Sign(n, kinds[n]) for n in names]
    if len(counts) > len(names):
        signs.append(Sign(f"{len(counts) - len(names)} other tools", "toolbox"))

    groups: list[list[Call]] = []
    for c in calls:
        # Asked at the same moment as the ones before it: before any of those had an answer.
        if groups and c.start < min(x.end if x.end is not None else c.start for x in groups[-1]):
            groups[-1].append(c)
        else:
            groups.append([c])
    beats: list[Beat] = []
    clock, busy, tokens = 0.0, float("-inf"), 0
    for n, group in enumerate(groups, 1):
        start, over = group[0].start, max(c.last for c in group)
        clock += max(0.0, over - max(start, busy))
        busy = max(busy, over)
        tokens += sum(c.reply.tokens for c in group)
        uses = tuple(Use(place.get(tool_label(t.name, tool_names), len(names)), t.ok) for c in group for t in c.reply.tools)
        ended = max(c.end if c.end is not None else c.start for c in group)
        beats.append(Beat(ended - start, uses, over - ended, clock, tokens, len(group), all(c.error for c in group), n, n))
    last = calls[-1] if calls else None
    ending = run.ending or ("crashed" if last and last.error else "cut" if last and last.end is None else "length" if last and last.reply.cut else "done")
    return Outline(" ".join(title.split())[:80], tuple(signs), tuple(beats), ending)
