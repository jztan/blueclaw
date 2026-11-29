"""Tests for blueclaw.context — observation masking conversation manager."""

from unittest.mock import MagicMock, Mock, patch

import pytest
from strands.types.exceptions import ContextWindowOverflowException

import blueclaw.context as context
from blueclaw.context import ObservationMaskingManager
from blueclaw.tool_outputs import extract_artifact_refs

# --- Helpers ---


def _make_tool_use(tool_id="t1", name="shell_command", input_data=None):
    return {
        "role": "assistant",
        "content": [
            {
                "toolUse": {
                    "toolUseId": tool_id,
                    "name": name,
                    "input": input_data or {},
                }
            }
        ],
    }


def _make_tool_result(tool_id="t1", text="output text", status="success"):
    return {
        "role": "user",
        "content": [
            {
                "toolResult": {
                    "toolUseId": tool_id,
                    "content": [{"text": text}],
                    "status": status,
                }
            }
        ],
    }


def _make_user_text(text="hello"):
    return {"role": "user", "content": [{"text": text}]}


def _make_assistant_text(text="response"):
    return {"role": "assistant", "content": [{"text": text}]}


def _build_conversation(n):
    """Build a finished turn of n tool calls, followed by the next user turn.

    The trailing user text makes the n calls a completed earlier turn, so
    normal mask_after rules apply to them (the running turn is clamped).
    """
    msgs = [_make_user_text("start")]
    for i in range(n):
        tid = f"t{i}"
        msgs.append(_make_tool_use(tool_id=tid, name=f"tool_{i}"))
        msgs.append(_make_tool_result(tool_id=tid, text=f"result_{i} " * 50))
    msgs.append(_make_assistant_text("done"))
    msgs.append(_make_user_text("next"))
    return msgs


def _count_masked(messages):
    count = 0
    for msg in messages:
        for c in msg.get("content", []):
            if "toolResult" in c:
                text = c["toolResult"]["content"][0]["text"]
                if text.startswith("[output omitted"):
                    count += 1
    return count


# --- Core masking ---


