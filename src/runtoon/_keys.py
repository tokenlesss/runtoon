"""Takes keys and passwords out of the text for the private page.

It knows them by their form, by the name or option in front of them, and by what the program sent along with its
requests. No list of forms is ever complete, so the page stays private. The picture never gets any of this text.
"""

from __future__ import annotations

import json
import re
from itertools import groupby
from typing import Any
from urllib.parse import quote

HIDDEN = "[key hidden]"

# A key begins where a word begins. In JSON a line break is written as \n, and a terminal's color code ends in m, so the
# letter right before the key can belong to one of those.
_START = r"(?:(?<![A-Za-z0-9_])|(?<=\\[abfnrtv0])|(?<=\\u[0-9a-fA-F]{4})|(?<=\\x[0-9a-fA-F]{2})|(?<=%[0-9A-F]{2})|(?<=[0-9;\[][mK]))"
_FORM = re.compile(
    _START
    + r"""(?:
      (?:sk|pk|rk)-[A-Za-z0-9_-]{16,} | (?:sk|pk|rk)_(?:live|test)_\w{10,} | gsk_\w{20,} | hf_\w{20,}
    | A[KS]IA[0-9A-Z]{16}(?![0-9A-Z]) | ABSK[\w+/=-]{20,} | AIza[\w-]{30,}
    | gh[pousr]_\w{20,} | github_pat_\w{20,} | glpat-[\w-]{16,} | xox[abprs]-[\w-]{10,} | pypi-[\w-]{30,} | npm_\w{30,}
    | eyJ[\w-]{8,}\.eyJ[\w-]{8,}\.[\w-]*
    )""",
    re.VERBOSE,
)

# A private key file. When its last line is missing, everything after the first one goes.
_FILE = re.compile(r"-----BEGIN [A-Z0-9 ]{0,40}PRIVATE KEY(?: BLOCK)?-----.*?(?:-----END [A-Z0-9 ]{0,40}PRIVATE KEY(?: BLOCK)?-----|\Z)", re.DOTALL)

_ADDRESS = re.compile(r"""(:(?:\\?/){2}[^\s/:@"'\\]{0,256}:)[^\s/"'\\]{1,1000}(?=@)""")  # https://user:password@host

_VALUE = r"""(?:(?P<q>\\{0,8}["'])(?:(?!(?<!\\)(?P=q))[^\n]){1,5000}(?:(?P=q))?|(?:[^\s"'\\]|\\(?![abfnrtuv0"'\\])){1,5000})"""
_LIKE_A_KEY = r"""(?=\\{0,8}["']?[^\s"'\\]{8})(?=\\{0,8}["']?[^\s"'\\]{0,500}\d)"""  # at least 8 characters, with a digit
_GAP = r"(?:\s|\\{1,8}[nrt])"  # also a line break in JSON
_NEXT = rf"""(?:\\{{0,8}}["'],{_GAP}{{0,9}}(?=\\{{0,8}}["']))"""  # the value is the next item of a list
_NO_NAME = r"""(?!\\{0,8}["']?(?:(?-i:\$[A-Z_]+\b)|\$[({]|<|\[key\ hidden))"""  # the name of a key is no secret
_NAMED = re.compile(
    rf"""(?P<name>
      {_START}--?(?:[a-z]{{1,30}}[-_]){{0,4}}(?:(?:api|access|secret|auth)[-_]?key|token|password|passwd|secret|(?P<only>key))
        (?:=|{_GAP}{{1,9}}|{_NEXT})(?!\\{{0,8}}["']?-)(?(only){_LIKE_A_KEY})
    | (?-i:KEY|TOKEN|SECRET|PASSWORD|PASSWD)(?:=|{_GAP}{{1,9}}={_GAP}{{0,9}}(?=\\{{0,8}}["']))  # a line of a .env file
    | {_START}export{_GAP}{{1,9}}\w{{0,60}}(?:key|token|secret|passw(?:or)?d)=
    | (?:passw(?:or)?d|passphrase)(?:\\{{0,8}}["'])?{_GAP}{{0,9}}[:=]{_GAP}{{0,9}}{_NEXT}?(?:(?=\\{{0,8}}["'])|{_LIKE_A_KEY})
    | (?:(?:api|access|secret|private|account|auth)[-_]?key|secret|token)(?:\\{{0,8}}["'])?{_GAP}{{0,9}}[:=]{_GAP}{{0,9}}{_NEXT}?{_LIKE_A_KEY}
    | {_START}(?:bearer|basic){_GAP}{{1,9}}{_LIKE_A_KEY}
    )
    {_NO_NAME}
    {_VALUE}""",
    re.IGNORECASE | re.VERBOSE,
)

