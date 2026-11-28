"""The interactive REPL's Kampung side: startup, the wake cycle, status lines."""

from __future__ import annotations

import contextlib
import logging
import re
import signal
import threading
from typing import TYPE_CHECKING, Any, Callable

from rich.console import Console

from blueclaw.kampung.link import KampungLink, KampungOff, SessionGone, why_off
from blueclaw.kampung.mail import MailState, Watcher
from blueclaw.kampung.prompt import PromptWaker
from blueclaw.kampung.recorder import TurnRecorder
from blueclaw.models import SessionConfig
from blueclaw.workspace import Workspace

if TYPE_CHECKING:
    from prompt_toolkit import PromptSession

logger = logging.getLogger(__name__)

_NUDGE = (
    "{n} Kampung message(s) waiting. Call the kampung inbox tool with no arguments"
    " to read them. Reply to every message whose mode is ask with the kampung send"
    " tool, reply_to set to its id and mode tell: give the answer or the result,"
    " or, if you decide not to do what it asks, say so and why. Never leave an"
    " ask without a reply."
)
_RETRY_NUDGE = (
    "You have {n} unread Kampung message(s). Call the kampung inbox tool now with"
    " no arguments, then reply to every ask with send, reply_to set to its id and"
    " mode tell, even when you decline it."
)
_WAKE_PROMPT = re.compile(
    r"^(\d+ Kampung message\(s\) waiting\.|You have \d+ unread Kampung message\(s\)\.)"
)
_NOT_READ = "[kampung] mail not read after a retry; it stays in the inbox"
_READ_FAILED = "[kampung] mail read but the turn failed"
_ADAPTER_FAILED = "[kampung] off: adapter failed to start"


def is_wake_prompt(text: str) -> bool:
    """True for the nudge and retry prompts that open a Kampung wake turn."""
    return bool(_WAKE_PROMPT.match(text or ""))


def _say(console: Console, line: str) -> None:
    """Print a Kampung status line verbatim (no Rich markup in `[kampung]`)."""
    console.print(line, markup=False, highlight=False)


class _KampungRepl:
    """The REPL's Kampung pieces while Kampung is on."""

    def __init__(self, link: KampungLink, prompt_session: PromptSession) -> None:
        self.link = link
        self.state = MailState()
        self.waker = PromptWaker(prompt_session)
        self.recorder = TurnRecorder()
        self.watcher = Watcher(link, self.state, self.waker.request)

    def human_turn(self) -> None:
        threading.Thread(target=self._send_human_turn, daemon=True).start()

    def _send_human_turn(self) -> None:
        try:
            self.link.human_turn()
        except Exception as e:  # a thread traceback would land in the prompt
            logger.debug("kampung human-turn failed: %s", e)

    def mail_waiting(self) -> bool:
        """End-of-turn peek: is unhandled mail waiting? Never raises."""
        try:
            peek = self.link.peek()
        except SessionGone:
            try:
                self.link.reregister()
            except Exception as e:
                logger.warning("kampung re-register failed: %s", e)
            return False
        except Exception as e:
            logger.warning("kampung end-of-turn peek failed: %s", e)
            return False
        return self.state.update(peek)  # new mail only, per the marker

    def stop(self) -> None:
        """Stop the watcher, then end the session. Idempotent, never raises."""
        try:
            self.watcher.stop()
        except Exception as e:
            logger.warning("kampung watcher stop failed: %s", e)
        self.link.close()


def _start_kampung(
    config: SessionConfig,
    workspace: Workspace,
    session_id: str,
    prompt_session: PromptSession,
    console: Console,
) -> _KampungRepl | None:
    """Register and start watching, or print why Kampung is off. Never raises."""
    if not config.kampung.enabled:
        return None  # not configured: say nothing
    link = None
    try:
        reason = why_off(config)
        if reason is None:
            link = KampungLink(config, workspace.root, session_id)
            address = link.start()
            kampung = _KampungRepl(link, prompt_session)
            kampung.watcher.start()
    except KampungOff as e:
        reason = str(e)
    except Exception as e:
        reason = f"kampung is off: {type(e).__name__}: {e}"
    if reason is not None:
        if link is not None:
            link.close()
        _say(console, f"[kampung] off: {reason.removeprefix('kampung is off: ')}")
        return None
    _say(console, address)
    for warning in link.warnings:
        _say(console, f"[kampung] {warning}")
    return kampung


# Signals that should end the REPL through its `finally` blocks, so the
# Kampung session is ended on the server: hangup, and `kill` (SIGTERM, how a
# supervisor or a restart stops the process).
_EXIT_SIGNALS = ("SIGHUP", "SIGTERM")


def _install_exit_signals() -> list[tuple[int, Any]]:
    """Make SIGHUP and SIGTERM raise SystemExit so `finally` blocks run."""

    def _exit(signum, _frame):
        raise SystemExit(128 + signum)

    installed: list[tuple[int, Any]] = []
    for name in _EXIT_SIGNALS:
        sig = getattr(signal, name, None)
        if sig is None:
            continue
        try:
            installed.append((sig, signal.signal(sig, _exit)))
        except ValueError:  # not the main thread
            break
    return installed


def _restore_exit_signals(installed: list[tuple[int, Any]]) -> None:
    for sig, previous in installed:
        with contextlib.suppress(ValueError, TypeError):
            signal.signal(sig, previous or signal.SIG_DFL)


def _wake_cycle(
    kampung: _KampungRepl,
    console: Console,
    run_turn: Callable[..., bool],
) -> None:
    """One nudge turn, one retry if the mail wasn't read, then mark it handled."""
    state, recorder = kampung.state, kampung.recorder
    n = state.wakeable
    target = state.wake_target()
    if n == 0 or target is None:
        return  # the mail went away since it was seen; nothing to wake for
    _say(console, f"[kampung] {n} message(s) waiting, waking")
    try:
        ok = run_turn(_NUDGE.format(n=n), wake=True)
        if not recorder.inbox_ok:
            ok = run_turn(_RETRY_NUDGE.format(n=state.wakeable or n), wake=True)
        if not recorder.inbox_ok:
            _say(console, _NOT_READ)
            logger.warning(_NOT_READ)
        elif not ok:
            _say(console, _READ_FAILED)
            logger.warning(_READ_FAILED)
    finally:
        state.mark_handled(target)
