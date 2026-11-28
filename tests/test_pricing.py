"""Model pricing (experiment finding 3: cost was None for claude-haiku-5-5).

Rates are from the official pricing page, checked 2026-11-28.
"""

from datetime import datetime, timezone
from io import StringIO
from unittest.mock import MagicMock

import pytest
from rich.console import Console
from strands.telemetry.metrics import EventLoopMetrics

from blueclaw.models import (
    MODEL_PRICING_PER_M,
    PRICING_UPDATED,
    calculate_cost,
    turn_cost,
)
from blueclaw.observer import ObserverHooks, invocation_call_usages
from blueclaw.session import build_trace_and_record

M = 1_000_000


def _usage(inp, out, cache_read=0, cache_write=0):
    u = {"inputTokens": inp, "outputTokens": out, "totalTokens": inp + out}
    if cache_read:
        u["cacheReadInputTokens"] = cache_read
    if cache_write:
        u["cacheWriteInputTokens"] = cache_write
    return u


@pytest.mark.parametrize(
    "model_id,rates",
    [
        ("claude-haiku-5-5", (0.10, 0.50)),
        ("claude-haiku-4-5", (1.0, 5.0)),
        ("claude-haiku-4-5-20251001", (1.0, 5.0)),
        ("claude-sonnet-5-5", (2.0, 10.0)),
        ("claude-sonnet-5", (2.0, 10.0)),
        ("claude-sonnet-4-6", (3.0, 15.0)),
        ("claude-opus-5-5", (4.0, 20.0)),
        ("claude-opus-5", (5.0, 25.0)),
        ("claude-opus-4-8", (5.0, 25.0)),
        ("claude-opus-4-7", (5.0, 25.0)),
        ("claude-opus-4-6", (5.0, 25.0)),
        ("claude-fable-5-2", (8.0, 40.0)),
        ("claude-fable-5-1", (10.0, 50.0)),
        ("claude-fable-5", (10.0, 50.0)),
    ],
)
def test_list_prices(model_id, rates):
    assert MODEL_PRICING_PER_M[model_id] == rates
    # 10K tokens keeps every model in its base tier.
    cost = calculate_cost(model_id, 10_000, 10_000)
    assert cost * 100 == pytest.approx(sum(rates))


@pytest.mark.parametrize(
    "model_id,per_m",
    [
        ("claude-haiku-5-5", 0.01),
        ("claude-sonnet-5-5", 0.10),
        ("claude-opus-5-5", 0.20),
        ("claude-fable-5-2", 0.20),
        ("claude-fable-5-1", 0.25),
        ("claude-sonnet-4-6", 0.30),
    ],
)
def test_cache_read_prices(model_id, per_m):
    # 10K tokens keeps every model in its base tier.
    cost = calculate_cost(model_id, 0, 0, cache_read_tokens=10_000)
    assert cost * 100 == pytest.approx(per_m)


def test_cache_write_is_five_minute_rate():
    assert calculate_cost(
        "claude-opus-5-5", 0, 0, cache_write_tokens=M
    ) == pytest.approx(5.0)


def test_haiku_5_5_long_prompt_tier():
    # Exactly 100,000 is "up to"; above it the whole request pays $0.50/$2.50.
    assert calculate_cost("claude-haiku-5-5", 100_000, 0) == pytest.approx(0.01)
    assert calculate_cost("claude-haiku-5-5", 100_001, 1000) == pytest.approx(
        (100_001 * 0.50 + 1000 * 2.50) / M
    )


def test_long_prompt_counts_cache_tokens():
    cost = calculate_cost("claude-haiku-5-5", 10_000, 0, cache_read_tokens=95_000)
    assert cost == pytest.approx((10_000 * 0.50 + 95_000 * 0.05) / M)


def test_unknown_model_is_none():
    assert calculate_cost("ollama/llama3", 10, 10) is None
    assert turn_cost("ollama/llama3", [_usage(10, 10)]) is None


def test_turn_cost_prices_each_call_on_its_own():
    # Two 60K calls: neither is over 100K, so both pay the low tier,
    # even though the turn total (120K) is over it.
    usages = [_usage(60_000, 100), _usage(60_000, 100)]
    assert turn_cost("claude-haiku-5-5", usages) == pytest.approx(
        (120_000 * 0.10 + 200 * 0.50) / M
    )


def test_turn_cost_empty_is_zero():
    assert turn_cost("claude-haiku-5-5", []) == 0.0


def test_pricing_date_bumped():
    assert PRICING_UPDATED >= "2026-11-28"


def _metrics_with_cycles(calls):
    metrics = EventLoopMetrics()
    metrics.reset_usage_metrics()
    for i, (inp, out) in enumerate(calls):
        metrics.start_cycle(attributes={"event_loop_cycle_id": f"c{i}"})
        metrics.update_usage(_usage(inp, out))
    return metrics


def test_call_usages_are_per_cycle():
    metrics = _metrics_with_cycles([(60_000, 100), (70_000, 50)])
    usages = invocation_call_usages(metrics)
    assert [u["inputTokens"] for u in usages] == [60_000, 70_000]


def test_call_usages_fall_back_to_invocation_total():
    metrics = EventLoopMetrics()
    metrics.reset_usage_metrics()
    metrics.update_usage(_usage(500, 50))
    assert invocation_call_usages(metrics) == [_usage(500, 50)]


def test_call_usages_handle_missing_metrics():
    assert invocation_call_usages(None) == []


def test_trace_cost_for_haiku_5_5_is_per_call():
    result = MagicMock()
    result.metrics = _metrics_with_cycles([(60_000, 100), (70_000, 50)])
    cfg = MagicMock()
    cfg.model_id = "claude-haiku-5-5"
    cfg.context_strategy = "mask"
    observer = ObserverHooks(console=Console(file=StringIO()), quiet=True)
    now = datetime.now(timezone.utc)
    trace, record = build_trace_and_record(
        result, "goal", observer, cfg, "run-1", now, now
    )
    expected = (130_000 * 0.10 + 150 * 0.50) / M
    assert trace.total_cost == pytest.approx(expected)
    assert record.cost == pytest.approx(expected)
    assert trace.total_tokens == 130_150
