"""run_chat_loop with Kampung: idle wake, retry, follow-up, deadline, shutdown."""

from __future__ import annotations

import asyncio
import contextlib
import io
import json
import signal
import threading

import pytest
from rich.console import Console

from blueclaw import session as session_mod
from blueclaw.approval import ApprovalHooks
from blueclaw.cancellation import CancellationControl
from blueclaw.kampung import PromptWake
from blueclaw.kampung import repl as repl_mod
from blueclaw.models import SessionConfig
from blueclaw.observer import ObserverHooks
from blueclaw.runner import RunnerCtx
from blueclaw.workspace import Workspace

ADDRESS = "[kampung] reachable as kmac/blueclaw-agent#3f"
NUDGE = (
    "2 Kampung message(s) waiting. Call the kampung inbox tool with no arguments"
    " to read them. Reply to every message whose mode is ask with the kampung send"
    " tool, reply_to set to its id and mode tell: give the answer or the result,"
    " or, if you decide not to do what it asks, say so and why. Never leave an"
    " ask without a reply."
)
RETRY = (
    "You have 2 unread Kampung message(s). Call the kampung inbox tool now with"
    " no arguments, then reply to every ask with send, reply_to set to its id and"
    " mode tell, even when you decline it."
)


def _inbox(*ids, body="fix the build"):
    msgs = [
        {
            "id": i,
            "from": "laptop/api#3f",
            "reply_to": None,
            "mode": "ask",
            "body": body,
        }
        for i in ids
    ]
    return {"status": "success", "content": [{"text": json.dumps({"messages": msgs})}]}


def _mail(n=2, newest="msg_b"):
    return {"wakeable": n, "newest": newest}


class FakeLink:
    def __init__(self, events, peeks=()):
        self.events = events
        self.peeks = list(peeks)
        self.warnings = ["kampung attachments won't work: test warning"]
        self.human_turns = 0

    def start(self):
        self.events.append("start")
        return ADDRESS

    def peek(self):
        self.events.append("peek")
        item = self.peeks.pop(0) if self.peeks else {"wakeable": 0}
        if isinstance(item, BaseException):
            raise item
        return item

    def human_turn(self):
        self.human_turns += 1

    def reregister(self):
        self.events.append("reregister")

    def close(self):  # idempotent, like KampungLink.close
        if "close" not in self.events:
            self.events.append("close")

    def extra_mcp(self):
        return ["kampung-spec"]


class FakeWatcher:
    instances: list = []

    def __init__(self, link, state, on_new_mail, **_kw):
        self.events = link.events
        self.state = state
        self.on_new_mail = on_new_mail
        FakeWatcher.instances.append(self)

    def start(self):
        self.events.append("watcher.start")

    def stop(self):  # idempotent, like Watcher.stop
        if "watcher.stop" not in self.events:
            self.events.append("watcher.stop")

    def deliver(self, peek):
        """What the real watcher does on one poll."""
        if self.state.update(peek):
            self.on_new_mail()


class FakeWaker:
    """Scripted prompt results; callables run at prompt time."""

    script: list = []

    def __init__(self, _session, idle_timeout=60.0):
        self.requests = 0

    def request(self):
        self.requests += 1

    def prompt(self, _message):
        if not FakeWaker.script:
            raise EOFError
        item = FakeWaker.script.pop(0)
        if callable(item):
            item = item()
        if isinstance(item, BaseException):
            raise item
        return item


class _Result:
    def __init__(self, text="ok", stop_reason="end_turn"):
        self.message = {"role": "assistant", "content": [{"text": text}]}
        self.metrics = type("M", (), {"accumulated_usage": {}})()
        self.stop_reason = stop_reason


class StubAgent:
    """Each call runs the next behaviour(ctx, agent_input) -> result."""

    def __init__(self, behaviours):
        self.behaviours = list(behaviours)
        self.calls: list[tuple] = []
        self.messages: list = []
        self.ctx = None

    def __call__(self, agent_input):
        approval = self.ctx.approval
        self.calls.append((agent_input, approval.scripted))
        behaviour = self.behaviours.pop(0) if self.behaviours else _answer
        return behaviour(self.ctx, agent_input)