# Well-known commands with a password. An option such as -p means something else in most other commands.
_SAME = r"(?:[^\n|;&\\]|\\(?![nr\n])|\\\n|(?<!\\)\\{3,8}[nr]){0,200}?"  # more of the same command, also after a \ at the end of a line
_QUOTE = r"""\\{0,8}["']?"""
_NEAR = _SAME.replace("200", "40")
_OPTION = rf"""{_SAME}(?<=[\s"'])"""
_THEN = rf"(?:{_GAP}{{1,9}}|{_NEXT})"
_COMMAND = re.compile(
    rf"""(?P<name>
      {_START}(?:docker|podman|nerdctl|buildah|skopeo|helm|oras)\b{_NEAR}\blogin\b{_OPTION}(?-i:-p){_THEN}?
    | {_START}redis-cli\b{_OPTION}(?-i:-a){_THEN}
    | {_START}mongo(?:sh|dump|restore|export|import)?\b{_OPTION}(?-i:-p){_THEN}
    | {_START}(?:mysql|mariadb)(?:-?(?:dump|admin|import|check|show))?\b{_OPTION}(?-i:-p)(?={_QUOTE}[^\s"'\\,:}}\]])
    | {_START}sshpass{_THEN}{_QUOTE}(?-i:-p){_THEN}?
    | {_START}curl\b{_OPTION}(?-i:-u|--user)(?:=|{_THEN})?{_QUOTE}[^\s:"'\\]{{0,200}}:
    | {_START}aws\b{_NEAR}\bconfigure{_THEN}{_QUOTE}set{_THEN}{_QUOTE}[\w.-]{{0,80}}(?:key|token|secret)\w{{0,20}}{_THEN}
    | {_START}setx{_THEN}(?:{_QUOTE}/m{_THEN})?{_QUOTE}\w{{0,60}}(?:key|token|secret|passw(?:or)?d){_THEN}
    | {_START}secret{_THEN}{_QUOTE}set\b{_OPTION}(?:-b|--body)(?:=|{_THEN})
    | (?<![\w-])-(?:store|key)pass{_THEN} | (?<![\w-])-pass(?:in|out)?{_THEN}{_QUOTE}pass:
    | --password-stdin\b{_SAME}<<<\s{{0,9}}
    | (?:{_START}(?-i:PASSWORD)|{_START}(?:with|login|encrypted){_GAP}{{1,9}}password){_GAP}{{1,9}}(?=\\{{0,8}}')
    | {_START}identified{_GAP}{{1,9}}(?:with{_GAP}{{1,9}}\S{{1,80}}{_GAP}{{1,9}})?by{_GAP}{{1,9}}(?=\\{{0,8}}["'])
    )
    {_NO_NAME}(?!{_QUOTE}-)
    {_VALUE}""",
    re.IGNORECASE | re.VERBOSE,
)
_COMMANDS = ("login", "redis-cli", "mongo", "mysql", "mariadb", "sshpass", "curl", "configure", "setx", "secret", "pass", "identified", "sudo", "--with-token", "token-stdin")

