"""Kampung gate and HTTP link: may Kampung start, and the session's registration.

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
import time
import urllib.parse
from pathlib import Path
from typing import Any

import httpx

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
