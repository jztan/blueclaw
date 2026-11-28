"""Tests for blueclaw.observer — hooks, truncation, accumulator."""

import time
from io import StringIO
from unittest.mock import Mock

from rich.console import Console

from blueclaw.observer import (
    HEAD_SIZE,
    TAIL_SIZE,
    TRUNCATION_LIMIT,
    ObserverHooks,
    _summarize_input,
    _summarize_output,
    truncate_tool_result,
)
from blueclaw.tool_outputs import ToolOutputStore, extract_artifact_refs

# --- Construction ---


class TestObserverConstruction:
    def test_observer_hooks_registers_callbacks(self):
        console = Console(file=StringIO())
        obs = ObserverHooks(console=console)
        registry = Mock()
        obs.register_hooks(registry)
        # tool.before, tool.after, model.before, model.after, message.added
        assert registry.add_callback.call_count == 5

    def test_observer_initial_state(self):
        console = Console(file=StringIO())
        obs = ObserverHooks(console=console)
        assert obs.tools_called == []


# --- Before tool call ---


class TestBeforeTool:
    def test_before_tool_prints_tool_name(self, mock_before_event):
        output = StringIO()
        console = Console(file=output)
        obs = ObserverHooks(console=console)
        obs.before_tool(mock_before_event)
        assert "tool_name" in output.getvalue()

    def test_before_tool_truncates_long_input(self, mock_before_event):
        output = StringIO()
        console = Console(file=output)
        obs = ObserverHooks(console=console)
        mock_before_event.tool_use["input"] = {"query": "x" * 100}
        obs.before_tool(mock_before_event)
        text = output.getvalue()
        # Input display should be truncated
        assert "..." in text or len(text) < 200

    def test_before_tool_stores_start_time(self, mock_before_event):
        console = Console(file=StringIO())
        obs = ObserverHooks(console=console)
        obs.before_tool(mock_before_event)
        assert "id123" in obs._step_starts
        start_ts, step_index, input_summary = obs._step_starts["id123"]
        assert isinstance(start_ts, float)


# --- After tool call (success) ---


class TestAfterToolSuccess:
    def test_after_tool_prints_success(self, mock_before_event, mock_after_event):
        output = StringIO()
        console = Console(file=output)
        obs = ObserverHooks(console=console)
        # Simulate before to set start time
        obs.before_tool(mock_before_event)
        obs.after_tool(mock_after_event)
        text = output.getvalue()
        assert "\u2713" in text  # checkmark

    def test_after_tool_elapsed_time_format(self, mock_before_event, mock_after_event):
        output = StringIO()
        console = Console(file=output)
        obs = ObserverHooks(console=console)
        obs.before_tool(mock_before_event)
        obs.after_tool(mock_after_event)
        text = output.getvalue()
        # Should contain something like "0.0s"
        assert "s" in text

    def test_after_tool_accumulates_tool_name(
        self, mock_before_event, mock_after_event
    ):
        console = Console(file=StringIO())
        obs = ObserverHooks(console=console)
        obs.before_tool(mock_before_event)
        obs.after_tool(mock_after_event)
        assert "tool_name" in obs.tools_called


# --- After tool call (failure) ---


class TestAfterToolFailure:
    def test_after_tool_prints_failure(self, mock_before_event, mock_after_event):
        output = StringIO()
        console = Console(file=output)
        obs = ObserverHooks(console=console)
        obs.before_tool(mock_before_event)
        mock_after_event.exception = RuntimeError("something broke")
        obs.after_tool(mock_after_event)
        text = output.getvalue()
        assert "\u2717" in text  # X mark

    def test_after_tool_prints_error_truncated(
        self, mock_before_event, mock_after_event
    ):
        output = StringIO()
        console = Console(file=output)
        obs = ObserverHooks(console=console)
        obs.before_tool(mock_before_event)
        mock_after_event.exception = RuntimeError("E" * 200)
        obs.after_tool(mock_after_event)
        text = output.getvalue()
        # Error message should be truncated
        assert len(text) < 300


# --- Truncation ---