class TestObservationMasking:
    def test_no_masking_under_threshold(self):
        mgr = ObservationMaskingManager(mask_after=10)
        agent = MagicMock()
        agent.messages = _build_conversation(5)
        mgr.apply_management(agent)
        assert _count_masked(agent.messages) == 0

    def test_masks_old_turns(self):
        mgr = ObservationMaskingManager(mask_after=10)
        agent = MagicMock()
        agent.messages = _build_conversation(15)
        mgr.apply_management(agent)
        assert _count_masked(agent.messages) == 5

    def test_preserves_tool_use_blocks(self):
        mgr = ObservationMaskingManager(mask_after=5)
        agent = MagicMock()
        agent.messages = _build_conversation(10)
        original = sum(
            1
            for m in agent.messages
            if m.get("role") == "assistant"
            and any("toolUse" in c for c in m.get("content", []))
        )
        mgr.apply_management(agent)
        after = sum(
            1
            for m in agent.messages
            if m.get("role") == "assistant"
            and any("toolUse" in c for c in m.get("content", []))
        )
        assert original == after

    def test_preserves_message_count(self):
        mgr = ObservationMaskingManager(mask_after=5)
        agent = MagicMock()
        agent.messages = _build_conversation(10)
        original_count = len(agent.messages)
        mgr.apply_management(agent)
        assert len(agent.messages) == original_count

    def test_idempotent(self):
        mgr = ObservationMaskingManager(mask_after=5)
        agent = MagicMock()
        agent.messages = _build_conversation(10)
        mgr.apply_management(agent)
        snapshot = [str(m) for m in agent.messages]
        mgr.apply_management(agent)
        assert [str(m) for m in agent.messages] == snapshot

    def test_masked_chars_accumulated(self):
        mgr = ObservationMaskingManager(mask_after=5)
        agent = MagicMock()
        agent.messages = _build_conversation(10)
        mgr.apply_management(agent)
        assert mgr.masked_chars > 0

    def test_reset_metrics(self):
        mgr = ObservationMaskingManager(mask_after=5)
        agent = MagicMock()
        agent.messages = _build_conversation(10)
        mgr.apply_management(agent)
        mgr.reset_metrics()
        assert mgr.masked_chars == 0

    def test_skips_empty_tool_results(self):
        mgr = ObservationMaskingManager(mask_after=1)
        agent = MagicMock()
        agent.messages = [
            _make_user_text("start"),
            _make_tool_use(tool_id="t0"),
            _make_tool_result(tool_id="t0", text=""),
            _make_tool_use(tool_id="t1"),
            _make_tool_result(tool_id="t1", text="recent"),
        ]
        mgr.apply_management(agent)
        # Empty result should not be masked
        tr = agent.messages[2]["content"][0]["toolResult"]
        assert tr["content"][0]["text"] == ""

    def test_multi_tool_assistant_counts_as_one_turn(self):
        mgr = ObservationMaskingManager(mask_after=2)
        agent = MagicMock()
        # One assistant msg with 2 toolUse blocks = 1 turn
        multi_tool_msg = {
            "role": "assistant",
            "content": [
                {"toolUse": {"toolUseId": "a", "name": "t1", "input": {}}},
                {"toolUse": {"toolUseId": "b", "name": "t2", "input": {}}},
            ],
        }
        agent.messages = [
            _make_user_text("start"),
            multi_tool_msg,
            _make_tool_result(tool_id="a", text="out1"),
            _make_tool_result(tool_id="b", text="out2"),
            _make_tool_use(tool_id="c"),
            _make_tool_result(tool_id="c", text="out3"),
        ]
        mgr.apply_management(agent)
        # 2 tool turns, keep 2 → nothing masked
        assert _count_masked(agent.messages) == 0

    def test_cutoff_boundary_preserves_recent_tool_result(self):
        """The toolResult for the Mth-from-last turn must not be masked."""
        mgr = ObservationMaskingManager(mask_after=2)
        agent = MagicMock()
        # _build_conversation(4) produces:
        #   0: user_text, 1: toolUse0, 2: toolResult0,
        #   3: toolUse1, 4: toolResult1,
        #   5: toolUse2, 6: toolResult2,  ← cutoff is at index 5 (2nd from end)
        #   7: toolUse3, 8: toolResult3,
        #   9: assistant_text
        agent.messages = _build_conversation(4)
        mgr.apply_management(agent)
        assert _count_masked(agent.messages) == 2
        # toolResult2 (index 6) is for the cutoff turn — must NOT be masked
        tr = agent.messages[6]["content"][0]["toolResult"]
        assert not tr["content"][0]["text"].startswith("[output omitted")

    def test_mask_retains_every_artifact_reference(self):
        mgr = ObservationMaskingManager(mask_after=1)
        agent = MagicMock()
        base = ".blueclaw/conversations/c1/turns/turn-001/tool-outputs/"
        first = base + "a" * 32 + ".txt"
        second = base + "b" * 32 + ".txt"
        malformed = base + "not-hex.txt"
        agent.messages = [
            _make_user_text("start"),
            _make_tool_use("old"),
            _make_tool_result(
                "old",
                f"output [blueclaw artifact: {first}] "
                f"[blueclaw artifact: {second}] "
                f"[blueclaw artifact: {malformed}]",
            ),
            _make_tool_use("recent"),
            _make_tool_result("recent", "recent output"),
            _make_user_text("next turn"),
        ]

        mgr.apply_management(agent)
        masked = agent.messages[2]["content"][0]["toolResult"]["content"][0]["text"]
        snapshot = masked
        mgr.apply_management(agent)

        assert first in masked
        assert second in masked
        assert malformed not in masked
        assert extract_artifact_refs(masked) == [first, second]
        assert (
            agent.messages[2]["content"][0]["toolResult"]["content"][0]["text"]
            == snapshot
        )

    def test_mask_without_artifact_keeps_existing_placeholder(self):
        mgr = ObservationMaskingManager(mask_after=1)
        agent = MagicMock()
        agent.messages = [
            _make_user_text("start"),
            _make_tool_use("old"),
            _make_tool_result("old", "plain result"),
            _make_tool_use("recent"),
            _make_tool_result("recent", "recent output"),
            _make_user_text("next turn"),
        ]

        mgr.apply_management(agent)

        masked = agent.messages[2]["content"][0]["toolResult"]["content"][0]["text"]
        assert masked == (
            "[output omitted -- 12 chars; you already saw this output and used it]"
        )


# --- reduce_context ---


