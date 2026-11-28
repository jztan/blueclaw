"""Kampung peer messaging: the gate and the HTTP link.

Kampung is optional and must never break the REPL: every failure here is
either a one-line "off" reason or a swallowed, logged error.
"""

from __future__ import annotations

import contextlib
import ipaddress
import json
import logging
import os
import shlex
import subprocess
import tempfile
import threading
import time
import urllib.parse
from pathlib import Path
from typing import Any, Callable, NamedTuple

import httpx
from prompt_toolkit import PromptSession
from prompt_toolkit.patch_stdout import patch_stdout

from blueclaw.lessons import build_lessons_block
from blueclaw.models import SessionConfig
from blueclaw.tools import StdioSpec

logger = logging.getLogger(__name__)

HTTP_TIMEOUT = 5.0
STALE_FILE_AGE = 24 * 3600
_PLAIN_HTTP_NETS = tuple(ipaddress.ip_network(n) for n in ("127.0.0.0/8", "::1/128"))


class KampungOff(Exception):
    """Kampung cannot start; the message is the one-line reason."""


class SessionGone(Exception):
    """The server no longer knows this session (ended or unknown)."""


def _config_path() -> Path:
    return Path.home() / ".config" / "kampung" / "config.json"


def _default_cache_dir() -> Path:
    return Path.home() / ".cache" / "blueclaw" / "kampung"


def _plain_http_ok(host: str) -> bool:
    if host == "localhost":
        return True
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return False
    return any(address in net for net in _PLAIN_HTTP_NETS)


def _server_url_problem(url: str, allow_insecure_http: bool) -> str | None:
    try:
        parts = urllib.parse.urlsplit(url)
        host = parts.hostname
    except ValueError:
        return f"{url!r} is not a valid server URL"
    if parts.scheme not in ("https", "http") or not host:
        return f"{url!r} is not an https:// or http:// server URL"
    if parts.scheme == "http" and not allow_insecure_http and not _plain_http_ok(host):
        return f"refusing to send the key over plain http to {host}"
    return None


def load_client_config() -> tuple[str, str, bool]:
    """(server, key, allow_insecure_http) from ~/.config/kampung/config.json."""
    path = _config_path()
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError) as e:
        raise KampungOff(f"cannot read {path}: {e}") from e
    if not isinstance(data, dict) or not data.get("server") or not data.get("key"):
        raise KampungOff(f"{path} needs both server and key")
    server = str(data["server"]).rstrip("/")
    allow = data.get("allow_insecure_http") is True
    problem = _server_url_problem(server, allow)
    if problem is not None:
        raise KampungOff(problem)
    return server, str(data["key"]), allow


def why_off(config: SessionConfig) -> str | None:
    """Why Kampung may not start, or None when it may."""
    if config.sandbox.mode == "docker":
        return "kampung is off: not supported with the docker sandbox"
    if not config.kampung.enabled:
        return "kampung is off: disabled in blueclaw.yaml"
    try:
        argv = shlex.split(config.kampung.command)
    except ValueError as e:
        return f"kampung is off: kampung.command is not parseable ({e})"
    if not argv:
        return "kampung is off: kampung.command is empty"
    try:
        load_client_config()
    except KampungOff as e:
        return f"kampung is off: {e}"
    try:
        done = subprocess.run(
            [argv[0], "--version"], capture_output=True, timeout=5, check=False
        )
    except (OSError, subprocess.SubprocessError) as e:
        return f"kampung is off: `{argv[0]} --version` failed ({e})"
    if done.returncode != 0:
        return f"kampung is off: `{argv[0]} --version` exited {done.returncode}"
    return None


def _blueclaw_version() -> str:
    try:
        from importlib.metadata import version

        return version("blueclaw")
    except Exception:
        return "unknown"


