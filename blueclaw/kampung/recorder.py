"""TurnRecorder: what one agent turn did with the Kampung inbox and send tools."""

from __future__ import annotations

import json
from typing import Any, Callable

from blueclaw.lessons import build_lessons_block


def _result_payload(result: Any) -> dict:
    """The tool's JSON object from a Strands ToolResult, or {} if unparseable."""
    try:
        structured = result.get("structuredContent")
        if isinstance(structured, dict):
            return structured
        data = json.loads(result["content"][0]["text"])
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _is_tool(name: str, wanted: str) -> bool:
    return name == wanted or name.endswith("_" + wanted)


def _inbox_messages(data: dict) -> list[dict] | None:
    """The messages of a Kampung inbox reply, or None if it isn't one."""
    msgs = data.get("messages")
    if "error" in data or not isinstance(msgs, list):
        return None
    if not all(isinstance(m, dict) and "id" in m and "from" in m for m in msgs):
        return None
    return msgs


class TurnRecorder:
    """Watches Kampung inbox/send results during one agent turn."""

    def __init__(self) -> None:
        self.begin(wake=False, traces=[], on_lessons=lambda _d: None)

    def begin(
        self, *, wake: bool, traces: list, on_lessons: Callable[[dict], None]
    ) -> None:
        self.wake = wake
        self.traces = traces
        self.on_lessons = on_lessons
        self.inbox_ok = False
        self.messages: list[dict] = []
        self.held: list[tuple[str, str]] = []
        self._lessons_done = False

    def on_tool_result(
        self, tool_name: str, result: dict, tool_input: dict | None = None
    ) -> str | None:
        """Record a result; return extra text to append to it, if any."""
        if _is_tool(tool_name, "inbox"):
            msgs = _inbox_messages(_result_payload(result))
            if not msgs:  # an empty read (e.g. limit=0) leaves the mail unread
                return None
            self.inbox_ok = True
            for m in msgs:
                self.messages.append(
                    {k: m.get(k) for k in ("id", "from", "reply_to", "mode", "body")}
                )
            if self.wake and not self._lessons_done:
                self._lessons_done = True
                asks = [m["body"] for m in self.messages if m["mode"] == "ask"]
                text = (
                    asks[0]
                    if asks
                    else "\n".join(str(m["body"]) for m in self.messages)
                )
                return build_lessons_block(
                    text, self.traces, on_injected=self.on_lessons
                )
        elif _is_tool(tool_name, "send"):
            data = _result_payload(result)
            if data.get("wake") is False:
                to = str((tool_input or {}).get("to", ""))
                self.held.append((to, str(data.get("reason", ""))))
        return None

    def goal(self, default: str) -> str:
        if not self.wake:
            return default
        if not self.messages:
            return "kampung wake (no mail read)"
        m = self.messages[0]
        text = f"kampung {m['from']} {m['id']}: {str(m['body'])[:80]}"
        extra = len(self.messages) - 1
        return text + (f" (+{extra} more)" if extra else "")

    def kampung_messages(self) -> list[dict] | None:
        """What the run log keeps per message: {id, from, reply_to}."""
        if not self.messages:
            return None
        return [{k: m[k] for k in ("id", "from", "reply_to")} for m in self.messages]
