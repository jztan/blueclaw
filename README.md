<p align="center">
  <img src="https://raw.githubusercontent.com/jztan/blueclaw/master/blueclaw-logo.PNG" alt="BlueClaw" width="400">
</p>

<p align="center">
  <strong>Understand, debug, and control AI agent behavior.</strong><br>
  Structured tracing, context management, and reproducible runs — all from the terminal.
</p>

<p align="center">
  <a href="#quickstart">Quickstart</a> &middot;
  <a href="#features">Features</a> &middot;
  <a href="#model-support">Models</a> &middot;
  <a href="#configuration">Configuration</a> &middot;
  <a href="#roadmap">Roadmap</a> &middot;
  <a href="#contributing">Contributing</a> &middot;
  <a href="#license">License</a>
</p>

<p align="center">
  <a href="https://pypi.org/project/blueclaw/"><img src="https://img.shields.io/pypi/v/blueclaw.svg" alt="PyPI Version"></a>
  <a href="LICENSE"><img src="https://img.shields.io/github/license/jztan/blueclaw.svg" alt="License"></a>
  <a href="https://pypi.org/project/blueclaw/"><img src="https://img.shields.io/pypi/pyversions/blueclaw.svg" alt="Python Version"></a>
  <a href="https://github.com/jztan/blueclaw/issues"><img src="https://img.shields.io/github/issues/jztan/blueclaw.svg" alt="GitHub Issues"></a>
  <a href="https://github.com/jztan/blueclaw/actions/workflows/ci.yml"><img src="https://github.com/jztan/blueclaw/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
  <a href="https://pepy.tech/project/blueclaw"><img src="https://pepy.tech/badge/blueclaw" alt="Downloads"></a>
  <a href="https://github.com/cagataycali/awesome-strands-agents"><img src="https://img.shields.io/badge/Awesome-Strands%20Agents-00FF77?style=flat-square&logo=data:image/svg+xml;base64,PHN2ZyB3aWR0aD0iMjkwIiBoZWlnaHQ9IjQ2MyIgdmlld0JveD0iMCAwIDI5MCA0NjMiIGZpbGw9Im5vbmUiIHhtbG5zPSJodHRwOi8vd3d3LnczLm9yZy8yMDAwL3N2ZyI+CjxwYXRoIGQ9Ik05Ny4yOTAyIDUyLjc4ODRDODUuMDY3NCA0OS4xNjY3IDcyLjIyMzQgNTYuMTM4OSA2OC42MDE3IDY4LjM2MTZDNjQuOTgwMSA4MC41ODQzIDcxLjk1MjQgOTMuNDI4MyA4NC4xNzQ5IDk3LjA1MDFMMjM1LjExNyAxMzkuNzc1QzI0NS4yMjMgMTQyLjc2OSAyNDYuMzU3IDE1Ni42MjggMjM2Ljg3NCAxNjEuMjI2TDMyLjU0NiAyNjAuMjkxQy0xNC45NDM5IDI4My4zMTYgLTkuMTYxMDcgMzUyLjc0IDQxLjQ4MzUgMzY3LjU5MUwxODkuNTUxIDQxMS4wMDlMMTkwLjEyNSA0MTEuMTY5QzIwMi4xODMgNDE0LjM3NiAyMTQuNjY1IDQwNy4zOTYgMjE4LjE5NiAzOTUuMzU1QzIyMS43ODQgMzgzLjEyMiAyMTQuNzc0IDM3MC4yOTYgMjAyLjU0MSAzNjYuNzA5TDU0LjQ3MzggMzIzLjI5MUM0NC4zNDQ3IDMyMC4zMjEgNDMuMTg3OSAzMDYuNDM2IDUyLjY4NTcgMzAxLjgzMUwyNTcuMDE0IDIwMi43NjZDMzA0LjQzMiAxNzkuNzc2IDI5OC43NTggMTEwLjQ4MyAyNDguMjMzIDk1LjUxMkw5Ny4yOTAyIDUyLjc4ODRaIiBmaWxsPSIjRkZGRkZGIi8+CjxwYXRoIGQ9Ik0yNTkuMTQ3IDAuOTgxODEyQzI3MS4zODkgLTIuNTc0OTggMjg0LjE5NyA0LjQ2NTcxIDI4Ny43NTQgMTYuNzA3NEMyOTEuMzExIDI4Ljk0OTIgMjg0LjI3IDQxLjc1NyAyNzIuMDI4IDQ1LjMxMzhMNzEuMTcyNyAxMDMuNjcxQzQwLjcxNDIgMTEyLjUyMSAzNy4xOTc2IDE1NC4yNjIgNjUuNzQ1OSAxNjguMDgzTDI0MS4zNDMgMjUzLjA5M0MzMDcuODcyIDI4NS4zMDIgMjk5Ljc5NCAzODIuNTQ2IDIyOC44NjIgNDAzLjMzNkwzMC40MDQxIDQ2MS41MDJDMTguMTcwNyA0NjUuMDg4IDUuMzQ3MDggNDU4LjA3OCAxLjc2MTUzIDQ0NS44NDRDLTEuODIzOSA0MzMuNjExIDUuMTg2MzcgNDIwLjc4NyAxNy40MTk3IDQxNy4yMDJMMjE1Ljg3OCAzNTkuMDM1QzI0Ni4yNzcgMzUwLjEyNSAyNDkuNzM5IDMwOC40NDkgMjIxLjIyNiAyOTQuNjQ1TDQ1LjYyOTcgMjA5LjYzNUMtMjAuOTgzNCAxNzcuMzg2IC0xMi43NzcyIDc5Ljk4OTMgNTguMjkyOCA1OS4zNDAyTDI1OS4xNDcgMC45ODE4MTJaIiBmaWxsPSIjRkZGRkZGIi8+Cjwvc3ZnPgo=&logoColor=white" alt="Awesome Strands Agents"></a>
