"""Keys and passwords are taken out of the private page. All of them are made up here, and all have ZEB in them."""

import json
import time

import pytest
from test_record import JSON, SSE, ask, claude, httpx2, result
from test_sessions import lookafter_lines, write

import runtoon
from runtoon._keys import beginning, hide_keys

KEY, GOOGLE, WORD = "sk-ant-" + "ZEB7ra" * 5, "AIza" + "ZEB7ra" * 6, "ZEB7raStripe"


@pytest.mark.parametrize("text", [
    f"a\n{KEY}", f"a\t{GOOGLE}", f"\x1b[32m{KEY}\x1b[0m", f"\x1b[1;32m{KEY}", f"\x1b[0K{KEY}", f"url%20{KEY}",
    f"tool --api-key {WORD} go", f"tool --token={WORD}", f"--db-password '{WORD} and {WORD}'", f'--password "{WORD}', f"password:\n  '{WORD}'",
    f"git clone https://me:{WORD}@example.com/x", f"postgres://me:{WORD}@db:5432/x", f"redis://:{WORD}@cache", f"https://me:{WORD}@{WORD}@example.com",
    f"DEBUG=1\nSERVICE_API_KEY={WORD}\nDB_PASSWORD={WORD}x", f"curl -H 'Authorization: Bearer {WORD}'", f"x-api-key: {WORD}", f"client_secret = '{WORD}'", f"password: {WORD}",
    "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiJaZWI3cmEifQ.ZEB7raZEB7ra", "sk_live_" + "ZEB7ra" * 4, "glpat-" + "ZEB7ra" * 4,
])
def test_keys_and_passwords(text):
    once = json.dumps({"command": text})
    listed = [json.dumps(["a", *text.split(" ")], indent=n) for n in (None, 2)] if not {"'", '"', "\n"} & {*text} else []
    for t in (text, once, json.dumps(once), once.replace("/", "\\/"), once.replace("ZEB", "\\u005aEB"), *listed):
        assert "ZEB" not in hide_keys(t) and "\\u005a" not in hide_keys(t), t


@pytest.mark.parametrize("text", [
    "docker login -u me -p ZEBrastripe ghcr.io", "docker login -pZEBrastripe", "docker login \\\n  -u me \\\n  -p ZEBrastripe", "podman login a.example -p 'ZEBrastripe'", "docker login --password-stdin <<< ZEBrastripe",
    "echo ZEBrastripe | docker login --password-stdin", "printf '%s' \"ZEBrastripe\" | gh auth login --with-token", "echo ZEBrastripe | sudo -S reboot", "echo ZEBrastripe | npx wrangler secret put NAME",
    "redis-cli -h cache -a ZEBrastripe ping", "mongosh -u me -p ZEBrastripe", "mysql -u root -pZEBrastripe db", "mysqldump -uroot -p'ZEBrastripe' db", "sshpass -p ZEBrastripe ssh me@host",
    "aws configure set aws_secret_access_key ZEBrastripe", "setx API_KEY ZEBrastripe", 'setx SERVICE_TOKEN "ZEBrastripe" /M', '$env:API_KEY = "ZEBrastripe"', "export password=ZEBrastripe", "gh secret set NAME --body ZEBrastripe",
    "curl -u me:ZEBrastripe https://a.example", "curl -s --user 'me:ZEBrastripe' https://a.example", "openssl enc -pass pass:ZEBrastripe", "keytool -list -storepass ZEBrastripe",
    "ALTER USER a WITH PASSWORD 'ZEBrastripe'", "CREATE USER a IDENTIFIED BY 'ZEBrastripe'", "IDENTIFIED WITH caching_sha2_password BY 'ZEBrastripe'",
])
def test_passwords_in_well_known_commands(text):
    once = json.dumps({"command": f"cd x\n{text}\nls"})
    listed = [json.dumps(text.split(" ")), str(text.split(" "))] if not {"'", '"', "\n", "|", "<", "="} & {*text} else []
    for t in (text, once, json.dumps(once), *listed):
        assert "ZEB" not in hide_keys(t), t


@pytest.mark.parametrize("text", [
    "mkdir -p a/b", "docker run -p 8080:80 nginx", "docker login ghcr.io\nmkdir -p one", "docker ps && mkdir -p one", "docker login -p $TOKEN", "echo $TOKEN | docker login --password-stdin", "ssh -p 22 host", "claude -p 'a story'",
    "redis-cli ping", "mysql -u root -p", "mysql -u root -p db", "mysql -u root -P3306 db", "mongosh --port 27017", "echo done | docker ps", "aws configure set region us-east-1", "setx GREETING hello", "cp -a one two",
    "curl -u $USER:$PASS https://a.example", "curl https://a.example:80", "The user is identified by a number", "Reset the password 'by mail' or not",
])
def test_other_commands_stay_as_they_are(text):
    for t in (text, json.dumps({"command": text})):
        assert hide_keys(t) == t


