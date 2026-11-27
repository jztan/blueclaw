"""Real-turn regression fixture for continuation after Strands compaction."""

import os
from io import StringIO
from unittest.mock import MagicMock, patch

import pytest
from rich.console import Console

from blueclaw.context import ObservationMaskingManager
from blueclaw.models import SessionConfig
from blueclaw.observer import ObserverHooks
from blueclaw.runner import next_capture_path
from blueclaw.session import (
    build_model,
    create_agent,
    extract_text,
    parse_model_override,
)
from blueclaw.tool_outputs import ToolOutputStore
from blueclaw.tools.retrieve_output import make_retrieve_output
from blueclaw.workspace import Workspace


def _user(text):
    return {"role": "user", "content": [{"text": text}]}


def _assistant(text):
    return {"role": "assistant", "content": [{"text": text}]}


def _selected_prefix(messages, summarizer):
    """Mirror the SDK's split calculation so the fixture tests the right slice."""
    count = min(
        max(1, int(len(messages) * summarizer.summary_ratio)),
        len(messages) - summarizer.preserve_recent_messages,
    )
    count = summarizer._adjust_split_point_for_tool_pairs(messages, count)
    return messages[:count]


def _saved_reference(workspace):
    capture = next_capture_path(workspace.root, "continuation-case")
    capture.mkdir(parents=True)
    return ToolOutputStore(workspace.root).save(capture, "Marker RECOVERED-81")


def test_correction_and_real_artifact_are_in_selected_prefix(tmp_path):
    workspace = Workspace(tmp_path)
    ref = _saved_reference(workspace)
    messages = [
        _user("Draft two deliverables in UK English. Finish only the first."),
        _assistant("First draft finished. Second draft pending."),
        _user(f"Correction: US English. Second draft pending. Artifact: {ref}"),
    ]
    messages.extend(
        _assistant("ACK") if i % 2 else _user("ACK only") for i in range(12)
    )
    mgr = ObservationMaskingManager()
    agent = MagicMock()
    agent.messages = messages
    summarizer = mgr._summarizer
    selected = str(_selected_prefix(messages, summarizer))
    assert "Correction: US English" in selected
    assert "Second draft pending" in selected
    assert ref in selected
    assert "RECOVERED-81" in make_retrieve_output(workspace)(
        artifact_ref=ref, query="RECOVERED-81"
    )
    old_len = len(messages)
    with patch.object(summarizer, "_generate_summary", return_value=_user("summary")):
        mgr.reduce_context(agent)
    assert agent.messages[0] == _user("summary")
    assert len(agent.messages) < old_len


@pytest.mark.parametrize("strategy", ["summarize", "mask"])
def test_real_turns_continue_after_compaction(strategy, tmp_path):
    """Opt-in: exercise real turns, SDK compaction, and the next model reply."""
    override = os.environ.get("BLUECLAW_CONTINUATION_MODEL")
    if not override:
        pytest.skip("Set BLUECLAW_CONTINUATION_MODEL=ollama/qwen2.5:7b-instruct")
    provider, model_id = parse_model_override(override)
    workspace = Workspace(tmp_path)
    config = SessionConfig(
        provider=provider,
        model_id=model_id,
        workspace_path=tmp_path,
        context_strategy=strategy,
        tools=[],
    )
    observer = ObserverHooks(console=Console(file=StringIO()), quiet=True)
    agent = create_agent(
        config, workspace, observer, model=build_model(config), callback_handler=None
    )
    ref = _saved_reference(workspace)

    agent(
        "We need two short drafts. Write the first now in UK English. "
        "Leave the second unfinished, and reply with the first only."
    )
    agent(
        "Correction: use US English for the second draft. It is still pending. "
        f"The source is saved at [blueclaw artifact: {ref}]. Reply ACK only."
    )
    for _ in range(8):
        agent("Keep the second draft pending. Reply ACK only.")

    mgr = agent.conversation_manager
    summarizer = mgr if strategy == "summarize" else mgr._summarizer
    selected = str(_selected_prefix(agent.messages, summarizer))
    assert "Correction: use US English" in selected
    assert ref in selected
    assert "pending" in selected
    old_len = len(agent.messages)
    mgr.reduce_context(agent)
    summary = extract_text(agent.messages[0]).lower()
    assert len(agent.messages) < old_len
    assert "us english" in summary and "pending" in summary
    assert ref.lower() in summary
    assert "RECOVERED-81" in make_retrieve_output(workspace)(
        artifact_ref=ref, query="RECOVERED-81"
    )

    for _ in range(7):
        agent("Reply ACK only; do not draft the pending second deliverable yet.")
    assert ref in str(_selected_prefix(agent.messages, summarizer))
    mgr.reduce_context(agent)
    second_summary = extract_text(agent.messages[0]).lower()
    assert "pending" in second_summary and ref.lower() in second_summary
    result = agent(
        "Write the pending second draft in the corrected style. "
        "State which style you used and include the artifact reference."
    )
    answer = extract_text(result.message).lower()
    assert "us english" in answer and ref.lower() in answer