class TestTruncation:
    def test_truncate_short_output(self):
        result = {
            "toolUseId": "123",
            "status": "success",
            "content": [{"text": "short output"}],
        }
        truncated = truncate_tool_result(result)
        assert truncated["content"][0]["text"] == "short output"

    def test_truncate_long_output(self):
        long_text = "x" * 20000
        result = {
            "toolUseId": "123",
            "status": "success",
            "content": [{"text": long_text}],
        }
        truncated = truncate_tool_result(result)
        text = truncated["content"][0]["text"]
        assert len(text) < 20000
        assert text.startswith("x" * 100)
        assert text.endswith("x" * 100)

    def test_truncate_marker_includes_char_count(self):
        long_text = "x" * 20000
        result = {
            "toolUseId": "123",
            "status": "success",
            "content": [{"text": long_text}],
        }
        truncated = truncate_tool_result(result)
        text = truncated["content"][0]["text"]
        assert "truncated" in text
        # Should mention the number of chars removed
        removed = 20000 - HEAD_SIZE - TAIL_SIZE
        assert str(removed) in text

    def test_truncate_preserves_tool_use_id(self):
        result = {
            "toolUseId": "abc",
            "status": "success",
            "content": [{"text": "x" * 20000}],
        }
        truncated = truncate_tool_result(result)
        assert truncated["toolUseId"] == "abc"

    def test_truncate_targets_text_content(self):
        result = {
            "toolUseId": "123",
            "status": "success",
            "content": [{"text": "x" * 20000}],
        }
        truncated = truncate_tool_result(result)
        assert "text" in truncated["content"][0]

    def test_truncate_exactly_at_limit(self):
        text = "x" * TRUNCATION_LIMIT
        result = {
            "toolUseId": "123",
            "status": "success",
            "content": [{"text": text}],
        }
        truncated = truncate_tool_result(result)
        assert truncated["content"][0]["text"] == text

    def test_truncate_just_over_limit(self):
        text = "x" * (TRUNCATION_LIMIT + 1)
        result = {
            "toolUseId": "123",
            "status": "success",
            "content": [{"text": text}],
        }
        truncated = truncate_tool_result(result)
        assert "truncated" in truncated["content"][0]["text"]
        # Head + tail preserved, original content replaced
        assert truncated["content"][0]["text"] != text

    def test_truncate_multipart_content(self):
        result = {
            "toolUseId": "123",
            "status": "success",
            "content": [
                {"text": "x" * 20000},
                {"image": "base64data"},
                {"text": "short"},
            ],
        }
        truncated = truncate_tool_result(result)
        # Long text truncated
        assert "truncated" in truncated["content"][0]["text"]
        # Non-text entry preserved
        assert truncated["content"][1] == {"image": "base64data"}
        # Short text unchanged
        assert truncated["content"][2]["text"] == "short"