def _answer(_ctx, _input):
    return _Result()


def _reads_inbox(*ids):
    def run(ctx, _input):
        ctx.observer.kampung.on_tool_result("mcp_kampung_inbox", _inbox(*ids))
        return _Result("read it")

    return run


@pytest.fixture
def harness(tmp_path, monkeypatch):
    events: list = []
    FakeWatcher.instances = []
    FakeWaker.script = []
    h = type("H", (), {})()
    h.events = events
    h.workspace = Workspace(tmp_path)
    h.config = SessionConfig()
    h.config.kampung.enabled = True
    h.out = io.StringIO()
    h.console = Console(file=h.out, width=200)
    h.link = FakeLink(events)
    h.agent = StubAgent([])
    h.runner_kwargs = {}
    h.finalize_errors = []

    @contextlib.contextmanager
    def fake_runner_session(config, workspace, model, **kwargs):
        h.runner_kwargs = kwargs
        observer = ObserverHooks(console=Console(file=io.StringIO()), quiet=True)
        observer.mcp_clients = []
        observer.conversation_manager = None
        observer.approval = ApprovalHooks(config, scripted=False)
        ctx = RunnerCtx(
            observer=observer, agent=h.agent, cancellation=CancellationControl()
        )
        if hasattr(h.agent, "cancel"):
            ctx.cancellation.attach(h.agent)
        h.agent.ctx = ctx
        h.ctx = ctx
        try:
            yield ctx
        finally:
            events.append("mcp_cleanup")

    import blueclaw.runner as runner_mod

    real_finalize_error = runner_mod.finalize_error

    def spy_finalize_error(*args, **kwargs):
        h.finalize_errors.append(kwargs)
        return real_finalize_error(*args, **kwargs)

    monkeypatch.setattr(runner_mod, "runner_session", fake_runner_session)
    monkeypatch.setattr(runner_mod, "finalize_error", spy_finalize_error)
    monkeypatch.setattr(repl_mod, "why_off", lambda _c: None)
    monkeypatch.setattr(repl_mod, "KampungLink", lambda *a, **k: h.link)
    monkeypatch.setattr(repl_mod, "Watcher", FakeWatcher)
    monkeypatch.setattr(repl_mod, "PromptWaker", FakeWaker)

    def run(script, model=None):
        FakeWaker.script = list(script)
        session_mod.run_chat_loop(h.workspace, h.console, h.config, model=model)

    h.run = run
    h.text = lambda: h.out.getvalue()
    return h


def _history(h):
    return h.workspace.read_history()


def _wake():
    return PromptWake("")


def _off_harness(tmp_path, monkeypatch, why):
    from tests.helpers.runner_stubs import install_stub_runner

    install_stub_runner(monkeypatch)
    monkeypatch.setattr(repl_mod, "why_off", why)

    def boom(*_a, **_k):
        raise AssertionError("no link when kampung is off")

    monkeypatch.setattr(repl_mod, "KampungLink", boom)
    prompts = iter(["hi"])

    class _Prompt:
        def prompt(self, _label):
            try:
                return next(prompts)
            except StopIteration:
                raise EOFError

    monkeypatch.setattr(session_mod, "PromptSession", _Prompt)
    out = io.StringIO()
    return out, Console(file=out, width=200), Workspace(tmp_path)


def test_kampung_off_prints_reason_and_runs_normally(tmp_path, monkeypatch):
    out, console, ws = _off_harness(
        tmp_path, monkeypatch, lambda _c: "kampung is off: no kampung config"
    )
    config = SessionConfig()
    config.kampung.enabled = True
    session_mod.run_chat_loop(ws, console, config)
    assert "[kampung] off: no kampung config" in out.getvalue()
    assert [r.goal for r in ws.read_history()] == ["hi"]