class KampungLink:
    """One interactive session's registration with a Kampung server."""

    def __init__(
        self,
        config: SessionConfig,
        workspace_root: Path,
        terminal_session_id: str,
        *,
        http: httpx.Client | None = None,
        cache_dir: Path | None = None,
    ) -> None:
        self._config = config
        self._root = Path(workspace_root)
        self._tsid = terminal_session_id
        self._cache_dir = cache_dir or _default_cache_dir()
        self._http = http
        self._session: str | None = None
        self._suffix = ""
        self._mailbox = config.kampung.mailbox
        self._closed = False
        self.warnings: list[str] = []

    @property
    def session_file(self) -> Path:
        return self._cache_dir / f"{self._tsid}.json"

    @property
    def address(self) -> str:
        return f"[kampung] reachable as {self._mailbox}#{self._suffix}"

    def _client(self) -> httpx.Client:
        if self._http is None:
            server, key, _ = load_client_config()
            self._http = httpx.Client(
                base_url=server,
                timeout=HTTP_TIMEOUT,
                headers={"Authorization": f"Bearer {key}"},
            )
        return self._http

    @staticmethod
    def _error_code(resp: httpx.Response) -> str:
        try:
            body = resp.json()
            return str(body.get("error", "")) if isinstance(body, dict) else ""
        except ValueError:
            return ""

    def _register(self) -> None:
        if self._closed:
            return  # a late peek must not revive a session the REPL ended
        body: dict[str, Any] = {
            "agent": "other",
            "hooks": True,
            "idle_wake": True,
            "cwd": str(self._root),
            "repo": self._config.kampung.mailbox,
            "agent_session_id": f"blueclaw-{self._tsid}",
            "client_version": _blueclaw_version(),
        }
        name = os.environ.get("KAMPUNG_NAME")
        if name:
            body["title"] = name
            body["title_kind"] = "env"
        try:
            resp = self._client().post("/v1/sessions", json=body)
        except (httpx.HTTPError, KampungOff) as e:
            raise KampungOff(f"kampung is off: register failed ({e})") from e
        if resp.status_code != 200:
            code = self._error_code(resp) or resp.status_code
            raise KampungOff(f"kampung is off: register refused ({code})")
        try:
            data = resp.json()
            self._session = str(data["session"])
            self._suffix = str(data["suffix"])
            self._mailbox = str(data["mailbox"])
        except (ValueError, KeyError, TypeError) as e:
            raise KampungOff(f"kampung is off: bad register reply ({e})") from e
        self._write_file()

    def _write_file(self) -> None:
        self._cache_dir.mkdir(parents=True, exist_ok=True)
        payload = {
            "session": self._session,
            "suffix": self._suffix,
            "mailbox": self._mailbox,
            "cwd": str(self._root),
            "agent_session_id": f"blueclaw-{self._tsid}",
        }
        fd, tmp = tempfile.mkstemp(dir=self._cache_dir, suffix=".tmp")
        try:
            os.fchmod(fd, 0o600)
            with os.fdopen(fd, "w") as f:
                json.dump(payload, f)
            os.replace(tmp, self.session_file)
        except BaseException:
            with contextlib.suppress(OSError):
                os.unlink(tmp)
            raise

    def _sweep_stale(self) -> None:
        cutoff = time.time() - STALE_FILE_AGE
        try:
            for p in self._cache_dir.glob("*.json"):
                try:
                    if p.stat().st_mtime < cutoff:
                        p.unlink()
                except OSError:
                    pass
        except OSError:
            pass

    def _check_git_subdir(self) -> None:
        try:
            done = subprocess.run(
                ["git", "rev-parse", "--show-toplevel"],
                cwd=self._root,
                capture_output=True,
                text=True,
                timeout=5,
                check=False,
            )
        except (OSError, subprocess.SubprocessError):
            return
        top = done.stdout.strip()
        if done.returncode == 0 and top:
            if Path(top).resolve() != self._root.resolve():
                self.warnings.append(
                    "kampung attachments won't work: the workspace is inside a "
                    "git repo but not at its top level"
                )

    def start(self) -> str:
        """Register, write the session file, return the address line."""
        self.warnings = []
        self._sweep_stale()
        self._register()
        self._check_git_subdir()
        return self.address

    def reregister(self) -> None:
        self._register()

    def _touch(self) -> None:
        """Keep the live session file young so other sessions' sweeps skip it."""
        try:
            os.utime(self.session_file)
        except OSError:
            pass

    def peek(self) -> dict:
        if self._session is None:
            raise SessionGone("not registered")
        try:
            resp = self._client().get(f"/v1/sessions/{self._session}/peek")
        except (httpx.HTTPError, KampungOff) as e:
            raise KampungOff(f"peek failed ({e})") from e
        if resp.status_code == 200:
            self._touch()
            try:
                data = resp.json()
            except ValueError:
                return {}
            return data if isinstance(data, dict) else {}
        code = self._error_code(resp)
        if code in ("session_ended", "unknown_session"):
            raise SessionGone(code)
        raise KampungOff(f"peek failed ({code or resp.status_code})")

    def human_turn(self) -> None:
        if self._session is None:
            return
        try:
            resp = self._client().post(
                f"/v1/sessions/{self._session}/human-turn", json={}
            )
            if resp.is_success:
                self._touch()
        except (httpx.HTTPError, KampungOff) as e:
            logger.warning("kampung human-turn failed: %s", e)

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        if self._session is not None:
            try:
                self._client().post(f"/v1/sessions/{self._session}/end")
            except Exception as e:
                logger.warning("kampung end failed: %s", e)
        try:
            self.session_file.unlink()
        except OSError:
            pass
        if self._http is not None:
            with contextlib.suppress(Exception):
                self._http.close()

    def extra_mcp(self) -> list[StdioSpec]:
        env = {"KAMPUNG_SESSION_FILE": str(self.session_file)}
        name = os.environ.get("KAMPUNG_NAME")
        if name:
            env["KAMPUNG_NAME"] = name
        return [
            StdioSpec(
                command=shlex.split(self._config.kampung.command),
                cwd=self._root,
                env=env,
            )
        ]