class TestRecoverableToolOutput:
    @staticmethod
    def _capture_path(tmp_path):
        capture = (
            tmp_path / ".blueclaw" / "conversations" / "case-a" / "turns" / "turn-001"
        )
        capture.mkdir(parents=True)
        return capture

    def test_after_tool_saves_full_text_and_adds_reference(
        self, tmp_path, mock_after_event
    ):
        capture = self._capture_path(tmp_path)
        store = ToolOutputStore(tmp_path)
        observer = ObserverHooks(console=Console(file=StringIO()), output_store=store)
        observer.capture_path = capture
        original = "x" * 8_000 + "MIDDLE-FACT" + "y" * 8_000
        mock_after_event.result = {"content": [{"text": original}]}

        observer.after_tool(mock_after_event)

        preview = mock_after_event.result["content"][0]["text"]
        references = extract_artifact_refs(preview)
        assert len(references) == 1
        reference = references[0]
        assert "MIDDLE-FACT" not in preview
        assert (tmp_path / reference).read_text(encoding="utf-8") == original
        assert reference in preview

    def test_after_tool_saves_each_oversized_text_entry(
        self, tmp_path, mock_after_event
    ):
        capture = self._capture_path(tmp_path)
        observer = ObserverHooks(
            console=Console(file=StringIO()),
            output_store=ToolOutputStore(tmp_path),
        )
        observer.capture_path = capture
        first = "a" * 13_000
        second = "b" * 14_000
        mock_after_event.result = {
            "content": [
                {"text": first},
                {"image": "base64"},
                {"text": "short"},
                {"text": second},
            ]
        }

        observer.after_tool(mock_after_event)

        content = mock_after_event.result["content"]
        refs = extract_artifact_refs(
            "\n".join(item.get("text", "") for item in content)
        )
        assert len(refs) == 2
        assert {(tmp_path / ref).read_text(encoding="utf-8") for ref in refs} == {
            first,
            second,
        }
        assert content[1] == {"image": "base64"}
        assert content[2]["text"] == "short"

    def test_after_tool_without_capture_truncates_without_reference(
        self, tmp_path, mock_after_event
    ):
        observer = ObserverHooks(
            console=Console(file=StringIO()),
            output_store=ToolOutputStore(tmp_path),
        )
        mock_after_event.result = {"content": [{"text": "z" * 20_000}]}

        observer.after_tool(mock_after_event)

        text = mock_after_event.result["content"][0]["text"]
        assert "truncated" in text
        assert extract_artifact_refs(text) == []

    def test_after_tool_persistence_failure_omits_reference(
        self, tmp_path, mock_after_event, monkeypatch
    ):
        capture = self._capture_path(tmp_path)
        store = ToolOutputStore(tmp_path)
        monkeypatch.setattr(store, "save", Mock(side_effect=OSError("disk full")))
        observer = ObserverHooks(console=Console(file=StringIO()), output_store=store)
        observer.capture_path = capture
        mock_after_event.result = {"content": [{"text": "z" * 20_000}]}

        observer.after_tool(mock_after_event)

        text = mock_after_event.result["content"][0]["text"]
        assert "truncated" in text
        assert extract_artifact_refs(text) == []

    def test_after_tool_exception_keeps_existing_result_behavior(
        self, tmp_path, mock_after_event
    ):
        capture = self._capture_path(tmp_path)
        store = ToolOutputStore(tmp_path)
        observer = ObserverHooks(console=Console(file=StringIO()), output_store=store)
        observer.capture_path = capture
        original = "z" * 20_000
        mock_after_event.result = {"content": [{"text": original}]}
        mock_after_event.exception = RuntimeError("tool failed")

        observer.after_tool(mock_after_event)

        assert mock_after_event.result["content"][0]["text"] == original
        assert list((capture / "tool-outputs").glob("*.txt")) == []


# --- Accumulator ---


class TestAccumulator:
    def test_tools_called_accumulates(self):
        console = Console(file=StringIO())
        obs = ObserverHooks(console=console)
        for i in range(3):
            before = Mock()
            before.tool_use = {
                "name": f"tool_{i}",
                "input": {},
                "toolUseId": f"id_{i}",
            }
            before.cancel_tool = False
            after = Mock()
            after.tool_use = before.tool_use
            after.result = {
                "toolUseId": f"id_{i}",
                "status": "success",
                "content": [{"text": "ok"}],
            }
            after.exception = None
            obs.before_tool(before)
            obs.after_tool(after)
        assert len(obs.tools_called) == 3

    def test_reset_clears_accumulator(self):
        console = Console(file=StringIO())
        obs = ObserverHooks(console=console)
        obs.tools_called.append("test")
        obs._step_starts["abc"] = (time.time(), 1, {})
        obs.trace_steps.append(None)
        obs.reset()
        assert obs.tools_called == []
        assert obs._step_starts == {}
        assert obs.trace_steps == []


# --- Quiet mode ---


class TestQuietMode:
    def test_quiet_mode_suppresses_console(self, mock_before_event, mock_after_event):
        output = StringIO()
        console = Console(file=output)
        obs = ObserverHooks(console=console, quiet=True)
        obs.before_tool(mock_before_event)
        obs.after_tool(mock_after_event)
        assert output.getvalue().strip() == ""

    def test_quiet_mode_still_accumulates(self, mock_before_event, mock_after_event):
        console = Console(file=StringIO())
        obs = ObserverHooks(console=console, quiet=True)
        obs.before_tool(mock_before_event)
        obs.after_tool(mock_after_event)
        assert "tool_name" in obs.tools_called


# --- Input/output summarization ---