def test_kampung_disabled_prints_nothing(tmp_path, monkeypatch):
    def never(_c):
        raise AssertionError("why_off is not consulted when disabled")

    out, console, ws = _off_harness(tmp_path, monkeypatch, never)
    session_mod.run_chat_loop(ws, console, SessionConfig())
    assert "kampung" not in out.getvalue()
    assert [r.goal for r in ws.read_history()] == ["hi"]


def test_watcher_start_failure_runs_with_kampung_off(harness, monkeypatch):
    def broken_start(self):
        raise RuntimeError("cannot start thread")

    monkeypatch.setattr(FakeWatcher, "start", broken_start)
    # with kampung off the loop prompts through PromptSession directly
    monkeypatch.setattr(
        session_mod,
        "PromptSession",
        lambda: type("P", (), {"prompt": lambda _s, m: FakeWaker.prompt(None, m)})(),
    )
    harness.run(["hello"])
    assert "[kampung] off: RuntimeError: cannot start thread" in harness.text()
    assert ADDRESS not in harness.text()
    assert "close" in harness.events
    assert [c[0] for c in harness.agent.calls] == ["hello"]
    assert "peek" not in harness.events  # no follow-up: kampung is off


def test_startup_prints_address_and_warnings_and_passes_extra_mcp(harness):
    harness.run([])
    assert ADDRESS in harness.text()
    assert "kampung attachments won't work: test warning" in harness.text()
    assert harness.runner_kwargs["extra_mcp"] == ["kampung-spec"]
    assert harness.events[:2] == ["start", "watcher.start"]


def test_wake_runs_nudge_turn_with_scripted_approval_and_no_human_turn(harness):
    def wake():
        FakeWatcher.instances[0].deliver(_mail())
        return _wake()

    harness.agent.behaviours = [_reads_inbox("msg_a", "msg_b")]
    harness.run([wake])
    assert harness.agent.calls == [(NUDGE, True)]
    assert harness.ctx.approval.scripted is False  # restored after the turn
    assert harness.link.human_turns == 0
    assert "[kampung] 2 message(s) waiting, waking" in harness.text()


def test_typed_turn_is_not_scripted_and_sends_human_turn(harness):
    harness.run(["hello"])
    assert harness.agent.calls == [("hello", False)]
    for _ in range(50):
        if harness.link.human_turns:
            break
        threading.Event().wait(0.01)
    assert harness.link.human_turns == 1


def test_wake_turn_goal_and_kampung_messages_in_history(harness):
    def wake():
        FakeWatcher.instances[0].deliver(_mail())
        return _wake()

    harness.agent.behaviours = [_reads_inbox("msg_a", "msg_b")]
    harness.run([wake])
    (record,) = _history(harness)
    assert record.goal == "kampung laptop/api#3f msg_a: fix the build (+1 more)"
    assert [m["id"] for m in record.kampung_messages] == ["msg_a", "msg_b"]
    (trace,) = harness.workspace.list_traces(limit=5)
    assert trace.goal == record.goal


def test_typed_turn_that_reads_inbox_records_kampung_messages(harness):
    harness.agent.behaviours = [_reads_inbox("msg_a")]
    harness.run(["check mail"])
    (record,) = _history(harness)
    assert record.goal == "check mail"
    assert [m["id"] for m in record.kampung_messages] == ["msg_a"]


def test_wake_without_inbox_retries_once_then_reports(harness, caplog):
    def wake():
        FakeWatcher.instances[0].deliver(_mail())
        return _wake()

    harness.agent.behaviours = [_answer, _answer]
    with caplog.at_level("WARNING"):
        harness.run([wake, _wake])  # second wake: mail handled, not due
    assert [c[0] for c in harness.agent.calls] == [NUDGE, RETRY]
    line = "[kampung] mail not read after a retry; it stays in the inbox"
    assert line in harness.text()
    assert line in caplog.text
    goals = [r.goal for r in _history(harness)]
    assert goals == ["kampung wake (no mail read)"] * 2
    # marker advanced: the same mail is not due any more
    assert not FakeWatcher.instances[0].state.due()