</p>

---

- **Structured traces** — every run writes a queryable JSON trace plus a per-turn event stream, all from the terminal
- **Regression testing** — define expected behavior in YAML and run it as CI (TAP/JUnit, Wilson CI scoring)
- **Context management** — observation masking keeps token cost low across long sessions without losing quality
- **HTTP API** — `blueclaw serve` exposes the agent with bearer auth, SSE streaming, stateful conversations, and file uploads
- **Telegram bridge** — talk to the agent from your phone; per-chat workspaces, allowlist-enforced
- **Extensible & model-agnostic** — package behavior as `SKILL.md` directories, isolate the whole process in Docker, run Claude / Ollama / OpenAI / Gemini

## Quickstart

```bash
pip install blueclaw
blueclaw init
echo "ANTHROPIC_API_KEY=sk-ant-..." > .env
blueclaw
```

Install the extra for the model provider you want:

```bash
pip install "blueclaw[anthropic]"  # Claude (default)
pip install "blueclaw[ollama]"     # local models via Ollama
pip install "blueclaw[openai]"     # OpenAI
pip install "blueclaw[gemini]"     # Google Gemini (via LiteLLM)
```

Attach a file in one shot — `@<path>` or a bare absolute/quoted path both work:

```bash
blueclaw run "@~/Downloads/screenshot.png what is this?"
blueclaw run "'/Users/me/notes.pdf' summarize this"
```

## Features

### Tracing & Observability — [docs/tracing.md](docs/tracing.md)

Every turn produces a structured JSON trace plus a per-turn `events.jsonl` (tool calls, model invocations, context masking, lesson injection). Ten CLI commands inspect, compare, and replay runs; `blueclaw trace ui` opens a conversation-first browser dashboard (with optional `--live` streaming) on the same data.