class TestSummarizeInput:
    def test_summarize_short_input(self):
        result = _summarize_input({"query": "hello"})
        assert result == {"query": "hello"}

    def test_summarize_long_input_truncates(self):
        result = _summarize_input({"query": "x" * 500})
        assert result["query"].endswith("...")
        assert len(result["query"]) == 203  # 200 + "..."

    def test_summarize_empty_input(self):
        result = _summarize_input({})
        assert result == {}

    def test_summarize_multiple_keys(self):
        result = _summarize_input({"a": "short", "b": "y" * 500})
        assert result["a"] == "short"
        assert result["b"].endswith("...")


class TestSummarizeOutput:
    def test_summarize_dict_with_text(self):
        result = _summarize_output({"content": [{"text": "hello world"}]})
        assert result == "hello world"

    def test_summarize_long_text_truncates(self):
        result = _summarize_output({"content": [{"text": "x" * 500}]})
        assert result.endswith("...")
        assert len(result) == 203

    def test_summarize_none(self):
        assert _summarize_output(None) is None

    def test_summarize_empty_content(self):
        assert _summarize_output({"content": []}) is None

    def test_summarize_non_dict(self):
        assert _summarize_output("not a dict") is None

    def test_summarize_no_text_entries(self):
        assert _summarize_output({"content": [{"image": "data"}]}) is None

    def test_summarize_first_text_entry(self):
        result = _summarize_output({"content": [{"text": "first"}, {"text": "second"}]})
        assert result == "first"


# --- Trace step accumulation ---


class TestTraceStepAccumulation:
    def test_after_tool_creates_trace_step(self, mock_before_event, mock_after_event):
        console = Console(file=StringIO())
        obs = ObserverHooks(console=console)
        obs.before_tool(mock_before_event)
        obs.after_tool(mock_after_event)
        assert len(obs.trace_steps) == 1
        step = obs.trace_steps[0]
        assert step.tool_name == "tool_name"
        assert step.status == "success"
        assert step.index == 1
        assert step.duration_ms >= 0

    def test_trace_step_captures_input_summary(
        self, mock_before_event, mock_after_event
    ):
        console = Console(file=StringIO())
        obs = ObserverHooks(console=console)
        obs.before_tool(mock_before_event)
        obs.after_tool(mock_after_event)
        step = obs.trace_steps[0]
        assert step.input_summary == {"key": "value"}

    def test_trace_step_captures_output_summary(
        self, mock_before_event, mock_after_event
    ):
        console = Console(file=StringIO())
        obs = ObserverHooks(console=console)
        obs.before_tool(mock_before_event)
        obs.after_tool(mock_after_event)
        step = obs.trace_steps[0]
        assert step.output_summary == "output"

    def test_trace_step_error(self, mock_before_event, mock_after_event):
        console = Console(file=StringIO())
        obs = ObserverHooks(console=console)
        obs.before_tool(mock_before_event)
        mock_after_event.exception = RuntimeError("boom")
        obs.after_tool(mock_after_event)
        step = obs.trace_steps[0]
        assert step.status == "error"
        assert "boom" in step.error
        assert step.output_summary is None

    def test_multiple_steps_indexed(self):
        console = Console(file=StringIO())
        obs = ObserverHooks(console=console)
        for i in range(3):
            before = Mock()
            before.tool_use = {
                "name": f"tool_{i}",
                "input": {"i": i},
                "toolUseId": f"id_{i}",
            }
            after = Mock()
            after.tool_use = before.tool_use
            after.result = {"content": [{"text": f"result_{i}"}]}
            after.exception = None
            obs.before_tool(before)
            obs.after_tool(after)
        assert len(obs.trace_steps) == 3
        assert obs.trace_steps[0].index == 1
        assert obs.trace_steps[1].index == 2
        assert obs.trace_steps[2].index == 3
        assert obs.trace_steps[1].tool_name == "tool_1"

    def test_reset_clears_trace_steps(self, mock_before_event, mock_after_event):
        console = Console(file=StringIO())
        obs = ObserverHooks(console=console)
        obs.before_tool(mock_before_event)
        obs.after_tool(mock_after_event)
        assert len(obs.trace_steps) == 1
        obs.reset()
        assert obs.trace_steps == []