# echo X | docker login --password-stdin
_PIPED = re.compile(
    rf"""(?P<name>{_START}(?:echo|printf){_GAP}{{1,9}}(?:-\w{{1,3}}{_GAP}{{1,9}})?(?:\\{{0,8}}["']?%s(?:\\{{1,8}}n)?\\{{0,8}}["']?{_GAP}{{1,9}})?)
    {_NO_NAME}{_VALUE}
    (?=\s{{0,9}}\|{_SAME}(?:--(?:password|token)-stdin|--with-token|\bsudo\b{_NEAR}\s-S\b|\bchpasswd\b|\bsecrets?\b))""",
    re.IGNORECASE | re.VERBOSE,
)

# Most texts have nothing like a key in them. These say so quickly.
_MAYBE_FORM = re.compile(r"[spr]k[-_]|gsk_|hf_|A[KS]IA|ABSK|AIza|gh[pousr]_|github_pat_|glpat-|xox|pypi-|npm_|eyJ")
_NAMES = ("key", "token", "secret", "passw", "passphrase", "bearer", "basic")

_ESCAPED = re.compile(r"\\{1,8}(?:u00([2-7][0-9a-fA-F])|(/))")  # how JSON can write an ordinary character


def _plain(m: re.Match[str]) -> str:
    c = m[2] or chr(int(m[1], 16))
    return m[0] if c in "\"'\\" else c


def _near(names: tuple[str, ...], rules: tuple[re.Pattern[str], ...], text: str) -> str:
    small = text.lower()
    if not any(name in small for name in names):
        return text
    # Only look closely at the lines with such a name, and the one after each: a value can be on the next line.
    near: set[int] = set()
    lines = text.split("\n")
    for i, line in enumerate(small.split("\n")):
        if any(name in line for name in names) or (i in near and line.endswith("\\")):
            near |= {i, i + 1}
    parts = []
    for close, group in groupby(enumerate(lines), key=lambda x: x[0] in near):
        part = "\n".join(line for _, line in group)
        for rule in rules if close else ():
            part = rule.sub(rf"\g<name>{HIDDEN}", part)
        parts.append(part)
    return "\n".join(parts)


def hide_keys(text: str, sent: tuple[str, ...] = ()) -> str:
    """`sent` are the keys that the program sent itself, which are known letter by letter."""
    plain = _ESCAPED.sub(_plain, text) if "\\" in text else text
    out = plain
    for key in sorted({form for k in sent for form in (k, json.dumps(k)[1:-1], quote(k, safe=""))}, key=len, reverse=True):  # one can be the beginning of another
        out = out.replace(key, HIDDEN)
    out = _FILE.sub(HIDDEN, out)
    if "@" in out:
        out = _ADDRESS.sub(rf"\1{HIDDEN}", out)
    out = _near(_COMMANDS, (_COMMAND, _PIPED), _near(_NAMES, (_NAMED,), out))
    if _MAYBE_FORM.search(out):
        out = _FORM.sub(HIDDEN, out)
    return text if out == plain else out


def beginning(text: str, most: int, sent: tuple[str, ...] = ()) -> str:
    """The first part of a text, without keys. A key that lies on a cut can't be recognised, so what is next to it goes too."""
    if len(text) <= most + 2 * _EDGE:
        return hide_keys(text, sent)[:most]
    return hide_keys(text[: most + 2 * _EDGE], sent)[:-_EDGE][:most]


_EDGE = 2_000  # longer than nearly every key
_KEY_HEADER = re.compile(r"key|token|auth|secret|cookie", re.IGNORECASE)


def sent_keys(headers: Any, query: Any, body: dict[str, Any]) -> tuple[str, ...]:
    """The keys in a request: for the AI service, and for the MCP servers that it is to use."""
    found = [v for k, v in headers.items() if _KEY_HEADER.search(k)] + [query.get("key")]
    for name in ("mcp_servers", "tools"):
        for item in body.get(name) if isinstance(body.get(name), list) else []:
            if isinstance(item, dict):
                more = item.get("headers")
                found += [item.get("authorization_token"), item.get("authorization"), *([v for k, v in more.items() if _KEY_HEADER.search(k)] if isinstance(more, dict) else [])]
    words = (w for v in found if isinstance(v, str) for w in v.split())  # "Bearer" is too short to count
    return tuple(dict.fromkeys(w for w in words if len(w) > 7))