def test_wake_retry_that_reads_inbox_does_not_report(harness):
    def wake():
        FakeWatcher.instances[0].deliver(_mail())
        return _wake()

    harness.agent.behaviours = [_answer, _reads_inbox("msg_a")]
    harness.run([wake])
    assert [c[0] for c in harness.agent.calls] == [NUDGE, RETRY]
    assert "mail not read" not in harness.text()


def test_prompt_wake_ignored_when_mail_not_due(harness):
    harness.run([_wake, _wake])
    assert harness.agent.calls == []


def test_end_of_turn_followup_after_typed_turn_only_once(harness):
    harness.link.peeks = [_mail(), _mail()]
    harness.agent.behaviours = [_answer, _answer, _answer]  # nudge never reads
    harness.run(["hello"])
    inputs = [c[0] for c in harness.agent.calls]
    # typed turn, one follow-up wake cycle (nudge + its retry); no chaining
    assert inputs == ["hello", NUDGE, RETRY]
    assert harness.events.count("peek") == 1


def test_no_followup_when_no_mail_after_typed_turn(harness):
    harness.run(["hello"])
    assert [c[0] for c in harness.agent.calls] == ["hello"]


def test_end_of_turn_peek_errors_never_reach_the_repl(harness):
    from blueclaw.kampung import KampungOff, SessionGone

    harness.link.peeks = [SessionGone("session_ended"), KampungOff("peek failed")]
    harness.run(["one", "two"])
    assert [c[0] for c in harness.agent.calls] == ["one", "two"]
    assert "reregister" in harness.events
    assert "session error" not in harness.text()


def test_mail_during_turn_does_not_interrupt(harness):
    seen = {}

    def typed(ctx, _input):
        FakeWatcher.instances[0].deliver(_mail())  # watcher fires mid-turn
        FakeWatcher.instances[0].deliver(_mail())  # level-triggered: again
        seen["calls_during_turn"] = len(harness.agent.calls)
        return _Result()

    harness.link.peeks = [_mail()]
    harness.agent.behaviours = [typed, _reads_inbox("msg_a", "msg_b")]
    # the pending requests surface as a PromptWake after the follow-up ran
    harness.run(["hello", _wake])
    assert seen["calls_during_turn"] == 1
    assert [c[0] for c in harness.agent.calls] == ["hello", NUDGE]


def test_held_send_is_printed(harness):
    def sends(ctx, _input):
        ctx.observer.kampung.on_tool_result(
            "kampung_send",
            {
                "status": "success",
                "content": [{"text": json.dumps({"wake": False, "reason": "pair_b"})}],
            },
            {"to": "laptop/api#3f"},
        )
        return _Result()

    harness.agent.behaviours = [sends]
    harness.run(["reply to them"])
    assert (
        "[kampung] reply stored without waking laptop/api#3f: pair_b" in harness.text()
    )


def test_wake_turn_error_records_kampung_messages_via_finalize_error(harness):
    def reads_then_raises(ctx, _input):
        ctx.observer.kampung.on_tool_result("inbox", _inbox("msg_a"))
        raise RuntimeError("model exploded")

    def wake():
        FakeWatcher.instances[0].deliver(_mail())
        return _wake()

    harness.agent.behaviours = [reads_then_raises]
    harness.run([wake])
    (err,) = harness.finalize_errors
    assert err["goal"] == "kampung laptop/api#3f msg_a: fix the build"
    assert [m["id"] for m in err["kampung_messages"]] == ["msg_a"]
    # inbox was read, so no retry
    assert len(harness.agent.calls) == 1


def test_wake_turn_timeout_stops_turn_and_records_timeout(harness):
    harness.config.kampung.wake_turn_timeout_minutes = 0.0005  # 30 ms

    def blocks(ctx, _input):
        assert ctx.cancellation.event.wait(5), "deadline never fired"
        return _Result(stop_reason="cancelled")

    def wake():
        FakeWatcher.instances[0].deliver(_mail())
        return _wake()

    harness.agent.behaviours = [blocks, _reads_inbox("msg_a")]
    harness.run([wake])
    first = _history(harness)[0]
    assert first.status == "error"
    assert first.termination_reason == "kampung_timeout"
    # the retry turn starts with a reset control and completes
    assert _history(harness)[1].status == "success"