def _wakeable(peek: dict) -> int:
    value = peek.get("wakeable", 0)
    return value if isinstance(value, int) else 0


def is_new_mail(peek: dict, marker: str | int | None) -> bool:
    """Kampung's own rule: newest-id compare, or a count on older servers."""
    wakeable = _wakeable(peek)
    newest = peek.get("newest")
    if isinstance(newest, str):
        return wakeable > 0 and newest != marker
    return wakeable > (marker if isinstance(marker, int) else 0)


class MailState:
    """Latest peek plus the handled marker; the marker moves only on handling."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._latest: dict = {}
        self._marker: str | int | None = None

    def update(self, peek: dict) -> bool:
        """Store the peek; True while it holds mail not yet handled."""
        with self._lock:
            self._latest = peek
            if isinstance(self._marker, int) and _wakeable(peek) < self._marker:
                self._marker = _wakeable(peek)
            return is_new_mail(peek, self._marker)

    def _target(self) -> str | int | None:
        newest = self._latest.get("newest")
        return newest if isinstance(newest, str) else _wakeable(self._latest)

    @property
    def wakeable(self) -> int:
        with self._lock:
            return _wakeable(self._latest)

    def wake_target(self) -> str | int | None:
        with self._lock:
            return self._target() if _wakeable(self._latest) else None

    def mark_handled(self, target: str | int | None) -> None:
        with self._lock:
            self._marker = target

    def due(self) -> bool:
        with self._lock:
            return is_new_mail(self._latest, self._marker)


class Watcher(threading.Thread):
    """Peeks every `interval` s and calls `on_new_mail`; never raises."""

    BACKOFF_START = 2.0

    def __init__(
        self,
        link: KampungLink,
        state: MailState,
        on_new_mail: Callable[[], None],
        interval: float = 2.0,
        max_backoff: float = 30.0,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        super().__init__(daemon=True, name="kampung-watcher")
        self._link = link
        self._state = state
        self._on_new_mail = on_new_mail
        self._interval = interval
        self._max_backoff = max_backoff
        self._sleep = sleep
        self._stopped = threading.Event()

    def stop(self) -> None:
        self._stopped.set()

    def _poll(self) -> None:
        try:
            peek = self._link.peek()
        except SessionGone:
            self._link.reregister()
            return
        if self._state.update(peek):
            self._on_new_mail()

    def run(self) -> None:
        delay = self.BACKOFF_START
        failing = False
        while not self._stopped.is_set():
            try:
                self._poll()
            except Exception as e:
                if not failing:
                    logger.warning("kampung watcher: %s; backing off", e)
                failing = True
                self._sleep(delay)
                delay = min(delay * 2, self._max_backoff)
                continue
            failing = False
            delay = self.BACKOFF_START
            self._sleep(self._interval)


class PromptWake(NamedTuple):
    """`PromptWaker.prompt` ended for mail; `saved_text` is the unsent draft."""

    saved_text: str


class PromptWaker:
    """Ends the REPL prompt for mail without losing what the person is typing.

    `request()` may be called from any thread. An empty prompt wakes at once;
    a half-typed line wakes only after `idle_timeout` s without edits, and is
    restored on the next `prompt()`. A submitted line always wins.
    """

    def __init__(self, session: PromptSession, idle_timeout: float = 60.0) -> None:
        self._session = session
        self._idle_timeout = idle_timeout
        self._pending = threading.Event()
        self._restore = ""
        self._last_key = time.monotonic()
        self._timer: Any = None  # the one scheduled idle check, if any

    def request(self) -> None:
        self._pending.set()
        app = self._session.app
        loop = app.loop
        if app.is_running and loop is not None:
            with contextlib.suppress(RuntimeError):  # loop closed meanwhile
                loop.call_soon_threadsafe(self._try_exit)

    def _on_idle_timer(self) -> None:
        self._timer = None
        self._try_exit()

    def _try_exit(self) -> None:
        app = self._session.app
        if not self._pending.is_set() or not app.is_running or app.loop is None:
            return
        if app.future is None or app.future.done():
            return
        text = app.current_buffer.text
        idle = time.monotonic() - self._last_key
        if not text or idle >= self._idle_timeout:
            app.exit(result=PromptWake(text))
        elif self._timer is None:
            delay = self._idle_timeout - idle
            self._timer = app.loop.call_later(delay, self._on_idle_timer)

    def _touch(self, _buffer: Any) -> None:
        self._last_key = time.monotonic()

    def _pre_run(self) -> None:
        # A request() that landed before the app was running would be missed.
        if self._pending.is_set():
            self._session.app.loop.call_soon(self._try_exit)

    def prompt(self, message: str) -> str | PromptWake:
        if self._pending.is_set():
            self._pending.clear()
            return PromptWake(self._restore)
        buffer = self._session.default_buffer
        buffer.on_text_changed += self._touch
        self._last_key = time.monotonic()
        try:
            with patch_stdout(raw=True):
                result = self._session.prompt(
                    message, default=self._restore, pre_run=self._pre_run
                )
        finally:
            self._restore = ""  # consumed, even on Ctrl-C / EOF
            buffer.on_text_changed -= self._touch
            if self._timer is not None:
                self._timer.cancel()
                self._timer = None
        if isinstance(result, PromptWake):
            self._pending.clear()
            self._restore = result.saved_text
        return result


def _result_payload(result: Any) -> dict:
    """The tool's JSON object from a Strands ToolResult, or {} if unparseable."""
    try:
        structured = result.get("structuredContent")
        if isinstance(structured, dict):
            return structured
        data = json.loads(result["content"][0]["text"])
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _is_tool(name: str, wanted: str) -> bool:
    return name == wanted or name.endswith("_" + wanted)