class TestReduceContext:
    def test_aggressive_mask_all(self):
        mgr = ObservationMaskingManager(mask_after=10)
        agent = MagicMock()
        agent.messages = _build_conversation(5)
        with patch.object(mgr._summarizer, "reduce_context"):
            mgr.reduce_context(agent)
        # mask_after=0 masks before the last toolUse, so last result stays
        # With 5 turns, cutoff at last toolUse → 4 masked
        assert _count_masked(agent.messages) == 4

    def test_delegates_to_summarizer(self):
        mgr = ObservationMaskingManager(mask_after=10)
        agent = MagicMock()
        agent.messages = _build_conversation(3)
        with patch.object(mgr._summarizer, "reduce_context") as mock_reduce:
            mgr.reduce_context(agent)
        mock_reduce.assert_called_once()


# --- Hybrid mode ---


class TestHybridMode:
    def test_summarize_triggered_above_threshold(self):
        mgr = ObservationMaskingManager(mask_after=5, summarize_after=10)
        agent = MagicMock()
        agent.messages = _build_conversation(15)
        with patch.object(mgr._summarizer, "reduce_context") as mock_reduce:
            mgr.apply_management(agent)
        mock_reduce.assert_called_once()

    def test_no_summarize_below_threshold(self):
        mgr = ObservationMaskingManager(mask_after=5, summarize_after=43)
        agent = MagicMock()
        agent.messages = _build_conversation(10)
        with patch.object(mgr._summarizer, "reduce_context") as mock_reduce:
            mgr.apply_management(agent)
        mock_reduce.assert_not_called()


@pytest.mark.parametrize("threshold", [None, 2])
def test_internal_summarizer_uses_continuation_prompt(threshold):
    mgr = ObservationMaskingManager(summarize_after=threshold)
    prompt = getattr(context, "CONTINUATION_SUMMARY_PROMPT", None)
    assert prompt is not None
    assert mgr._summarizer.summarization_system_prompt == prompt
    for phrase in ("correction", "pending", "next action", "artifact"):
        assert phrase in prompt.lower()


def test_short_conversation_keeps_sdk_overflow_error():
    mgr = ObservationMaskingManager()
    agent = MagicMock()
    agent.messages = [_make_user_text("start")]
    with pytest.raises(ContextWindowOverflowException):
        mgr.reduce_context(agent, e=ContextWindowOverflowException("overflow"))


# --- BeforeModelCallEvent hook ---


class TestBeforeModelCallHook:
    def test_masking_runs_on_before_model_call(self):
        mgr = ObservationMaskingManager(mask_after=2)
        event = Mock()
        event.agent = MagicMock()
        event.agent.messages = _build_conversation(5)
        mgr._on_before_model_call(event)
        assert _count_masked(event.agent.messages) == 3

    def test_register_hooks_adds_callback(self):
        from strands.hooks import BeforeModelCallEvent

        mgr = ObservationMaskingManager()
        registry = Mock()
        mgr.register_hooks(registry)
        registry.add_callback.assert_any_call(
            BeforeModelCallEvent, mgr._on_before_model_call
        )


# --- Kampung wake turns: the inbox result is the turn's task ---


class TestInboxResultsStayVisible:
    def test_inbox_result_is_never_masked(self):
        """A 3-step wake turn (inbox, tool, send) must keep the message text.

        Masking it made the model decide it never read the message and
        disown its own correct reply (experiment trace 20261128-103229-22bc).
        """
        mgr = ObservationMaskingManager(mask_after=2)
        agent = MagicMock()
        agent.messages = [
            _make_user_text("1 Kampung message(s) waiting."),
            _make_tool_use("i", name="inbox"),
            _make_tool_result("i", text='{"messages":[{"body":"run pwd"}]}'),
            _make_tool_use("s", name="shell_command"),
            _make_tool_result("s", text="/workspace\n"),
            _make_tool_use("r", name="send"),
            _make_tool_result("r", text='{"id":"msg_1"}'),
        ]
        mgr.apply_management(agent)
        inbox = agent.messages[2]["content"][0]["toolResult"]["content"][0]["text"]
        assert inbox == '{"messages":[{"body":"run pwd"}]}'

    def test_inbox_result_survives_aggressive_reduce(self):
        mgr = ObservationMaskingManager(mask_after=2)
        mgr._summarizer = MagicMock()
        agent = MagicMock()
        agent.messages = [
            _make_user_text("wake"),
            _make_tool_use("i", name="inbox"),
            _make_tool_result("i", text="message body"),
            _make_tool_use("s", name="shell_command"),
            _make_tool_result("s", text="big output " * 100),
            _make_tool_use("r", name="send"),
            _make_tool_result("r", text="sent"),
        ]
        mgr.reduce_context(agent)
        inbox = agent.messages[2]["content"][0]["toolResult"]["content"][0]["text"]
        assert inbox == "message body"
        shell = agent.messages[4]["content"][0]["toolResult"]["content"][0]["text"]
        assert shell.startswith("[output omitted")

    def test_placeholder_says_output_was_already_seen(self):
        mgr = ObservationMaskingManager(mask_after=1)
        agent = MagicMock()
        agent.messages = _build_conversation(2)
        mgr.apply_management(agent)
        masked = agent.messages[2]["content"][0]["toolResult"]["content"][0]["text"]
        assert masked.startswith("[output omitted -- ")
        assert "already saw" in masked


