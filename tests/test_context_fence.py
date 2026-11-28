"""CONTEXT.md must not be saved inside a ```markdown code fence."""

from pathlib import Path
from unittest.mock import patch

from blueclaw import session as session_mod
from blueclaw.workspace import Workspace

FENCED = "```markdown\n# Workspace Context\n\n- fact\n```"


def test_unwrap_strips_one_outer_fence():
    assert (
        session_mod._unwrap_markdown_fence(FENCED) == "# Workspace Context\n\n- fact\n"
    )
    assert session_mod._unwrap_markdown_fence("```\n# A\n```\n") == "# A\n"


def test_unwrap_keeps_unfenced_and_inner_fences():
    plain = "# A\n\n```python\nx = 1\n```\n"
    assert session_mod._unwrap_markdown_fence(plain) == plain


def test_background_update_writes_unfenced(tmp_path: Path):
    ws = Workspace(tmp_path)

    class FakeAgent:
        def __init__(self, **_):
            pass

        def __call__(self, _prompt):
            return FENCED

    with patch.object(session_mod, "Agent", FakeAgent):
        session_mod.update_context_background(object(), "user: hi", ws)
    assert ws.read_context().startswith("# Workspace Context")
    assert "```" not in ws.read_context()
