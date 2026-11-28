"""Per-turn token usage for long-lived agents.

Strands' accumulated_usage grows for the life of the Agent. Terminal, HTTP
and Kampung turns reuse one agent, so traces must record only the latest
invocation (experiment: turn 5 reported 123,451 tokens, real 33,979).
"""

from datetime import datetime, timezone
from io import StringIO
from unittest.mock import MagicMock

from rich.console import Console
from strands import Agent
from strands.models.model import Model
from strands.telemetry.metrics import EventLoopMetrics

from blueclaw.observer import ObserverHooks, invocation_usage
from blueclaw.runner import _partial_trace_and_record
from blueclaw.session import build_trace_and_record


def _usage(inp, out):
    return {"inputTokens": inp, "outputTokens": out, "totalTokens": inp + out}


def _two_turn_metrics():
    """Real Strands metrics after turn 1 (1000/100) and turn 2 (500/50)."""
    metrics = EventLoopMetrics()
    metrics.reset_usage_metrics()
    metrics.update_usage(_usage(1000, 100))
    metrics.reset_usage_metrics()
    metrics.update_usage(_usage(500, 50))
    return metrics


def _config():
    cfg = MagicMock()
    cfg.model_id = "claude-haiku-4-5-20251001"
    cfg.context_strategy = "mask"
    return cfg


def _observer():
    return ObserverHooks(console=Console(file=StringIO()), quiet=True)


def test_invocation_usage_is_latest_call_only():
    metrics = _two_turn_metrics()
    assert metrics.accumulated_usage["totalTokens"] == 1650
    assert invocation_usage(metrics)["totalTokens"] == 550


def test_invocation_usage_falls_back_to_accumulated():
    metrics = MagicMock(spec=["accumulated_usage"])
    metrics.accumulated_usage = _usage(10, 5)
    assert invocation_usage(metrics) == _usage(10, 5)


def test_invocation_usage_handles_missing_metrics():
    assert invocation_usage(None) == {}


def test_trace_records_only_this_turns_tokens_and_cost():
    result = MagicMock()
    result.metrics = _two_turn_metrics()
    now = datetime.now(timezone.utc)
    trace, record = build_trace_and_record(
        result, "goal", _observer(), _config(), "run-1", now, now
    )
    assert trace.total_tokens == 550
    assert record.tokens == 550
    assert abs(trace.total_cost - (500 * 0.80 + 50 * 4.0) / 1e6) < 1e-9


def test_partial_trace_records_latest_invocation():
    agent = MagicMock()
    agent.event_loop_metrics = _two_turn_metrics()
    now = datetime.now(timezone.utc)
    trace, record = _partial_trace_and_record(
        observer=_observer(),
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
    assert trace.total_tokens == 550
    assert record.tokens == 550


class _FixedUsageModel(Model):
    """Answers every call with text and 10 in / 5 out tokens."""

    def update_config(self, **model_config):
        pass

    def get_config(self):
        return {"model_id": "deterministic"}

    async def structured_output(
        self, output_model, prompt, system_prompt=None, **kwargs
    ):
        raise NotImplementedError
        yield

    async def stream(self, messages, tool_specs=None, system_prompt=None, **kwargs):
        yield {"messageStart": {"role": "assistant"}}
        yield {"contentBlockStart": {"contentBlockIndex": 0, "start": {}}}
        yield {"contentBlockDelta": {"contentBlockIndex": 0, "delta": {"text": "ok"}}}
        yield {"contentBlockStop": {"contentBlockIndex": 0}}
        yield {"messageStop": {"stopReason": "end_turn"}}
        yield {
            "metadata": {
                "usage": {"inputTokens": 10, "outputTokens": 5, "totalTokens": 15},
                "metrics": {"latencyMs": 1},
            }
        }


def test_real_agent_second_turn_reports_its_own_tokens():
    """A long-lived Strands Agent, called twice, as terminal/Kampung do."""
    agent = Agent(model=_FixedUsageModel(), callback_handler=None)
    observer = _observer()
    now = datetime.now(timezone.utc)
    agent("turn one")
    second = agent("turn two")
    assert agent.event_loop_metrics.accumulated_usage["totalTokens"] == 30
    trace, record = build_trace_and_record(
        second, "turn two", observer, _config(), "run-2", now, now
    )
    assert trace.total_tokens == 15
    assert record.tokens == 15
