"""Strands' AnthropicModel with prompt-cache token counts kept.

Strands 1.39 maps only `input_tokens` and `output_tokens` from Anthropic's
usage, so cache reads and writes never reached traces or cost. With prompt
caching on, the uncached `input_tokens` are a small part of the prompt, and
cost (cache writes are 1.25x input) would be under-reported.
"""

from __future__ import annotations

from typing import Any

from strands.models import AnthropicModel


class BlueclawAnthropicModel(AnthropicModel):
    """AnthropicModel that reports cache reads and writes in its usage."""

    def format_chunk(self, event: dict[str, Any]):
        chunk = super().format_chunk(event)
        if event.get("type") == "metadata":
            raw = event.get("usage") or {}
            read = int(raw.get("cache_read_input_tokens") or 0)
            write = int(raw.get("cache_creation_input_tokens") or 0)
            usage = chunk["metadata"]["usage"]
            if read:
                usage["cacheReadInputTokens"] = read
            if write:
                usage["cacheWriteInputTokens"] = write
            # Count every token the model processed, so totals stay
            # comparable with caching on and off.
            usage["totalTokens"] += read + write
        return chunk
