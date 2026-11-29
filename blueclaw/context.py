"""Smart context management — observation masking with optional hybrid summarization."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

from strands.agent.conversation_manager import (
    ConversationManager,
    SummarizingConversationManager,
)
from strands.hooks import BeforeModelCallEvent, HookRegistry

from blueclaw.tool_outputs import extract_artifact_refs

if TYPE_CHECKING:
    from strands.agent.agent import Agent

logger = logging.getLogger(__name__)

MASK_PLACEHOLDER = (
    "[output omitted -- {n} chars; you already saw this output and used it]"
)
# Results of these tools carry the turn's task (a Kampung inbox read plays
# the role of the user prompt), so they are never masked.
UNMASKED_TOOLS = frozenset({"inbox"})
# The running turn keeps at least this many recent tool calls unmasked, so
# a short turn never loses its own results before its last model call.
CURRENT_TURN_MIN_KEEP = 10
CONTINUATION_SUMMARY_PROMPT = (
    "Summarize the selected conversation history as a concise, "
    "non-conversational working-state note. Do not address the user.\n"
    "Use bullet points for the current objective and deliverables; the latest "
    "applicable user constraints, decisions, and corrections (state which "
    "earlier instruction was superseded); verified completed work; pending "
    "deliverables or blockers; and the specific next action.\n"
    "Preserve exact file paths and artifact references needed for pending "
    "work, with retrieval hints. If an earlier summary is present, carry "
    "forward its pending work, constraints, and associated artifact "
    "references verbatim, even if they were not used in recent turns. "
    "Prefer the latest applicable correction "
    "over conflicting older instructions.\n"
    "Omit routine chronology and low-value tool narration. Do not invent "
    "outcomes, tool success or failure, completed work, references, or next "
    "actions. Distinguish verified results from proposals. Include only "
    "information supported by the selected messages."
)


class ObservationMaskingManager(ConversationManager):
    """Replace old tool results with placeholders instead of summarizing.

    Based on Lindenbauer et al. 2025 "The Complexity Trap" — observation
    masking preserves all reasoning while replacing distant environment
    observations with a size placeholder.  Halves cost with no quality loss.
    """

    def __init__(
        self,
        mask_after: int = 10,
        summarize_after: int | None = None,
        summary_ratio: float = 0.3,
        current_turn_min_keep: int = CURRENT_TURN_MIN_KEEP,
        mask_min_chars: int = 0,
    ) -> None:
        super().__init__()
        self.mask_after = mask_after
        self.current_turn_min_keep = current_turn_min_keep
        self.summarize_after = summarize_after
        # Results shorter than this stay visible: masking them saves little or
        # nothing (the placeholder is ~75 chars) and loses the fact they hold.
        self.mask_min_chars = mask_min_chars
        self._summarizer = SummarizingConversationManager(
            summary_ratio=summary_ratio,
            summarization_system_prompt=CONTINUATION_SUMMARY_PROMPT,
        )
        self._masked_chars = 0
        self.bus = None  # set by adapters per turn via runner.bus_for_turn
        self._strategy_label = (
            "mask"  # exposed in events; "summarize" when summarize_after triggers
        )

    @property
    def masked_chars(self) -> int:
        return self._masked_chars

    def register_hooks(self, registry: HookRegistry, **kwargs: Any) -> None:
        super().register_hooks(registry, **kwargs)
        registry.add_callback(BeforeModelCallEvent, self._on_before_model_call)

    def _on_before_model_call(self, event: BeforeModelCallEvent) -> None:
        self._apply_masking(event.agent)

    def apply_management(self, agent: "Agent", **kwargs: Any) -> None:
        self._apply_masking(agent)
        if self.summarize_after is not None:
            if _count_tool_turns(agent.messages) > self.summarize_after:
                self._strategy_label = "summarize"
                try:
                    self._summarizer.reduce_context(agent)
                except Exception:
                    logger.debug("Hybrid summarization skipped", exc_info=True)
                finally:
                    self._strategy_label = "mask"

    def reduce_context(
        self, agent: "Agent", e: Exception | None = None, **kwargs: Any
    ) -> None:
        # Aggressive: mask ALL tool results
        self._apply_masking(agent, override_mask_after=0)
        # Delegate to summarizer for further reduction
        self._summarizer.reduce_context(agent, e=e)

    # ------------------------------------------------------------------

    def _apply_masking(
        self, agent: "Agent", override_mask_after: int | None = None
    ) -> None:
        messages = agent.messages
        m = override_mask_after if override_mask_after is not None else self.mask_after
        cutoff = _find_mask_cutoff(messages, m)
        if override_mask_after is None:
            turn_start = _current_turn_start(messages)
            if turn_start >= 0:
                # Running turn: keep at least current_turn_min_keep results.
                keep = max(m, self.current_turn_min_keep)
                in_turn = _find_mask_cutoff(messages, keep)
                if in_turn > turn_start:
                    cutoff = in_turn
                else:
                    # Earlier turns: cut as of the turn's start, so the cut
                    # stays put while the turn runs. Moving it on every call
                    # would rewrite history and invalidate the prompt cache
                    # each time.
                    cutoff = _find_mask_cutoff(messages[:turn_start], m)
        if cutoff <= 0:
            return
        before_chars = self._masked_chars
        replaced = 0
        names = _tool_names(messages)
        for i in range(cutoff):
            replaced += self._mask_tool_results(messages[i], names)
        added = self._masked_chars - before_chars

        if replaced > 0 and self.bus is not None:
            self.bus.emit(
                {
                    "type": "context.mask",
                    "masked_chars": added,
                    "replaced_steps": replaced,
                    "strategy": self._strategy_label,
                }
            )

    def _mask_tool_results(self, message: dict, names: dict[str, str]) -> int:
        """Mask any tool results in this message. Returns masked result count."""
        if message.get("role") != "user":
            return 0
        masked_count = 0
        for block in message.get("content", []):
            if "toolResult" not in block:
                continue
            tr = block["toolResult"]
            if _is_unmasked_tool(names.get(tr.get("toolUseId"))):
                continue
            items = tr.get("content", [])
            total = sum(len(item.get("text", "")) for item in items)
            if total == 0 or total < self.mask_min_chars:
                continue
            # Already masked — skip
            if len(items) == 1 and items[0].get("text", "").startswith(
                "[output omitted"
            ):
                continue
            self._masked_chars += total
            placeholder = MASK_PLACEHOLDER.format(n=total)
            artifact_refs = extract_artifact_refs(
                "\n".join(item.get("text", "") for item in items)
            )
            if artifact_refs:
                refs = " ".join(
                    f"[blueclaw artifact: {reference}]" for reference in artifact_refs
                )
                placeholder = f"{placeholder}; saved outputs: {refs}"
            tr["content"] = [{"text": placeholder}]
            masked_count += 1
        return masked_count

    def reset_metrics(self) -> None:
        self._masked_chars = 0


def _find_mask_cutoff(messages: list, keep_recent: int) -> int:
    """Return the index before which all tool results should be masked."""
    count = 0
    for idx in range(len(messages) - 1, -1, -1):
        msg = messages[idx]
        if msg.get("role") == "assistant" and any(
            "toolUse" in c for c in msg.get("content", [])
        ):
            count += 1
            if count >= keep_recent:
                return idx
    return 0


def _is_unmasked_tool(name: str | None) -> bool:
    """Same name rule as the Kampung recorder: exact, or an MCP-prefixed name."""
    if not name:
        return False
    return any(name == t or name.endswith("_" + t) for t in UNMASKED_TOOLS)


def _tool_names(messages: list) -> dict[str, str]:
    """Map toolUseId to tool name from assistant toolUse blocks."""
    names: dict[str, str] = {}
    for msg in messages:
        if msg.get("role") != "assistant":
            continue
        for c in msg.get("content", []):
            tu = c.get("toolUse")
            if tu:
                names[tu.get("toolUseId")] = tu.get("name")
    return names


def _current_turn_start(messages: list) -> int:
    """Index of the user message that started the running turn (-1 if none)."""
    for idx in range(len(messages) - 1, -1, -1):
        msg = messages[idx]
        if msg.get("role") == "user" and any(
            "text" in c for c in msg.get("content", [])
        ):
            return idx
    return -1


def _count_tool_turns(messages: list) -> int:
    return sum(
        1
        for m in messages
        if m.get("role") == "assistant"
        and any("toolUse" in c for c in m.get("content", []))
    )