def _inbox_messages(data: dict) -> list[dict] | None:
    """The messages of a Kampung inbox reply, or None if it isn't one."""
    msgs = data.get("messages")
    if "error" in data or not isinstance(msgs, list):
        return None
    if not all(isinstance(m, dict) and "id" in m and "from" in m for m in msgs):
        return None
    return msgs


class TurnRecorder:
    """Watches Kampung inbox/send results during one agent turn."""

    def __init__(self) -> None:
        self.begin(wake=False, traces=[], on_lessons=lambda _d: None)

    def begin(
        self, *, wake: bool, traces: list, on_lessons: Callable[[dict], None]
    ) -> None:
        self.wake = wake
        self.traces = traces
        self.on_lessons = on_lessons
        self.inbox_ok = False
        self.messages: list[dict] = []
        self.held: list[tuple[str, str]] = []
        self._lessons_done = False

    def on_tool_result(
        self, tool_name: str, result: dict, tool_input: dict | None = None
    ) -> str | None:
        """Record a result; return extra text to append to it, if any."""
        if _is_tool(tool_name, "inbox"):
            msgs = _inbox_messages(_result_payload(result))
            if not msgs:  # an empty read (e.g. limit=0) leaves the mail unread
                return None
            self.inbox_ok = True
            for m in msgs:
                self.messages.append(
                    {k: m.get(k) for k in ("id", "from", "reply_to", "mode", "body")}
                )
            if self.wake and not self._lessons_done:
                self._lessons_done = True
                asks = [m["body"] for m in self.messages if m["mode"] == "ask"]
                text = (
                    asks[0]
                    if asks
                    else "\n".join(str(m["body"]) for m in self.messages)
                )
                return build_lessons_block(
                    text, self.traces, on_injected=self.on_lessons
                )
        elif _is_tool(tool_name, "send"):
            data = _result_payload(result)
            if data.get("wake") is False:
                to = str((tool_input or {}).get("to", ""))
                self.held.append((to, str(data.get("reason", ""))))
        return None

    def goal(self, default: str) -> str:
        if not self.wake:
            return default
        if not self.messages:
            return "kampung wake (no mail read)"
        m = self.messages[0]
        text = f"kampung {m['from']} {m['id']}: {str(m['body'])[:80]}"
        extra = len(self.messages) - 1
        return text + (f" (+{extra} more)" if extra else "")

    def kampung_messages(self) -> list[dict] | None:
        """What the run log keeps per message: {id, from, reply_to}."""
        if not self.messages:
            return None
        return [{k: m[k] for k in ("id", "from", "reply_to")} for m in self.messages]
