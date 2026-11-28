"""The REPL prompt that ends for Kampung mail (the only prompt_toolkit user)."""

from __future__ import annotations

import contextlib
import threading
import time
from typing import Any, NamedTuple

from prompt_toolkit import PromptSession
from prompt_toolkit.patch_stdout import patch_stdout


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
