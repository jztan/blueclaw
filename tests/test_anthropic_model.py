"""Anthropic prompt-cache usage and the prompt_cache switch."""

from unittest.mock import patch

import yaml

from blueclaw.anthropic_model import BlueclawAnthropicModel
from blueclaw.models import SessionConfig
from blueclaw.session import build_model, load_config


def _model():
    return BlueclawAnthropicModel(model_id="claude-haiku-5-5", max_tokens=10)


def test_metadata_keeps_cache_tokens():
    # Strands 1.39 maps only input/output tokens, so cache reads and writes
    # vanished from traces and cost.
    chunk = _model().format_chunk(
        {
            "type": "metadata",
            "usage": {
                "input_tokens": 50,
                "output_tokens": 20,
                "cache_read_input_tokens": 7000,
                "cache_creation_input_tokens": 300,
            },
        }
    )
    usage = chunk["metadata"]["usage"]
    assert usage["inputTokens"] == 50
    assert usage["cacheReadInputTokens"] == 7000
    assert usage["cacheWriteInputTokens"] == 300
    # totalTokens counts every token the model processed, cached or not, so
    # token totals stay comparable with caching on and off.
    assert usage["totalTokens"] == 7370


def test_metadata_without_cache_is_unchanged():
    chunk = _model().format_chunk(
        {"type": "metadata", "usage": {"input_tokens": 5, "output_tokens": 2}}
    )
    assert chunk["metadata"]["usage"] == {
        "inputTokens": 5,
        "outputTokens": 2,
        "totalTokens": 7,
    }


def test_other_chunks_pass_through():
    chunk = _model().format_chunk({"type": "message_start"})
    assert chunk == {"messageStart": {"role": "assistant"}}


def test_build_model_prompt_cache_sets_top_level_cache_control():
    with patch.dict("os.environ", {"ANTHROPIC_API_KEY": "k"}, clear=False):
        with patch("blueclaw.anthropic_model.BlueclawAnthropicModel") as cls:
            build_model(SessionConfig(model_id="claude-haiku-5-5", prompt_cache=True))
            assert cls.call_args.kwargs["params"] == {
                "cache_control": {"type": "ephemeral"}
            }
            build_model(SessionConfig(model_id="claude-haiku-5-5", prompt_cache=False))
            assert "params" not in cls.call_args.kwargs


def test_prompt_cache_from_yaml(tmp_path):
    p = tmp_path / "blueclaw.yaml"
    p.write_text(yaml.dump({"model": {"model_id": "m", "prompt_cache": True}}))
    assert load_config(p).prompt_cache is True
    p.write_text(yaml.dump({"model": {"model_id": "m", "prompt_cache": False}}))
    assert load_config(p).prompt_cache is False
    p.write_text(yaml.dump({"model": {"model_id": "m"}}))
    assert load_config(p).prompt_cache is True  # on by default