class _SlowModel:
    """Strands model: first call streams slowly (until cancelled); later fast."""

    def __init__(self):
        self.calls = 0

    def update_config(self, **_kw):
        pass

    def get_config(self):
        return {"model_id": "deterministic"}

    async def structured_output(self, *a, **k):
        raise NotImplementedError
        yield

    async def stream(self, messages, tool_specs=None, system_prompt=None, **kwargs):
        self.calls += 1
        slow = self.calls == 1
        yield {"messageStart": {"role": "assistant"}}
        yield {"contentBlockStart": {"contentBlockIndex": 0, "start": {}}}
        for _ in range(250 if slow else 1):
            if slow:
                await asyncio.sleep(0.02)
            yield {
                "contentBlockDelta": {"contentBlockIndex": 0, "delta": {"text": "x"}}
            }
        yield {"contentBlockStop": {"contentBlockIndex": 0}}
        yield {"messageStop": {"stopReason": "end_turn"}}
        yield {
            "metadata": {
                "usage": {"inputTokens": 1, "outputTokens": 1, "totalTokens": 2},
                "metrics": {"latencyMs": 1},
            }
        }


def test_turn_after_timed_out_wake_turn_runs_normally(harness):
    """A real Strands Agent cancelled by the deadline answers the next turn."""
    from strands import Agent
    from strands.models.model import Model

    model_cls = type("SlowModel", (_SlowModel, Model), {})
    agent = Agent(model=model_cls(), callback_handler=None)
    harness.agent = agent
    harness.config.kampung.wake_turn_timeout_minutes = 0.002  # 120 ms

    def wake():
        FakeWatcher.instances[0].deliver(_mail())
        return _wake()

    harness.run([wake, "after the timeout"])
    statuses = [(r.status, r.termination_reason) for r in _history(harness)]
    # wake turn timed out; its retry and the typed turn complete normally
    assert statuses[0] == ("error", "kampung_timeout")
    assert statuses[1:] == [("success", None), ("success", None)]
    assert _history(harness)[-1].goal == "after the timeout"


def test_close_before_updater_wait_on_exit(harness, monkeypatch):
    def fake_wait(self, timeout=15.0):
        harness.events.append("updater.wait")

    monkeypatch.setattr(session_mod.BackgroundContextUpdater, "trigger", lambda *a: 0)
    monkeypatch.setattr(session_mod.BackgroundContextUpdater, "wait", fake_wait)
    harness.run(["one", "two"], model=object())
    tail = [e for e in harness.events if e in ("watcher.stop", "close", "mcp_cleanup")]
    assert tail[:3] == ["watcher.stop", "close", "mcp_cleanup"]
    assert harness.events.index("close") < harness.events.index("updater.wait")
    assert harness.events.index("mcp_cleanup") < harness.events.index("updater.wait")


def test_close_runs_on_keyboardinterrupt_mid_turn(harness):
    def interrupted(_ctx, _input):
        raise KeyboardInterrupt

    harness.agent.behaviours = [interrupted]
    with pytest.raises(KeyboardInterrupt):
        harness.run(["hello"])
    assert harness.events[-3:] == ["watcher.stop", "close", "mcp_cleanup"]


def test_close_runs_on_eof_at_prompt(harness):
    harness.run([EOFError()])
    assert harness.events[-3:] == ["watcher.stop", "close", "mcp_cleanup"]


def test_close_runs_on_sighup(harness):
    previous = signal.getsignal(signal.SIGHUP)

    def hangup():
        handler = signal.getsignal(signal.SIGHUP)
        handler(signal.SIGHUP, None)

    with pytest.raises(SystemExit):
        harness.run([hangup])
    assert harness.events[-3:] == ["watcher.stop", "close", "mcp_cleanup"]
    assert signal.getsignal(signal.SIGHUP) == previous