# --- User interrupt (Esc Esc) ---


class TestUserInterrupt:
    def test_cancelled_flag_stops_tool(self):
        """Setting _cancelled directly cancels the next tool call."""
        console = Console(file=StringIO())
        obs = ObserverHooks(console=console)
        obs._cancelled = True

        event = Mock()
        event.tool_use = {"name": "t", "input": {}, "toolUseId": "x"}
        event.invocation_state = {"request_state": {}}
        event.cancel_tool = False

        obs.before_tool(event)
        assert event.cancel_tool == "Cancelled by user."
        assert event.invocation_state["request_state"]["stop_event_loop"] is True

    def test_cancelled_prints_message(self):
        output = StringIO()
        console = Console(file=output)
        obs = ObserverHooks(console=console)
        obs._cancelled = True

        event = Mock()
        event.tool_use = {"name": "t", "input": {}, "toolUseId": "x"}
        event.invocation_state = {"request_state": {}}
        event.cancel_tool = False

        obs.before_tool(event)
        assert "Esc Esc" in output.getvalue()

    def test_cancelled_quiet_no_message(self):
        output = StringIO()
        console = Console(file=output)
        obs = ObserverHooks(console=console, quiet=True)
        obs._cancelled = True

        event = Mock()
        event.tool_use = {"name": "t", "input": {}, "toolUseId": "x"}
        event.invocation_state = {"request_state": {}}
        event.cancel_tool = False

        obs.before_tool(event)
        assert event.cancel_tool == "Cancelled by user."
        assert output.getvalue() == ""

    def test_reset_clears_cancelled(self):
        console = Console(file=StringIO())
        obs = ObserverHooks(console=console)
        obs._cancelled = True
        obs._last_esc = 999.0
        obs.reset()
        assert obs._cancelled is False
        assert obs._last_esc == 0.0

    def test_check_escape_skips_non_tty(self):
        """_check_escape is a no-op when stdin is not a tty."""
        console = Console(file=StringIO())
        obs = ObserverHooks(console=console)
        # In test env stdin is not a tty, so this should do nothing
        obs._check_escape()
        assert obs._cancelled is False


class TestObserverSandboxMetadata:
    def test_sandbox_dict_populated_from_env(self, monkeypatch, tmp_path):
        monkeypatch.setenv("BLUECLAW_SANDBOX_MODE", "docker")
        monkeypatch.setenv("BLUECLAW_SANDBOX_IMAGE", "blueclaw/runtime:test")
        monkeypatch.setenv("BLUECLAW_SANDBOX_DIGEST", "sha256:abc")
        from blueclaw.observer import build_sandbox_metadata

        meta = build_sandbox_metadata()
        assert meta == {
            "mode": "docker",
            "image": "blueclaw/runtime:test",
            "image_digest": "sha256:abc",
            "fallback_reason": None,
        }

    def test_sandbox_inprocess_default(self, monkeypatch):
        for v in (
            "BLUECLAW_SANDBOX_MODE",
            "BLUECLAW_SANDBOX_IMAGE",
            "BLUECLAW_SANDBOX_DIGEST",
            "BLUECLAW_SANDBOX_FALLBACK_REASON",
        ):
            monkeypatch.delenv(v, raising=False)
        from blueclaw.observer import build_sandbox_metadata

        meta = build_sandbox_metadata()
        assert meta == {
            "mode": "inprocess",
            "image": None,
            "image_digest": None,
            "fallback_reason": None,
        }

    def test_sandbox_fallback_reason(self, monkeypatch):
        monkeypatch.delenv("BLUECLAW_SANDBOX_MODE", raising=False)
        monkeypatch.setenv("BLUECLAW_SANDBOX_FALLBACK_REASON", "docker unavailable")
        from blueclaw.observer import build_sandbox_metadata

        meta = build_sandbox_metadata()
        assert meta["fallback_reason"] == "docker unavailable"
        assert meta["mode"] == "inprocess"


