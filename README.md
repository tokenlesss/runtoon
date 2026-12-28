# runtoon

Turns your AI agent's run into a short cartoon. It's one picture file that plays by itself, and your prompts and data aren't in it.

![A small robot rolls between its tools: weather, hotels, calendar, currency and email. The hotel search goes wrong once, and it tries again.](https://raw.githubusercontent.com/tokenlesss/runtoon/main/docs/cartoon.svg)

*An example with made-up data. To try it on your own computer, run `uvx runtoon demo`. You need no API key for that.*

<video src="https://github.com/user-attachments/assets/4a9df1ec-3d5e-4da3-8301-2fc9337549bd" controls width="720">
  <a href="https://github.com/user-attachments/assets/4a9df1ec-3d5e-4da3-8301-2fc9337549bd"><img src="https://raw.githubusercontent.com/tokenlesss/runtoon/main/docs/video.png" alt="Watch the video, 45 seconds: runtoon turns an agent's run into a short cartoon." width="720"></a>
</video>

## Your own Python agent

Put `uvx runtoon run` in front of what you usually type:

```bash
uvx runtoon run python my_agent.py
```

When your program ends, there's a `cartoon.svg` in the folder you ran it from. Add `--open` after `run` to see it in your browser right away. You don't change your code, and there's no account or server. (`uvx` comes with [uv](https://docs.astral.sh/uv/). Without it, run `pip install runtoon` once and leave out `uvx`.)

Or have it draw every run:

```bash
pip install runtoon
```

```python
import runtoon
runtoon.start()
```

Put those two lines at the top of your program and run it as usual. Nothing else in your code changes.

## A Claude Code or Codex session

Run this in your project's folder. It takes your newest session there:

```bash
uvx runtoon
```

![The robot runs commands, reads three files, makes two edits and is done in 5 steps.](https://raw.githubusercontent.com/tokenlesss/runtoon/main/docs/claude-code.svg)

*A real session: Claude Code fixing a small bug.*

If you use [lookafter](https://github.com/tokenlesss/lookafter), it has already saved your agent's runs. This draws the newest one:

```bash
uvx runtoon .lookafter
```

## Race two runs

Want to know which model, prompt or framework gets the job done faster? Let them race:

![Two robots race to a finish line. The big model gets there first, in 5 steps. The small one needs 10 steps, and three of its tests fail on the way.](https://raw.githubusercontent.com/tokenlesss/runtoon/main/docs/race.svg)

*An example with made-up data.*

```python
runtoon.race({
    "Small model": lambda: run_my_agent(model="small"),
    "Big model": lambda: run_my_agent(model="big"),
}, title="Fix the failing test")
```

This runs your agent once for each name, one after another, and draws `race.svg`. The `lambda:` matters: it lets the race start each run itself. Async functions work too.

**Did your change help?** Run your program, change something, and run it again. Then let the two runs race:

```bash
uvx runtoon .runtoon --last 2 -n "Before" -n "After"
```

Next to the picture, it tells you the difference in words:

```text
After against Before: 49% less time, 1 step fewer, 12% fewer tokens.
```

AI models don't do the same thing every time, so one run can be luck. Try it a few times before you trust it.

This works because runtoon keeps the numbers of your last 20 runs in that folder: times, counts and tool names, and nothing that was said.

For Claude Code or Codex, do the same job twice in one folder, then race the two newest sessions there. The older one is named first:

```bash
uvx runtoon --last 2 -n "Small model" -n "Big model"
```

Up to six runs can take part. Everyone starts together and the times are real, so the first one over the line really was the fastest. The race can't tell whose answer was better: that's for you to check.

## What you're looking at

- **The robot is your agent.** When the bubble is up, the AI model is thinking.
- **Each sign is one of your tools**, and the number counts how often it was used.
- **A green tick** means the tool worked. **A red star** means it gave back an error.
- **Small helpers** fly out when the agent uses several tools at once.
- **The bar** has one block for each step. In a long run, a block covers several steps.
- **The board at the end** says how it went, such as "Done!", "It broke" or "Answer cut off", which means that the last answer reached its limit, such as `max_tokens`. If lookafter stopped the run, it says why, such as "Went in circles" or "Out of budget".

So you see at a glance what your agent spends its time on, where it goes wrong and whether it goes round in circles.

## Where you can put it

Anywhere that shows images: a README, a pull request, docs, a slide, a web page. For a README on GitHub, put the file in your project and add a line like this:

```markdown
![My agent plans a weekend in 6 steps](docs/cartoon.svg)
```

Most chat and social apps don't accept SVG files. For those, turn the cartoon into a video:

```bash
uvx runtoon video
```

This takes the newest cartoon or race in the folder and makes an MP4 file next to it, such as `cartoon.mp4`. To pick one yourself, add its name: `uvx runtoon video docs/cartoon.svg`. The filming is done by the Chrome, Edge, Brave or Chromium that's already on your computer, and the video never leaves it. If you have none of those, it opens a tab in your own browser instead, which is less tested and can give you a WebM file.

## What's in the picture, and what isn't

| In the picture | Never in the picture |
| --- | --- |
| The names of your tools | Prompts and answers |
| How many steps, how long, how many tokens | What the tools were given, and what they gave back |
| Which steps went wrong | Error messages, file names, model names, keys |
| The title, if you set one | |

The code that draws the picture is never handed any of that text. If your tools' names say too much, `tool_names=False` shows "files" or "web" instead.

You also get a **private page**, `.runtoon/cartoon.html`. It plays the same cartoon and shows everything that was said at each step, and the error if your program broke. Press **Show what went wrong** to jump to the step that failed:

![A list of the six steps of a run. Step 2 is open: the agent searched for a hotel with 9 stars, and got back the error that stars has to be between 1 and 5.](https://raw.githubusercontent.com/tokenlesss/runtoon/main/docs/private-page.png)

*The lower half of that page, in the example from `runtoon demo`.*

The page stays on your computer, and Git ignores it. runtoon takes out the API keys, passwords and private key files that it recognises. Other private data stays in, so don't send that one around.

## Options

```python
runtoon.start(
    "docs/run.svg",          # where the cartoon goes
    title="Books a hotel",   # shown in the cartoon
    tool_names=False,        # hide your tools' names
    private_page=False,      # only make the picture
)
```

`runtoon.stop()` ends the recording early and returns the cartoon. In a notebook, it shows up under the cell. Its `summary` says in words what happened, which makes a good alt text. For a session file, use `runtoon.from_session("session.jsonl")`. `runtoon --help` and `runtoon run --help` show what you can do in a terminal. `RUNTOON=off` turns it all off.

## Usage counts, if you want to help

runtoon can count which of its features you use. This is off unless you turn it on with `runtoon usage on`, and nothing is sent yet, because there is nowhere to send it.

`runtoon usage` shows every name it would count and the exact report. It holds whole numbers, the versions of runtoon and Python, and your system, such as Windows. It never holds prompts, answers, titles, tool names, file names, model names, keys or an ID.

## Good to know

- It sees calls made with `httpx2`, `httpx`, `aiohttp`, `requests` or `boto3`, which nearly all AI packages use. It's tested with the packages of Anthropic, OpenAI, Google Gen AI, Mistral, Groq and Ollama, and with the OpenAI Agents SDK, Pydantic AI, LangChain and LiteLLM. Models on Amazon Bedrock and Claude on Google Vertex work too, but those are only tested against a stand-in, not against the real services.
- It needs Python 3.11 or newer. If one command starts several programs with an agent in them, each gets a cartoon of its own: `cartoon.svg`, `cartoon-2.svg` and so on.
- Agents built on the Claude Agent SDK work too, if they run in the same folder as your program.
- Only Anthropic and Amazon Bedrock say when a tool failed. For the others, a result counts as an error when it starts like one, such as "Error: ...", "Exit code 1" or `{"success": false}`.
- Times are real, but the cartoon doesn't play in real time. A run of any length takes about half a minute at most.
- The cartoon stands still for people who have asked their computer for less motion.

This is an early version, so names and looks may still change. MIT licence.

## Disclaimer

runtoon comes as is, without any warranty. You use it at your own risk. As far as the law allows, its author isn't liable for any damage or loss that comes from using it. The full terms are in the [LICENSE](https://github.com/tokenlesss/runtoon/blob/main/LICENSE) file.
