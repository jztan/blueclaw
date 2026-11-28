"""Kampung peer messaging for the interactive REPL.

- link: the gate (may Kampung start) and the HTTP registration
- mail: the new-mail rule, the handled marker and the watcher thread
- prompt: the REPL prompt that ends for mail
- recorder: what a turn did with the inbox and send tools
- repl: the REPL-side wiring used by blueclaw.session
"""

from blueclaw.kampung.link import (
    KampungLink,
    KampungOff,
    SessionGone,
    load_client_config,
    why_off,
)
from blueclaw.kampung.mail import MailState, Watcher, is_new_mail
from blueclaw.kampung.prompt import PromptWake, PromptWaker
from blueclaw.kampung.recorder import TurnRecorder

__all__ = [
    "KampungLink",
    "KampungOff",
    "MailState",
    "PromptWake",
    "PromptWaker",
    "SessionGone",
    "TurnRecorder",
    "Watcher",
    "is_new_mail",
    "load_client_config",
    "why_off",
]