# --- Running-turn clamp ---


def _pairs(prefix, n, name="shell_command"):
    out = []
    for i in range(n):
        tid = f"{prefix}{i}"
        out.append(_make_tool_use(tool_id=tid, name=name))
        out.append(_make_tool_result(tool_id=tid, text=f"{tid} output " * 10))
    return out


class TestRunningTurnClamp:
    def test_three_step_turn_keeps_all_results(self):
        mgr = ObservationMaskingManager(mask_after=2)
        agent = MagicMock()
        agent.messages = [_make_user_text("wake")] + _pairs("a", 3)
        mgr.apply_management(agent)
        assert _count_masked(agent.messages) == 0

    def test_previous_turn_masked_at_next_turn(self):
        mgr = ObservationMaskingManager(mask_after=2)
        agent = MagicMock()
        agent.messages = (
            [_make_user_text("turn 1")]
            + _pairs("a", 3)
            + [_make_assistant_text("done"), _make_user_text("turn 2")]
            + _pairs("b", 1)
        )
        mgr.apply_management(agent)
        # earlier turns keep their last mask_after (2) calls, counted as of the
        # turn's start (a1, a2), so only a0 is masked; the cut does not move
        # while turn 2 runs
        assert _count_masked(agent.messages) == 1
        last = agent.messages[-1]["content"][0]["toolResult"]["content"][0]["text"]
        assert not last.startswith("[output omitted")

    def test_long_turn_still_masked_past_floor(self):
        mgr = ObservationMaskingManager(mask_after=2)
        agent = MagicMock()
        agent.messages = [_make_user_text("long task")] + _pairs("a", 15)
        mgr.apply_management(agent)
        assert _count_masked(agent.messages) == 5

    def test_default_window_unchanged_for_long_turn(self):
        mgr = ObservationMaskingManager(mask_after=10)
        agent = MagicMock()
        agent.messages = [_make_user_text("long task")] + _pairs("a", 15)
        mgr.apply_management(agent)
        assert _count_masked(agent.messages) == 5

    def test_no_user_text_falls_back(self):
        mgr = ObservationMaskingManager(mask_after=2)
        agent = MagicMock()
        agent.messages = _pairs("a", 5)
        mgr.apply_management(agent)
        assert _count_masked(agent.messages) == 3

    def test_mixed_user_message_counts_as_turn_start(self):
        mgr = ObservationMaskingManager(mask_after=2)
        agent = MagicMock()
        first = _pairs("a", 3)
        mixed = first[-1]
        mixed["content"].append({"text": "next question"})
        agent.messages = [_make_user_text("turn 1")] + first + _pairs("b", 3)
        mgr.apply_management(agent)
        # the mixed message starts turn 2; turn 1 keeps its last 2 calls
        # (a1, a2) as of that start, so only a0 is masked
        assert _count_masked(agent.messages) == 1

    def test_orphan_tool_result_is_maskable(self):
        """A result whose toolUse was summarized away is masked normally."""
        mgr = ObservationMaskingManager(mask_after=1)
        agent = MagicMock()
        agent.messages = [
            _make_user_text("note"),
            _make_tool_result("gone", text="orphan output"),
            _make_tool_use("t1"),
            _make_tool_result("t1", text="recent"),
            _make_user_text("next turn"),
        ]
        mgr.apply_management(agent)
        orphan = agent.messages[1]["content"][0]["toolResult"]["content"][0]["text"]
        assert orphan.startswith("[output omitted")

    def test_prefixed_inbox_tool_is_never_masked(self):
        """Matches the Kampung recorder's name rule (e.g. kampung_inbox)."""
        mgr = ObservationMaskingManager(mask_after=1)
        agent = MagicMock()
        agent.messages = [
            _make_user_text("wake"),
            _make_tool_use("i", name="kampung_inbox"),
            _make_tool_result("i", text="the task"),
            _make_tool_use("t", name="shell_command"),
            _make_tool_result("t", text="recent"),
            _make_user_text("next turn"),
        ]
        mgr.apply_management(agent)
        inbox = agent.messages[2]["content"][0]["toolResult"]["content"][0]["text"]
        assert inbox == "the task"