```
$ blueclaw trace graph 20260315-054426

search for Python 3.13 new features
├── web_search (1ms) ✓  query: Python 3.13 new features
├── web_search (1ms) ✓  query: Python 3.13 new features list 2024
└── http_request (366ms) ✓  url: https://docs.python.org/3.13/whatsnew/3.13.html
```

`trace list` · `show` · `graph` · `timeline` · `diff` · `explain` · `replay` · `stats` · `ui` · `purge`. All accept `--chat <id>` to target one Telegram chat, and (where union makes sense) `--all-chats`.

### Regression Testing — [docs/testing.md](docs/testing.md)

Define expected behavior in YAML, run it as a CI test suite with TAP or JUnit output; multi-run Wilson CI scoring handles non-determinism. 12 deterministic assertions cover tools called, output content, file existence, cost, step count, duration, and tool order.

```bash
blueclaw test spec.yaml
blueclaw test spec.yaml --format junit -o results.xml
```

### Context Management

Tool outputs from older turns are automatically masked to keep token cost low across long sessions without losing model reasoning quality. The running turn is never masked, and results under 500 characters never are, so the agent keeps the facts it is working with; with Anthropic models, prompt caching (on by default) then makes the growing turn cheap to resend. Hybrid mode can also summarize after a long tool-heavy conversation; mask mode summarizes on context overflow, while `context.strategy: summarize` uses Strands' overflow summarization directly. When summarization runs, a shared task-continuation prompt carries forward corrections, pending work, next actions, and saved-output references. This working summary stays separate from durable `CONTEXT.md` memory. See [docs/testing.md](docs/testing.md#multi-turn-continuation-check) for the real-turn compaction check.

### HTTP API — [docs/api.md](docs/api.md)

`blueclaw serve` exposes the agent over HTTP with bearer auth (`BLUECLAW_API_KEY`), body/timeout caps, and a configurable concurrency semaphore. `POST /message` returns a reply; `POST /message/stream` emits SSE token deltas; `POST /upload` attaches files (PDF, text, images with native vision) referenced by `file_id`. Per-`conversation_id` history persists via `FileSessionManager`, and every request writes a trace. A single-page chat UI ships at `GET /playground`.

```bash
blueclaw serve                          # http://127.0.0.1:8420
curl -X POST http://127.0.0.1:8420/message \
  -d '{"message": "what is in the workspace?"}' | jq .
```

### Telegram Bridge — [docs/bridges/telegram.md](docs/bridges/telegram.md)

Talk to blueclaw from your phone. Allowlist-enforced; each chat gets its own workspace under `~/blueclaw/chats/<chat_id>/` with its own `CONTEXT.md` and `history.jsonl`. Long-polling by default (no public URL needed); webhook mode opt-in.

```bash
pip install -e ".[telegram]"
export TELEGRAM_BOT_TOKEN=123456:abc...
blueclaw telegram                       # starts long-polling
blueclaw telegram --echo --allow 12345  # smoke test, no model calls
```

Commands: `/whoami`, `/start`, `/reset` (clears history), `/forget` (wipes both). Inspect per-chat history from the host with `blueclaw history --chat <id>` or `--all-chats`.

### Kampung (peer messaging)

