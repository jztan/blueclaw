"""Kampung mail detection: the new-mail rule, the handled marker, the watcher."""

from __future__ import annotations

import logging
import threading
import time
from typing import Callable

from blueclaw.kampung.link import KampungLink, SessionGone

logger = logging.getLogger(__name__)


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
