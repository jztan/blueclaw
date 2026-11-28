"""PromptWaker against a real prompt_toolkit PromptSession on a pipe input."""

import threading
import time

import pytest
from prompt_toolkit import PromptSession
from prompt_toolkit.input import create_pipe_input
from prompt_toolkit.output import DummyOutput

from blueclaw.kampung import PromptWake, PromptWaker

TIMEOUT = 5.0


@pytest.fixture
def session():
    with create_pipe_input() as inp:
        yield PromptSession(input=inp, output=DummyOutput()), inp


def _start(waker):
    """Run waker.prompt in a worker thread; returns (thread, result box)."""
    box = {}
    t = threading.Thread(target=lambda: box.update(r=waker.prompt("> ")), daemon=True)
    t.start()
    return t, box


def _wait_for(cond):
    deadline = time.monotonic() + TIMEOUT
    while not cond():
        assert time.monotonic() < deadline, "timed out waiting"
        time.sleep(0.01)


def _wait_prompt(sess, text=""):
    _wait_for(lambda: sess.app.is_running and sess.app.current_buffer.text == text)


def _result(t, box):
    t.join(TIMEOUT)
    assert not t.is_alive(), "prompt did not return"
    return box["r"]


def test_wake_at_empty_prompt_returns_promptwake(session):
    sess, _ = session
    waker = PromptWaker(sess)
    t, box = _start(waker)
    _wait_prompt(sess)
    waker.request()
    assert _result(t, box) == PromptWake("")


def test_typed_line_wins_over_pending_wake(session):
    sess, inp = session
    waker = PromptWaker(sess)
    t, box = _start(waker)
    _wait_prompt(sess)
    inp.send_text("hi")
    _wait_prompt(sess, "hi")
    waker.request()
    inp.send_text("\r")
    assert _result(t, box) == "hi"
    t, box = _start(waker)
    assert _result(t, box) == PromptWake("")


def test_half_typed_line_wakes_after_idle_and_is_restored(session):
    sess, inp = session
    waker = PromptWaker(sess, idle_timeout=0.3)
    t, box = _start(waker)
    _wait_prompt(sess)
    inp.send_text("draft")
    _wait_prompt(sess, "draft")
    waker.request()
    assert _result(t, box) == PromptWake("draft")
    t, box = _start(waker)
    _wait_prompt(sess, "draft")
    inp.send_text("\r")
    assert _result(t, box) == "draft"


def test_wake_between_prompts_not_lost(session):
    sess, _ = session
    waker = PromptWaker(sess)
    waker.request()
    t, box = _start(waker)
    assert _result(t, box) == PromptWake("")


def test_repeated_requests_wake_once_after_idle(session):
    sess, inp = session
    waker = PromptWaker(sess, idle_timeout=0.3)
    t, box = _start(waker)
    _wait_prompt(sess)
    inp.send_text("x")
    _wait_prompt(sess, "x")
    for _ in range(5):
        waker.request()
    assert _result(t, box) == PromptWake("x")