def test_close_runs_on_sigterm(harness):
    # A restart by `kill` (SIGTERM) must end the Kampung session too, or the
    # old session stays listed (experiment: #92 after a SIGTERM restart).
    previous = signal.getsignal(signal.SIGTERM)

    def terminate():
        handler = signal.getsignal(signal.SIGTERM)
        handler(signal.SIGTERM, None)

    with pytest.raises(SystemExit) as exc:
        harness.run([terminate])
    assert exc.value.code == 128 + signal.SIGTERM
    assert harness.events[-3:] == ["watcher.stop", "close", "mcp_cleanup"]
    assert signal.getsignal(signal.SIGTERM) == previous


def test_no_followup_for_reported_mail_but_newer_mail_follows_up(harness):
    def wake():
        FakeWatcher.instances[0].deliver(_mail(newest="msg_b"))
        return _wake()

    # same stuck mail after the report, then newer mail
    harness.link.peeks = [_mail(newest="msg_b"), _mail(n=3, newest="msg_c")]
    harness.agent.behaviours = [_answer, _answer, _answer, _answer, _answer]
    harness.run([wake, "one", "two"])
    inputs = [c[0] for c in harness.agent.calls]
    retry3 = RETRY.replace("You have 2", "You have 3")
    nudge3 = NUDGE.replace("2 Kampung", "3 Kampung")
    assert inputs == [NUDGE, RETRY, "one", "two", nudge3, retry3]


def test_wake_cycle_skips_when_mail_went_away():
    from blueclaw.kampung import MailState, TurnRecorder

    state = MailState()
    state.update(_mail(newest="msg_a"))
    state.mark_handled("msg_a")
    state.update({"wakeable": 0, "newest": None})
    kampung = type("K", (), {"state": state, "recorder": TurnRecorder()})()
    out = io.StringIO()
    calls = []
    repl_mod._wake_cycle(
        kampung, Console(file=out), lambda *a, **k: calls.append(a) or True
    )
    assert calls == []
    assert out.getvalue() == ""
    # marker kept: the handled mail does not come back as new
    assert not state.update(_mail(newest="msg_a"))


def test_human_turn_failure_is_swallowed(harness, monkeypatch):
    attempted = threading.Event()
    hooked = []
    monkeypatch.setattr(threading, "excepthook", lambda args: hooked.append(args))

    def raising_human_turn():
        attempted.set()
        raise RuntimeError("unexpected")

    harness.link.human_turn = raising_human_turn
    harness.run(["hello", "again"])
    assert attempted.wait(2)
    for t in threading.enumerate():
        if t is not threading.current_thread() and t.daemon:
            t.join(0.5)
    assert hooked == []
    assert [c[0] for c in harness.agent.calls] == ["hello", "again"]


READ_FAILED = "[kampung] mail read but the turn failed"


def test_wake_turn_that_read_mail_then_errored_says_so(harness):
    def reads_then_raises(ctx, _input):
        ctx.observer.kampung.on_tool_result("inbox", _inbox("msg_a"))
        raise RuntimeError("model exploded")

    def wake():
        FakeWatcher.instances[0].deliver(_mail())
        return _wake()

    harness.agent.behaviours = [reads_then_raises]
    harness.run([wake])
    assert READ_FAILED in harness.text()
    assert "mail not read" not in harness.text()


def test_wake_turn_that_read_mail_then_timed_out_says_so(harness):
    harness.config.kampung.wake_turn_timeout_minutes = 0.0005  # 30 ms

    def reads_then_blocks(ctx, _input):
        ctx.observer.kampung.on_tool_result("inbox", _inbox("msg_a"))
        assert ctx.cancellation.event.wait(5), "deadline never fired"
        return _Result(stop_reason="cancelled")

    def wake():
        FakeWatcher.instances[0].deliver(_mail())
        return _wake()

    harness.agent.behaviours = [reads_then_blocks]
    harness.run([wake])
    assert len(harness.agent.calls) == 1  # read, so no retry
    assert _history(harness)[0].termination_reason == "kampung_timeout"
    assert READ_FAILED in harness.text()