class TestMaskMinChars:
    """Masking a result shorter than its placeholder saves nothing and loses
    the fact (job benchmark: the 31-char chain files masked into ~75-char
    placeholders, the agent looped re-reading them and failed 3/4)."""

    def _conv(self, texts):
        msgs = [_make_user_text("start")]
        for i, text in enumerate(texts):
            msgs.append(_make_tool_use(tool_id=f"t{i}"))
            msgs.append(_make_tool_result(tool_id=f"t{i}", text=text))
        msgs.append(_make_assistant_text("done"))
        msgs.append(_make_user_text("next"))
        return msgs

    def _agent(self, msgs):
        agent = MagicMock()
        agent.messages = msgs
        return agent

    def test_small_results_stay_visible(self):
        # (the newest result is always kept; put the big one first)
        msgs = self._conv(["big " * 500] + ["fragment: amber\nnext: x.txt"] * 3)
        mgr = ObservationMaskingManager(mask_after=0, mask_min_chars=500)
        mgr.apply_management(self._agent(msgs))
        assert _count_masked(msgs) == 1  # only the 2,000-char result
        texts = [
            c["toolResult"]["content"][0]["text"]
            for m in msgs
            for c in m["content"]
            if "toolResult" in c
        ]
        assert texts.count("fragment: amber\nnext: x.txt") == 3

    def test_overflow_path_also_keeps_small_results(self):
        msgs = self._conv(["big " * 500] + ["tiny"] * 2 + ["newest"])
        mgr = ObservationMaskingManager(mask_after=10, mask_min_chars=500)
        mgr._apply_masking(self._agent(msgs), override_mask_after=0)
        assert _count_masked(msgs) == 1

    def test_default_masks_regardless_of_size(self):
        msgs = self._conv(["tiny"] * 3 + ["newest"])
        mgr = ObservationMaskingManager(mask_after=0)
        mgr.apply_management(self._agent(msgs))
        assert _count_masked(msgs) == 3


class TestStableCrossTurnMask:
    """Earlier turns are masked once, when a turn starts, not a little more on
    every call: each shift rewrites history and invalidates the prompt cache
    (Kampung run on the new defaults: 76% cache share and 3x the cost on a
    15-call turn, from mask_after 10 moving the cut forward each call)."""

    def _masked_ids(self, msgs):
        out = []
        for m in msgs:
            for c in m["content"]:
                if "toolResult" in c:
                    t = c["toolResult"]["content"][0]["text"]
                    if t.startswith("[output omitted"):
                        out.append(c["toolResult"]["toolUseId"])
        return out

    def test_earlier_turn_cut_is_fixed_during_the_turn(self):
        mgr = ObservationMaskingManager(mask_after=10, current_turn_min_keep=1000)
        agent = MagicMock()
        agent.messages = [_make_user_text("turn 1")] + _pairs("a", 12)
        agent.messages += [_make_assistant_text("done"), _make_user_text("turn 2")]
        seen = []
        for i in range(8):
            agent.messages += _pairs(f"b{i}-", 1)
            mgr._apply_masking(agent)
            seen.append(self._masked_ids(agent.messages))
        assert all(s == ["a0", "a1"] for s in seen), seen

    def test_running_turn_still_masked_past_its_floor(self):
        mgr = ObservationMaskingManager(mask_after=2, current_turn_min_keep=3)
        agent = MagicMock()
        agent.messages = [_make_user_text("go")] + _pairs("a", 6)
        mgr._apply_masking(agent)
        assert self._masked_ids(agent.messages) == ["a0", "a1", "a2"]
