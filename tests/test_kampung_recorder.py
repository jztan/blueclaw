"""Tests for TurnRecorder (kampung inbox/send result observation)."""

import json
from unittest.mock import patch

from blueclaw.kampung import TurnRecorder


def _res(payload, *, structured=False):
    if structured:
        return {"status": "success", "content": [], "structuredContent": payload}
    return {"status": "success", "content": [{"text": json.dumps(payload)}]}


def _msg(i, body="fix the build", **kw):
    m = {
        "id": f"msg_{i}",
        "from": "laptop/api#3f",
        "reply_to": None,
        "mode": "tell",
        "body": body,
    }
    m.update(kw)
    return m


def _rec(wake=True, traces=None, on_lessons=None):
    r = TurnRecorder()
    r.begin(wake=wake, traces=traces or [], on_lessons=on_lessons or (lambda d: None))
    return r


def test_inbox_ok_sets_messages_and_goal():
    r = _rec()
    r.on_tool_result("inbox", _res({"messages": [_msg("a")]}))
    assert r.inbox_ok
    assert r.goal("x") == "kampung laptop/api#3f msg_a: fix the build"
    r = _rec()
    r.on_tool_result("inbox", _res({"messages": [_msg(i) for i in "abc"]}))
    assert r.goal("x").endswith("(+2 more)")
    assert len(r.kampung_messages()) == 3
    r = _rec()
    assert r.goal("x") == "kampung wake (no mail read)"


def test_goal_truncates_body_and_structured_content():
    r = _rec()
    r.on_tool_result(
        "inbox", _res({"messages": [_msg("a", body="y" * 200)]}, structured=True)
    )
    assert r.goal("x") == "kampung laptop/api#3f msg_a: " + "y" * 80


def test_inbox_error_is_not_ok():
    r = _rec()
    assert r.on_tool_result("inbox", _res({"error": "filter_unsupported"})) is None
    assert not r.inbox_ok
    assert r.messages == []
    assert r.kampung_messages() is None


def test_garbage_result_never_raises():
    r = _rec()
    for bad in ({}, {"content": [{"text": "not json"}]}, {"content": "x"}, None):
        assert r.on_tool_result("inbox", bad) is None
    assert not r.inbox_ok


def test_wake_lessons_from_ask_body_once():
    got = []
    r = _rec(on_lessons=got.append)
    msgs = [_msg("a", body="chat"), _msg("b", body="do ask", mode="ask")]
    with patch("blueclaw.kampung.recorder.build_lessons_block", return_value="L") as b:
        first = r.on_tool_result("inbox", _res({"messages": msgs}))
        second = r.on_tool_result("inbox", _res({"messages": msgs}))
    assert first == "L"
    assert second is None
    assert b.call_count == 1
    assert b.call_args.args[0] == "do ask"
    assert b.call_args.kwargs["on_injected"] is not None


def test_wake_lessons_join_bodies_without_ask():
    r = _rec()
    with patch("blueclaw.kampung.recorder.build_lessons_block", return_value=None) as b:
        r.on_tool_result(
            "inbox", _res({"messages": [_msg("a", body="p"), _msg("b", body="q")]})
        )
    assert b.call_args.args[0] == "p\nq"


def test_typed_turn_gets_no_inbox_lessons_but_records_messages():
    r = _rec(wake=False)
    with patch("blueclaw.kampung.recorder.build_lessons_block") as b:
        out = r.on_tool_result("inbox", _res({"messages": [_msg("a")]}))
    assert out is None
    b.assert_not_called()
    assert len(r.kampung_messages()) == 1
    assert r.goal("typed goal") == "typed goal"


def test_held_send_recorded():
    r = _rec()
    r.on_tool_result(
        "send",
        _res({"id": "m1", "wake": False, "reason": "loop_guard"}),
        {"to": "laptop/api"},
    )
    r.on_tool_result("send", _res({"id": "m2", "wake": True}), {"to": "x"})
    assert r.held == [("laptop/api", "loop_guard")]


def test_prefixed_tool_names_recognised():
    r = _rec()
    r.on_tool_result("kampung_inbox", _res({"messages": [_msg("a")]}))
    r.on_tool_result("kampung_send", _res({"wake": False, "reason": "r"}), {"to": "t"})
    r.on_tool_result("other_inbox_x", _res({"messages": [_msg("z")]}))
    assert r.inbox_ok and len(r.messages) == 1
    assert r.held == [("t", "r")]


def test_kampung_messages_are_id_from_reply_to_only():
    r = _rec()
    r.on_tool_result(
        "inbox", _res({"messages": [_msg("a", reply_to="msg_z", extra="x")]})
    )
    assert r.kampung_messages() == [
        {"id": "msg_a", "from": "laptop/api#3f", "reply_to": "msg_z"}
    ]
    # the body still feeds the goal
    assert r.goal("x") == "kampung laptop/api#3f msg_a: fix the build"


def test_empty_inbox_read_is_not_ok():
    r = _rec()
    out = r.on_tool_result("inbox", _res({"messages": [], "more": 1}))
    assert out is None
    assert not r.inbox_ok
    assert r.kampung_messages() is None
    r.on_tool_result("inbox", _res({"messages": [_msg("a")]}))
    assert r.inbox_ok


def test_inbox_with_malformed_entries_is_not_recognised():
    for msgs in (["not a dict"], [_msg("a"), 5], [{"id": "msg_a"}], [{"from": "x"}]):
        r = _rec()
        assert r.on_tool_result("inbox", _res({"messages": msgs})) is None
        assert not r.inbox_ok
        assert r.kampung_messages() is None
