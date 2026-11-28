"""Per-turn token usage for long-lived agents.

Strands' accumulated_usage grows for the life of the Agent. Terminal, HTTP
and Kampung turns reuse one agent, so traces must record the delta since
the turn started (experiment: turn 5 reported 123,451 tokens, real 33,979).
"""

from datetime import datetime, timezone
from io import StringIO
from unittest.mock import MagicMock

from rich.console import Console
from strands.hooks import BeforeInvocationEvent

from blueclaw.observer import ObserverHooks
from blueclaw.runner import _partial_trace_and_record
from blueclaw.session import build_trace_and_record


def _observer():
    return ObserverHooks(console=Console(file=StringIO()), quiet=True)


def _agent_with_usage(inp, out):
    agent = MagicMock()
    agent.event_loop_metrics.accumulated_usage = {
        "inputTokens": inp,
        "outputTokens": out,
        "totalTokens": inp + out,
    }
    return agent


def _config():
    cfg = MagicMock()
    cfg.model_id = "claude-haiku-4-5-20251001"
    cfg.context_strategy = "mask"
    return cfg


def test_observer_registers_before_invocation():
    obs = _observer()
    registry = MagicMock()
    obs.register_hooks(registry)
    registry.add_callback.assert_any_call(BeforeInvocationEvent, obs.before_invocation)


def test_trace_records_only_this_turns_tokens():
    obs = _observer()
    agent = _agent_with_usage(1000, 100)  # usage left over from turn 1
    obs.before_invocation(MagicMock(agent=agent))
    # turn 2 adds 500 in / 50 out
    agent.event_loop_metrics.accumulated_usage = {
        "inputTokens": 1500,
        "outputTokens": 150,
        "totalTokens": 1650,
    }
    result = MagicMock()
    result.metrics = agent.event_loop_metrics
    now = datetime.now(timezone.utc)
    trace, record = build_trace_and_record(
        result, "goal", obs, _config(), "run-1", now, now
    )
    assert trace.total_tokens == 550
    assert record.tokens == 550
    # cost is computed from the delta, not the running total
    assert abs(trace.total_cost - (500 * 0.80 + 50 * 4.0) / 1e6) < 1e-9


def test_first_turn_without_baseline_is_unchanged():
    obs = _observer()
    result = MagicMock()
    result.metrics.accumulated_usage = {
        "inputTokens": 100,
        "outputTokens": 50,
        "totalTokens": 150,
    }
    now = datetime.now(timezone.utc)
    trace, _ = build_trace_and_record(result, "g", obs, _config(), "r", now, now)
    assert trace.total_tokens == 150


def test_partial_trace_records_delta():
    obs = _observer()
    agent = _agent_with_usage(2000, 200)
    obs.before_invocation(MagicMock(agent=agent))
    agent.event_loop_metrics.accumulated_usage = {
        "inputTokens": 2300,
        "outputTokens": 230,
        "totalTokens": 2530,
    }
    now = datetime.now(timezone.utc)
    trace, record = _partial_trace_and_record(
        observer=obs,
        agent=agent,
        goal="g",
        source="terminal",
        conversation_id=None,
        start_time=now,
        end_time=now,
        config=_config(),
        run_id="r",
        status="error",
        reason="exception",
        original_reason=None,
        usage_complete=False,
    )
    assert trace.total_tokens == 330
    assert record.tokens == 330


def test_delta_never_negative():
    obs = _observer()
    obs.before_invocation(MagicMock(agent=_agent_with_usage(900, 100)))
    usage = obs.turn_usage({"inputTokens": 5, "outputTokens": 5, "totalTokens": 10})
    assert usage == {"inputTokens": 0, "outputTokens": 0, "totalTokens": 0}
