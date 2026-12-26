"""The private page in a real browser. It needs Playwright and Chrome, so it runs on GitHub, in the job for the packages."""

import os
from pathlib import Path

import pytest
from test_record import ask, claude, result

import runtoon

playwright = pytest.importorskip("playwright.sync_api")


@pytest.fixture
def page():
    chrome = os.environ.get("CHROME")
    with playwright.sync_playwright() as p:
        browser = p.chromium.launch(executable_path=chrome) if chrome else p.chromium.launch(channel="chrome")
        page, page.problems = browser.new_page(), []
        page.on("pageerror", lambda e: page.problems.append(str(e)))
        page.on("console", lambda m: page.problems.append(m.text) if m.type == "error" else None)
        yield page
        browser.close()
        assert not page.problems


def record(service, *ok):
    service.replies = [claude("", [(f"t{i}", "read_file", {"path": f"{i}.txt"})]) for i in range(len(ok))] + [claude("bye")]
    runtoon.start()
    messages = [{"role": "user", "content": "go"}]
    for i, fine in enumerate(ok):
        ask(service, messages)
        messages.append(result(f"t{i}", f"result {i}", bad=not fine))
    ask(service, messages)
    return runtoon.stop().private_page.as_uri()


def test_the_button_goes_to_each_step_that_went_wrong(service, page):
    page.goto(record(service, True, False, True, False))
    button = page.get_by_role("button", name="Show what went wrong (2)")
    for step, said, text in ((2, "1 of 2: step 2", "result 1"), (4, "2 of 2: step 4", "result 3"), (2, "1 of 2: step 2", "result 1")):
        button.press("Enter")
        assert page.inner_text("#detail h2") == f"Step {step} of 5" and page.inner_text("#status") == said
        assert text in page.inner_text("#detail") and page.inner_text("#play") == "Play"
        assert page.inner_text("#steps [aria-current=step]").startswith(f"{step}. ")
    page.keyboard.press("ArrowRight")
    assert page.inner_text("#detail h2") == "Step 3 of 5" and page.inner_text("#status") == ""


def test_nothing_went_wrong(service, page):
    page.goto(record(service, True))
    assert page.locator("#wrong").is_hidden() and page.inner_text("#detail h2") == "Step 1 of 2"


def test_it_fits_a_phone(service, page):
    page.set_viewport_size({"width": 390, "height": 844})
    page.goto(record(service, True, False))
    assert page.evaluate("document.documentElement.scrollWidth") == 390
    runtoon.race({"A": ".runtoon", "B": ".runtoon"})
    page.goto((Path.cwd() / ".runtoon/race.html").as_uri())
    assert page.evaluate("document.documentElement.scrollWidth") == 390 and page.locator("#run").is_hidden()


@pytest.mark.parametrize("exact", [True, False])
def test_the_video_plays(service, page, exact):
    """Made frame by frame, or recorded while it plays in a browser that can't do that."""
    if not exact:
        page.add_init_script("delete window.VideoEncoder")
    page.goto(record(service))
    total = page.evaluate("total")
    with page.expect_download(timeout=120_000) as saved:
        page.click("#video")
    film = Path("film.mp4")
    saved.value.save_as(film)
    page.goto(Path.cwd().as_uri() + "/film.mp4")
    seconds, width, height = page.evaluate("""async () => {
        const v = document.querySelector("video");
        v.muted = true;
        await new Promise((ok, no) => { v.onseeked = ok; v.onerror = () => no(v.error.message); v.currentTime = 1; });
        return [v.duration, v.videoWidth, v.videoHeight];
    }""")
    assert (width, height) == (1440, 750) and abs(seconds - total) < (0.05 if exact else 1.5)