def test_wake_turn_that_read_mail_and_finished_is_quiet(harness):
    def wake():
        FakeWatcher.instances[0].deliver(_mail())
        return _wake()

    harness.agent.behaviours = [_reads_inbox("msg_a")]
    harness.run([wake])
    assert READ_FAILED not in harness.text()


def test_wake_with_empty_inbox_read_retries_and_keeps_marker(harness):
    def reads_nothing(ctx, _input):
        empty = {"messages": [], "more": 1}
        ctx.observer.kampung.on_tool_result(
            "inbox", {"status": "success", "content": [{"text": json.dumps(empty)}]}
        )
        return _Result()

    def wake():
        FakeWatcher.instances[0].deliver(_mail())
        return _wake()

    harness.agent.behaviours = [reads_nothing, _reads_inbox("msg_a", "msg_b")]
    harness.run([wake])
    assert [c[0] for c in harness.agent.calls] == [NUDGE, RETRY]
    assert "mail not read" not in harness.text()


def test_adapter_start_failure_falls_back_to_kampung_off(harness, monkeypatch):
    import blueclaw.runner as runner_mod

    working = runner_mod.runner_session
    entries = []

    @contextlib.contextmanager
    def picky_runner_session(config, workspace, model, **kwargs):
        entries.append(kwargs.get("extra_mcp"))
        if kwargs.get("extra_mcp"):
            raise RuntimeError("kampung-mcp adapter exited")
        with working(config, workspace, model, **kwargs) as ctx:
            yield ctx

    monkeypatch.setattr(runner_mod, "runner_session", picky_runner_session)
    monkeypatch.setattr(
        session_mod,
        "PromptSession",
        lambda: type("P", (), {"prompt": lambda _s, m: FakeWaker.prompt(None, m)})(),
    )
    harness.run(["hello"])
    assert entries == [["kampung-spec"], None]
    assert "[kampung] off: adapter failed to start" in harness.text()
    assert "session error" not in harness.text()
    assert harness.events.index("close") < harness.events.index("mcp_cleanup")
    assert [c[0] for c in harness.agent.calls] == ["hello"]
    assert "peek" not in harness.events  # no follow-up: kampung is off


def test_wake_turns_never_update_context(harness, monkeypatch):
    # Peer traffic is not the user's durable facts: a wake turn must not
    # rewrite CONTEXT.md (it reaches the system prompt of every later turn).
    triggers = []
    monkeypatch.setattr(
        session_mod.BackgroundContextUpdater,
        "trigger",
        lambda self, agent: triggers.append(len(harness.agent.calls)),
    )

    def wake():
        FakeWatcher.instances[0].deliver(_mail())
        return _wake()

    harness.agent.behaviours = [_answer, _answer, _reads_inbox("msg_a", "msg_b")]
    harness.run(["hello", "again", wake], model=object())
    assert [c[0] for c in harness.agent.calls] == ["hello", "again", NUDGE]
    assert triggers == [2]  # after "again" only; the wake turn never triggers


def test_context_snapshot_skips_wake_turns():
    messages = [
        {"role": "user", "content": [{"text": "my name is Kevin"}]},
        {"role": "assistant", "content": [{"text": "Hi Kevin"}]},
        {"role": "user", "content": [{"text": NUDGE}]},
        {"role": "assistant", "content": [{"toolUse": {"toolUseId": "t1"}}]},
        {"role": "user", "content": [{"toolResult": {"toolUseId": "t1"}}]},
        {"role": "assistant", "content": [{"text": "declined, needs confirm"}]},
        {"role": "user", "content": [{"text": RETRY}]},
        {"role": "assistant", "content": [{"text": "still declined"}]},
        {"role": "user", "content": [{"text": "I prefer tabs"}]},
        {"role": "assistant", "content": [{"text": "Noted"}]},
    ]
    snap = session_mod._snapshot_messages(messages)
    assert "Kevin" in snap and "tabs" in snap and "Noted" in snap
    assert "Kampung" not in snap
    assert "declined" not in snap
