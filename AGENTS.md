# runtoon, for coding agents

Use it when someone wants to see, show or share what an AI agent did: a picture for a README or a pull request, or a way to look through a run step by step.

**For a Python program that calls an AI model**, put `uvx runtoon run` in front of the command that starts it. The program itself doesn't change:

```bash
uvx runtoon run --title "Books a hotel" -o docs/cartoon.svg python my_agent.py
```

Options for runtoon go before the command. Everything after it goes to the program.

**To draw every run from now on**, add this once instead, at the top of the program's entry point. Don't wrap clients or change any other code:

```python
import runtoon
runtoon.start(title="Books a hotel")
```

Run the program. When it ends, `cartoon.svg` is in the current folder.

**For a Claude Code or Codex session**, run this in the project's folder:

```bash
uvx runtoon --title "Fixes the login bug" -o docs/cartoon.svg
```

**For a run that lookafter saved** (a `.lookafter` folder is there), nothing has to run again: `uvx runtoon .lookafter` draws the newest one, and a file from `.lookafter/runs` works too.

**To compare runs** (two models, prompts or frameworks on the same job), draw a race. Give it functions without arguments; it runs them one after another and records each one, so don't call `start()`:

```python
runtoon.race({"Small model": lambda: my_agent("small"), "Big model": lambda: my_agent("big")}, "docs/race.svg", title="Fix the failing test")
```

It really runs the agent, once for each name, so it costs what those runs cost. Runs that are over can take part too: pass what `runtoon.stop()` gave back, or a session file, instead of a function.

To see whether a change to the program helped, run it before and after with `runtoon run` (or `start()`), then race the two without running anything again: `uvx runtoon .runtoon --last 2 -n "Before" -n "After"`. The second line of its output says the difference, such as `After against Before: 49% less time, 1 step fewer, 12% fewer tokens.` One run can be luck, so say so, or run it a few times. The folder is next to the cartoon and keeps the numbers of the last 20 runs.

For sessions: `uvx runtoon a.jsonl b.jsonl -n "Small model" -n "Big model"`, or `--last 2` for the two newest ones in the folder, older first. The names are public. A race shows who was fastest, not whose answer was right.

You can't see the picture move, but the command prints what it shows, such as `Done! 6 steps in 12 s, 7 tool uses, 1 went wrong.` Use that as the alt text when you put it in Markdown: `![Done! 6 steps in 12 s, 7 tool uses, 1 went wrong.](docs/cartoon.svg)`

**For chat or social apps**, which don't take SVG files, `uvx runtoon video docs/cartoon.svg` makes `docs/cartoon.mp4` out of a cartoon or a race that's already drawn. It needs Chrome, Edge, Brave or Chromium on the computer; `RUNTOON_BROWSER` can say where that is. It prints the path of the video, and exits with 1 if it couldn't make one.

- The picture is safe to share, and so is a video of it. It holds tool names, counts, times and the title, and nothing that was said. The title is public, so don't put anything private in it.
- `.runtoon/*.html` holds the full text of the run. Never commit it, upload it or link to it. To find out why a step failed or how a program broke, read that file.
- Options for `start()`: the path first, then `title=`, `tool_names=False` (hides tool names), `private_page=False`, `quiet=True`.
- In a notebook or a program that keeps running, call `runtoon.stop()` to get the cartoon.
- `runtoon usage on` is for the person to run, not for you. It asks for their own yes.
- "no model calls seen" means that the program doesn't use httpx, httpx2, aiohttp, requests or boto3 for its calls, or that a Claude Agent SDK agent ran in another folder.