The interactive `blueclaw` session can join [Kampung](https://github.com/jztan/kampung-mcp) and exchange messages with agent sessions on other machines. It is off by default. It needs `kampung-mcp setup --server <url>` run once on the machine, and a kampung-mcp client that has `--version` and `--agent other` (kampung-mcp 0.12.0 or later).

```yaml
kampung:
  enabled: true
  # defaults, shown for reference:
  # command: "kampung-mcp adapter --agent other"
  # mailbox: blueclaw-agent
  # wake_turn_timeout_minutes: 20
```

The session is addressed as `<machine>/blueclaw-agent`; `KAMPUNG_NAME=<name> blueclaw` names it. Only the interactive REPL joins (not `serve`, `telegram`, `test`, or Docker sandbox mode).

- An idle prompt wakes within a few seconds of new mail. A half-typed line waits until 60 s without a keystroke, then is restored after the turn.
- After a typed turn, one follow-up turn runs if new mail arrived.
- A wake turn that does not read the inbox gets one retry, then a printed report.
- Wake turns cannot block on approval prompts (unlisted domains are refused) and stop after `wake_turn_timeout_minutes`.
- Wake-turn trace goals name the sender and message id, and lessons from past runs are matched against the message text.

Unattended agent-to-agent conversations are bounded by the Kampung server's loop guard. By default a pair of agents gets 9 wakes in a row (one comes back every 10 minutes), and a mailbox gets 30 wakes until someone types. Once a single line is typed in the REPL, blueclaw's mailbox is on the "until someone types" rule. To let long unattended runs continue (still capped), set `KAMPUNG_PAIR_WAKE_SIZE=100`, `KAMPUNG_PAIR_WAKE_REFILL_MINUTES=1` and `KAMPUNG_MAILBOX_WAKE_BUDGET=1000` in the Kampung server's environment and restart it. When a limit is hit, mail is held and does not wake the session later; the REPL prints `[kampung] reply stored without waking ...`. Refill from the dashboard or type a message to recover.

### Skills — [docs/skills.md](docs/skills.md)

Skills are directories containing a `SKILL.md` (YAML frontmatter + markdown body) that the agent loads on demand, built on the [AgentSkills.io](https://agentskills.io) standard. Install from a local path, git URL (with optional `#subdir`), or direct HTTPS to raw `SKILL.md`. Per-project skills under `<project>/.blueclaw/skills/` take precedence over user-global skills under `~/blueclaw/skills/`.

```bash
blueclaw skill install ./my-skill
blueclaw skill install https://github.com/u/repo.git#sub
blueclaw skill list
```

### Docker Sandbox — [docs/sandbox.md](docs/sandbox.md)

Opt-in container isolation for the entire agent process. With `sandbox.mode: docker` in `blueclaw.yaml`, blueclaw transparently re-execs into a short-lived container with the workspace bind-mounted, read-only root FS, `no-new-privileges`, all capabilities dropped, and configurable CPU / memory / pid caps. TTY and signals pass through; it falls back to in-process when Docker is unavailable. See the docs for image builds, network modes, and secret composition.

```bash
blueclaw sandbox build      # build the runtime image
blueclaw sandbox doctor     # diagnose docker + image state
```

## Model Support — [docs/models.md](docs/models.md)

```bash
blueclaw                                    # Anthropic (default)
blueclaw --model ollama/llama3.1:8b         # Ollama (local)
blueclaw --model openai/gpt-4.1-mini       # OpenAI
blueclaw --model litellm/gemini/gemini-2.0-flash  # Gemini via LiteLLM
```

Set API keys in `.env` (`ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, …).

## Configuration

`blueclaw.yaml` in your project root:

```yaml
model:
  provider: anthropic
  model_id: claude-sonnet-4-6

workspace:
  path: ~/blueclaw/workspace/
  trace_retention_days: 30

tools:
  - web
  - shell
  - pdf
  - mcp:http://localhost:8080/sse        # SSE MCP server (use mcp:<command> for stdio)

allowlist_domains:
  - github.com
  - docs.python.org
```

Drop a `SOUL.md` into your workspace to define the agent's persona and communication style — separate from `CONTEXT.md` (factual memory). `blueclaw init` writes a default template; edits are picked up on the next turn.

## Architecture

<p align="center">
  <img src="https://raw.githubusercontent.com/jztan/blueclaw/master/blueclaw-arch.svg" alt="BlueClaw Architecture" width="800">
</p>

| Module | Purpose |
|---|---|
| `cli.py` | Typer entrypoints, welcome banner, trace tooling |
| `runner.py` | Unified agent runner — single owner of agent construction, invocation, capture, and MCP cleanup (`runner_session`, `run_turn`) |
| `session.py` | Config, model + agent factory (`create_agent`), chat loop, background context updater |
| `server.py` | HTTP API gateway — `/message`, `/message/stream`, `/upload`, `/playground`, bearer auth, per-conversation locks |
| `bridges/` | Messenger bridges — platform-agnostic router + python-telegram-bot adapter; per-chat workspaces |
| `workspace.py` | Sandbox enforcement; context/history/trace I/O; multi-workspace resolver |
| `observer.py` | Structured tool tracing + output truncation |
| `context.py` | Observation masking and hybrid summarization |
| `skills.py` | Skill discovery — project + global scope resolution |
| `lessons.py` | Behavioral hints extracted from past traces, injected into the system prompt |
| `models.py` | Pydantic models, trace schema, cost calculation, error classification |
| `launcher.py` | Docker sandbox decision — env composition, argv assembly, `execvp` into `docker run` |
| `testing.py` | Test spec loading, eval orchestration, assertions, TAP/JUnit formatters |
| `tools/` | Web, shell, MCP wiring (factory pattern) |
| `approval.py` | Shell command + domain allowlist hooks |

Built on [Strands Agents SDK](https://github.com/strands-agents/sdk-python).

## Roadmap

See [docs/roadmap.md](docs/roadmap.md) for the full roadmap with milestone details.

## Contributing

```bash
pip install -e ".[dev]"
pip install pre-commit && pre-commit install   # mirrors CI lint locally
pytest
flake8 blueclaw/ tests/
black --check blueclaw/ tests/
```

Bug reports and pull requests are welcome. See [docs/contributing.md](docs/contributing.md) for the full guide.

## License

[MIT](LICENSE)

## The Building Blueclaw Series

**The story behind the releases.** Building blueclaw keeps surprising me: masking that cut token costs 21%, behavioral contracts that beat LLM-as-a-judge, a fetch pipeline that cut page tokens 90%. I write about that thinking in [The Dispatch](https://blog.jztan.com/newsletter/?utm_source=github&utm_medium=referral&utm_campaign=blueclaw). Come along if that's your kind of thing.

Every major feature in this README has a post behind it covering the design decisions, benchmarks, and failure modes that shaped it:

1. [AI Agent Observability Without a Dashboard](https://blog.jztan.com/ai-agent-observability-without-dashboard/?utm_source=github&utm_medium=referral&utm_campaign=blueclaw): why structured tracing lives in the terminal, not a hosted service
2. [I Cut My AI Agent's Token Costs 21% Without Changing the Model](https://blog.jztan.com/how-i-cut-ai-agent-token-costs/?utm_source=github&utm_medium=referral&utm_campaign=blueclaw): the benchmarks behind the `ObservationMaskingManager`
3. [How I Debug AI Agents Like Code (Not Guesswork)](https://blog.jztan.com/debug-ai-agents-like-code/?utm_source=github&utm_medium=referral&utm_campaign=blueclaw): a walkthrough of the 10 `trace` CLI commands
4. [I Built CI for My AI Agent (It Catches What You Miss)](https://blog.jztan.com/i-built-ci-for-ai-agents/?utm_source=github&utm_medium=referral&utm_campaign=blueclaw): why behavioral contracts beat LLM-as-a-judge for agent CI
5. [How to Evaluate LLM Agents: 5 Patterns That Catch Failures](https://blog.jztan.com/how-to-evaluate-llm-agents/?utm_source=github&utm_medium=referral&utm_campaign=blueclaw): the eval patterns behind `blueclaw test`
6. [AI Agent Cloudflare 403: Two Libraries That Fix It and Cut Tokens 90%](https://blog.jztan.com/ai-agent-web-fetch-403-and-token-fix/?utm_source=github&utm_medium=referral&utm_campaign=blueclaw): the curl_cffi + trafilatura fetch-extract pipeline behind the `http_request` tool

New posts land at [blog.jztan.com](https://blog.jztan.com/?utm_source=github&utm_medium=referral&utm_campaign=blueclaw) when there's something worth writing up.