@pytest.mark.parametrize("text", [
    '{"max_tokens": 400, "token": 12}', "def f(token: str, password: str) -> None:", 'api_key = os.environ["OPENAI_API_KEY"]', "used 1200 tokens: 800 in, 400 out",
    "tool --api-key $OPENAI_API_KEY --token <your token> --use-token --verbose", "KEY=$SERVICE_KEY", "sort --key 2", "the foreign-key column", "monkey=12345678abc",
    "risk-assessment-and-management-plan", "task-management-system-for-everyone", "The token is wrong. Basic authentication failed.", "https://example.com:8080/a@b", "a\\u0041\\/b", "",
])
def test_other_text_stays_as_it_is(text):
    assert hide_keys(text) == text


def test_keys_that_the_program_sent():
    """They are known letter by letter, whatever they look like."""
    odd = 'ZEB/plus+more=="x'
    assert "ZEB" not in hide_keys(f"{odd} {json.dumps(odd)} {json.dumps(odd)}".replace("/", "\\/"), (odd,))
    assert "ZEB" not in hide_keys("https://a.example/?q=ZEB%2Fplus%2Bmore%3D%3D%22x", (odd,))


def test_a_key_on_the_cut():
    for n in range(0, 9000, 97):
        assert "ZEB" not in beginning("x" * n + f" {KEY} " + "y" * 9000, 3000)
        assert "ZEB" not in beginning(f"-----BEGIN PRIVATE KEY-----{'M' * 800}-----END PRIVATE KEY-----\n" * 6 + "x" * n + f" {KEY} " + "y" * 9000, 3000)
    assert beginning("word " * 10_000, 3000) == ("word " * 10_000)[:3000]


def test_long_texts_with_the_names_of_keys():
    began = time.process_time()  # not the clock: a busy computer is no reason to fail
    for piece in ("--token ", "-a-a", 'password: "', "KEY=", "://a:", "Bearer ", "eyJ", "\\u0041", "\\", "token: ", "secret=\"'", "\x1b[32m", '["--api-key", "', "docker login ", "curl -u ", "mongosh -", "echo a | "):
        hide_keys("--api-key" + piece * (100_000 // len(piece)))
        hide_keys(piece * (100_000 // len(piece)))
    assert time.process_time() - began < 20


def page_of(cartoon):
    return cartoon.private_page.read_text(encoding="utf-8")


def test_keys_for_mcp_servers(service):
    """They are sent inside the request. The service or a tool can repeat them."""
    a, b, c, said = "zeb-first-one", "zeb-second-one", "zeb-third-one", "the address was mcp.example"
    service.replies = [(400, JSON, {"error": f"{said} {a} {b} {c}"})]
    runtoon.start()
    httpx2.post(service.url + "/v1/messages", json={
        "messages": [], "mcp_servers": [{"type": "url", "url": "https://mcp.example", "authorization_token": a}],
        "tools": [{"type": "mcp", "authorization": b, "headers": {"Authorization": f"Bearer {c}", "Accept": "mcp.example"}}, {"type": "custom", "name": "x"}, 5],
    })
    page = page_of(runtoon.stop())
    assert said in page and "zeb-" not in page


def test_a_key_that_arrives_in_pieces(service):
    events = [{"choices": [{"delta": {"content": p}}]} for p in ("The key is ", KEY[:9], KEY[9:20], KEY[20:])]
    events += [{"choices": [{"delta": {"tool_calls": [{"index": 0, "id": "t", "function": {"name": "f", "arguments": p}}]}}]} for p in ('{"command": "run --tok', "en ", WORD[:5], WORD[5:] + '"}')]
    service.replies = [(200, SSE, "".join(f"data: {json.dumps(e)}\n\n" for e in events).encode() + b"data: [DONE]\n\n")]
    runtoon.start()
    httpx2.post(service.url + "/v1/chat/completions", json={"stream": True, "messages": []})
    page = page_of(runtoon.stop())
    assert "The key is [key hidden]" in page and "run --token [key hidden]" in page and "ZEB" not in page


def test_keys_in_a_tools_input_and_result(service):
    service.replies = [claude("", [("a", "write_file", {"text": f"first\n{KEY}\n"})]), claude("bye")]
    runtoon.start()
    ask(service, [])
    ask(service, [result("a", json.dumps({"stdout": f"\x1b[32m{GOOGLE}\x1b[0m"}))])
    page = page_of(runtoon.stop())
    assert "first" in page and "stdout" in page and "ZEB" not in page


def test_a_recording_that_lookafter_saved_before_it_hid_them(tmp_path):
    lines = json.loads(json.dumps(lookafter_lines({"type": "crash", "at": 9.0, "kind": "E", "text": f"E: {KEY}", "trace": f"Traceback\n  run --api-key {WORD}\nE: {KEY}"})))
    for line in lines:
        if line["type"] == "answer":
            line["text"] = f"See https://me:{WORD}@example.com"
    page = page_of(runtoon.from_session(write(tmp_path / "b.jsonl", lines)))
    assert "Traceback" in page and "@example.com" in page and "ZEB" not in page