class TestKampungRecorderHook:
    def test_after_tool_appends_recorder_text_after_truncation(
        self, mock_before_event, mock_after_event
    ):
        class FakeRecorder:
            seen = None

            def on_tool_result(self, name, result, tool_input=None):
                FakeRecorder.seen = (name, len(result["content"][0]["text"]))
                return "LESSONS"

        obs = ObserverHooks(console=Console(file=StringIO()))
        obs.kampung = FakeRecorder()
        obs.before_tool(mock_before_event)
        mock_after_event.result["content"] = [{"text": "x" * 20000}]
        obs.after_tool(mock_after_event)
        content = mock_after_event.result["content"]
        assert content[-1] == {"text": "LESSONS"}
        assert len(content[0]["text"]) < 20000
        assert FakeRecorder.seen == ("tool_name", 20000)

    def test_recorder_exception_is_swallowed(self, mock_before_event, mock_after_event):
        class Boom:
            def on_tool_result(self, *a, **k):
                raise RuntimeError("x")

        obs = ObserverHooks(console=Console(file=StringIO()))
        obs.kampung = Boom()
        obs.before_tool(mock_before_event)
        obs.after_tool(mock_after_event)
        assert mock_after_event.result["content"] == [{"text": "output"}]


def _tool_events(tool_id, name="shell"):
    use = {"name": name, "input": {}, "toolUseId": tool_id}
    before = Mock(tool_use=use, selected_tool=None, cancel_tool=False)
    before.invocation_state = {"request_state": {}}
    after = Mock(tool_use=use, selected_tool=None, exception=None)
    after.result = {
        "toolUseId": tool_id,
        "status": "success",
        "content": [{"text": "ok"}],
    }
    return before, after


def test_parallel_tools_get_distinct_step_indexes():
    # Two tools from one model response both start before either finishes
    # (Strands' concurrent executor); they used to share index 1.
    obs = ObserverHooks(console=Console(file=StringIO()), quiet=True)
    b1, a1 = _tool_events("t1")
    b2, a2 = _tool_events("t2")
    b3, a3 = _tool_events("t3")
    obs.before_tool(b1)
    obs.before_tool(b2)
    obs.after_tool(a2)
    obs.after_tool(a1)
    obs.before_tool(b3)
    obs.after_tool(a3)
    assert sorted(s.index for s in obs.trace_steps) == [1, 2, 3]
    by_id = {s.index for s in obs.trace_steps}
    assert len(by_id) == 3


def test_step_index_restarts_after_reset():
    obs = ObserverHooks(console=Console(file=StringIO()), quiet=True)
    b1, a1 = _tool_events("t1")
    obs.before_tool(b1)
    obs.after_tool(a1)
    obs.reset()
    b2, a2 = _tool_events("t2")
    obs.before_tool(b2)
    obs.after_tool(a2)
    assert [s.index for s in obs.trace_steps] == [1]


def test_tool_budget_stops_the_turn():
    # Strands' event loop recurses per model call; a looping agent (318 model
    # calls in one job-benchmark run) crashed with RecursionError after
    # burning ~1M tokens. The budget stops the turn cleanly instead.
    obs = ObserverHooks(console=Console(file=StringIO()), quiet=True, max_tool_calls=3)
    events = []
    for i in range(4):
        b, a = _tool_events(f"t{i}")
        obs.before_tool(b)
        events.append(b)
        if not b.cancel_tool:
            obs.after_tool(a)
    assert [bool(e.cancel_tool) for e in events] == [False, False, False, True]
    assert "Tool call limit reached (3)" in events[3].cancel_tool
    assert events[3].invocation_state["request_state"]["stop_event_loop"] is True


def test_tool_budget_resets_per_turn_and_none_means_unlimited():
    obs = ObserverHooks(console=Console(file=StringIO()), quiet=True, max_tool_calls=1)
    b, a = _tool_events("t0")
    obs.before_tool(b)
    obs.after_tool(a)
    obs.reset()
    b, _ = _tool_events("t1")
    obs.before_tool(b)
    assert not b.cancel_tool
    unlimited = ObserverHooks(console=Console(file=StringIO()), quiet=True)
    for i in range(300):
        b, a = _tool_events(f"u{i}")
        unlimited.before_tool(b)
        assert not b.cancel_tool
        unlimited.after_tool(a)
