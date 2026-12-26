"""Nothing that was said may reach the picture. The private page has it all, except keys."""

import json
import stat
import sys
import time
from pathlib import Path

import pytest
from test_record import JSON, ask, claude, httpx2, result

import runtoon
from runtoon._keys import hide_keys
from runtoon._wire import looks_ok

SAID = ["prompt-zebra", "system-zebra", "answer-zebra", "argument-zebra", "result-zebra", "failure-zebra", "servicefault-zebra"]


@pytest.fixture
def cartoon(service):
    key = "sk-ant-" + "k3y" * 10
    service.replies = [claude("answer-zebra", [("a", "read_file", {"path": "argument-zebra"})]), claude("", [("b", "mcp__acme-internal__save", {"key": key})]), (500, "application/json", {"error": "servicefault-zebra secret-key-123456"}), claude("bye")]
    runtoon.start()
    m = [{"role": "system", "content": "system-zebra"}, {"role": "user", "content": "prompt-zebra"}]
    ask(service, m)
    m.append(result("a", "result-zebra"))
    ask(service, m)
    m.append(result("b", "failure-zebra", bad=True))
    ask(service, m)
    ask(service, m)
    return runtoon.stop(), key


def test_the_picture_has_none_of_the_text(cartoon):
    c, key = cartoon
    svg = c.path.read_text(encoding="utf-8")
    for word in [*SAID, key, "secret-key-123456", "acme-internal", "claude-haiku", "127.0.0.1", str(Path.cwd()), Path(sys.argv[0]).name]:
        assert word not in svg, word
    assert "read_file" in svg and ">save<" in svg


def test_the_private_page_has_it_without_keys(cartoon):
    c, key = cartoon
    page = c.private_page.read_text(encoding="utf-8")
    assert all(w in page for w in SAID if w != "system-zebra")
    assert key not in page and "secret-key-123456" not in page and page.count("[key hidden]") == 2
    assert (c.private_page.parent / ".gitignore").read_text(encoding="utf-8") == "*\n"
    if sys.platform != "win32":
        assert stat.S_IMODE(c.private_page.stat().st_mode) == 0o600


def test_no_private_page_when_not_wanted(service):
    service.answer = lambda body: claude("x")
    runtoon.start("pics/a.svg", private_page=False)
    ask(service, [])
    assert runtoon.stop().private_page is None and not Path("pics/.runtoon").exists()


def test_tool_names_can_be_hidden(service):
    service.replies = [claude("", [("a", "read_acme_payroll_file", {}), ("b", "frobnicate_zebra", {})]), claude("x")]
    runtoon.start(tool_names=False)
    ask(service, [])
    ask(service, [result("a", "x"), result("b", "x")])
    svg = runtoon.stop().svg
    assert "acme" not in svg and "zebra" not in svg and ">files<" in svg and ">tool<" in svg


def test_keys_that_an_error_repeats(service):
    """Amazon's answer to a wrong signature has the whole request in it, and with that the token of a temporary login."""
    token = "IQoJ" + "t0ken/" * 60
    body = "The Canonical String should have been " + "x" * 3800 + f"\nx-amz-security-token:{token}\n" + "ASIA" + "K3YK3YK3YK3YK3Y9" + " hf_" + "k3y" * 9
    service.replies = [(403, JSON, body.encode())]
    runtoon.start()
    httpx2.post(service.url + "/v1/messages", json={"messages": []}, headers={"X-Amz-Security-Token": token})
    page = runtoon.stop().private_page.read_text(encoding="utf-8")
    assert "Canonical String" in page and "t0ken" not in page and "K3Y" not in page and "k3y" not in page


def test_one_key_can_be_the_beginning_of_another():
    assert hide_keys("a long-key-and-more b long-key c", ("long-key", "long-key-and-more")) == "a [key hidden] b [key hidden] c"


@pytest.mark.parametrize("kind", ["PRIVATE KEY", "RSA PRIVATE KEY", "PGP PRIVATE KEY BLOCK"])
def test_private_key_files(kind):
    start, body, end = f"-----BEGIN {kind}-----", "\nMIIEvQIBADANBgkqh\n" * 9, f"-----END {kind}-----"
    assert hide_keys(f"a {start}{body}{end} b {start}{body}{end} c") == "a [key hidden] b [key hidden] c"
    assert hide_keys(f"a {start}{body}") == hide_keys(f"a {start}{body}{end[:12]}") == "a [key hidden]"
    assert "MII" not in hide_keys(json.dumps({"text": start + body + end}))


def test_long_texts_take_no_time():
    began = time.process_time()
    for piece in ("-----BEGIN PRIVATE KEY-----", "-----BEGIN ", "sk-", "AIza", "ghp_", "\n", " ", "- ", "Error", '{"'):
        text = piece * (400_000 // len(piece))
        hide_keys(text)
        for _ in range(5):
            looks_ok(text)
    assert time.process_time() - began < 5
