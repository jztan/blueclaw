"""Tests for scripts/release.py."""

import sys
from pathlib import Path
from unittest.mock import patch

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent / "scripts"))

import release  # noqa: E402

CHANGELOG = """# Changelog

## [Unreleased]

### Added
- A thing.

## [3.0.0] - 2026-05-19

### Added
- Older thing.
"""


@pytest.fixture
def root(tmp_path):
    (tmp_path / "CHANGELOG.md").write_text(CHANGELOG, encoding="utf-8")
    return tmp_path


def test_stamp_changelog_keeps_a_fresh_unreleased_header():
    out = release.stamp_changelog(CHANGELOG, "3.1.0", "2026-11-28")
    assert out.index("## [Unreleased]") < out.index("## [3.1.0] - 2026-11-28")
    assert out.count("## [Unreleased]") == 1
    assert "- A thing." in out.split("## [3.1.0]")[1].split("## [3.0.0]")[0]


def test_stamp_changelog_without_unreleased_raises():
    with pytest.raises(ValueError):
        release.stamp_changelog("# Changelog\n\n## [3.0.0]\n", "3.1.0", "d")


def test_extract_changelog_section_after_stamp(root):
    path = root / "CHANGELOG.md"
    path.write_text(release.stamp_changelog(CHANGELOG, "3.1.0", "d"))
    assert release.extract_changelog_section(root, "3.1.0") == "### Added\n- A thing."
    assert release.extract_unreleased_section(root) == ""


def test_check_unreleased_accepts_entries(root):
    release.check_unreleased(root)


@pytest.mark.parametrize("body", ["", "### Added\n\n", "### Changed\n"])
def test_check_unreleased_refuses_empty_section(root, body):
    (root / "CHANGELOG.md").write_text(
        f"# Changelog\n\n## [Unreleased]\n\n{body}\n## [3.0.0] - d\n\n- Old.\n"
    )
    with pytest.raises(SystemExit):
        release.check_unreleased(root)


def test_notes_file_round_trip(tmp_path):
    path = tmp_path / "n.md"
    release.write_notes_file(path, "v3.1.0", "\n## What's New\n\nBody\n")
    assert release.read_notes_file(path) == ("v3.1.0", "## What's New\n\nBody")
    assert release.load_approved_notes(path, "3.1.0") == (
        "v3.1.0",
        "## What's New\n\nBody",
    )


def test_load_approved_notes_accepts_a_headline_title(tmp_path):
    path = tmp_path / "n.md"
    release.write_notes_file(path, "v3.1.0: Kampung peers", "Body")
    assert release.load_approved_notes(path, "3.1.0")[0] == "v3.1.0: Kampung peers"


@pytest.mark.parametrize(
    "content",
    [
        "<!-- title: v3.0.1 -->\nBody\n",  # drafted for another version
        "<!-- title: v3.1.00 -->\nBody\n",  # not this tag
        "Body without a title\n",
        "<!-- title: v3.1.0 -->\n\n",  # empty body
    ],
)
def test_load_approved_notes_rejects_bad_files(tmp_path, content):
    path = tmp_path / "n.md"
    path.write_text(content)
    with pytest.raises(release.NotesFileError):
        release.load_approved_notes(path, "3.1.0")


def test_load_approved_notes_missing_file(tmp_path):
    with pytest.raises(release.NotesFileError):
        release.load_approved_notes(tmp_path / "nope.md", "3.1.0")


def test_preview_saves_draft_and_keeps_an_edited_one(root, capsys):
    config = release.ReleaseConfig("minor", True, root)
    release.preview_release_notes(config, "3.1.0")
    path = release.notes_file_path(root, "3.1.0")
    title, body = release.read_notes_file(path)
    assert title == "v3.1.0"
    assert "- A thing." in body and "pip install blueclaw==3.1.0" in body

    path.write_text("<!-- title: v3.1.0 -->\nEdited\n")
    release.preview_release_notes(config, "3.1.0")
    assert release.read_notes_file(path) == ("v3.1.0", "Edited")


def test_version_bump_stages_uv_lock(tmp_path):
    config = release.ReleaseConfig("minor", False, tmp_path)
    with patch.object(release, "run_command") as run:
        release.commit_version_bump(config, "3.1.0")
    added = [
        c.args[0][2] for c in run.call_args_list if c.args[0][:2] == ["git", "add"]
    ]
    assert "uv.lock" in added


def test_wait_for_publish_workflow_matches_the_tag_commit():
    def fake_run(cmd, **kw):
        if cmd[:2] == ["git", "rev-parse"]:
            return release.subprocess.CompletedProcess(cmd, 0, "abc123\n", "")
        runs = (
            '[{"databaseId": 1, "status": "completed", "conclusion": "failure",'
            ' "headSha": "other", "url": "u1"},'
            ' {"databaseId": 2, "status": "completed", "conclusion": "success",'
            ' "headSha": "abc123", "url": "u2"}]'
        )
        return release.subprocess.CompletedProcess(cmd, 0, runs, "")

    with patch.object(release, "run_command", side_effect=fake_run):
        assert release.wait_for_publish_workflow("3.1.0") is True


def test_wait_for_publish_workflow_reports_failure():
    def fake_run(cmd, **kw):
        if cmd[:2] == ["git", "rev-parse"]:
            return release.subprocess.CompletedProcess(cmd, 0, "abc123\n", "")
        runs = (
            '[{"databaseId": 2, "status": "completed", "conclusion": "failure",'
            ' "headSha": "abc123", "url": "u2"}]'
        )
        return release.subprocess.CompletedProcess(cmd, 0, runs, "")

    with patch.object(release, "run_command", side_effect=fake_run):
        assert release.wait_for_publish_workflow("3.1.0") is False


# main(): the order of the outward steps.

STEPS = [
    "preflight_checks",
    "create_release_branch",
    "update_pyproject_toml",
    "update_init_py",
    "update_changelog",
    "update_roadmap",
    "regenerate_uv_lock",
    "commit_version_bump",
    "merge_to_master_and_tag",
    "wait_for_publish_workflow",
    "wait_for_pypi",
    "create_github_release",
    "merge_back_to_develop",
]


def _run_main(tmp_path, argv, results=None, overrides=None):
    calls = []
    results = results or {}
    overrides = overrides or {}

    def recorder(name):
        def fn(*a, **kw):
            calls.append(name)
            return results.get(name, True)

        return fn

    fake_root = tmp_path / "scripts" / "release.py"
    fake_root.parent.mkdir(exist_ok=True)
    (tmp_path / "pyproject.toml").write_text('version = "3.0.0"\n')
    (tmp_path / "CHANGELOG.md").write_text(CHANGELOG)
    patches = [patch.object(release, n, overrides.get(n) or recorder(n)) for n in STEPS]
    patches.append(patch.object(release, "__file__", str(fake_root)))
    patches.append(patch.object(release, "print_recovery_instructions"))
    for p in patches:
        p.start()
    try:
        release.main(argv)
        code = 0
    except SystemExit as e:
        code = e.code
    finally:
        for p in patches:
            p.stop()
    return calls, code


def test_github_release_comes_after_pypi(tmp_path):
    calls, code = _run_main(tmp_path, ["minor"])
    assert code == 0
    assert calls.index("wait_for_pypi") < calls.index("create_github_release")
    assert calls.index("wait_for_publish_workflow") < calls.index("wait_for_pypi")
    notes = release.notes_file_path(tmp_path, "3.1.0")
    assert not notes.exists()  # cleaned up after success


def test_failed_publish_stops_before_release_and_merge_back(tmp_path):
    calls, code = _run_main(
        tmp_path, ["minor"], results={"wait_for_publish_workflow": False}
    )
    assert code == 1
    assert "create_github_release" not in calls
    assert "merge_back_to_develop" not in calls
    # The notes stay on disk for the recovery commands.
    assert release.notes_file_path(tmp_path, "3.1.0").exists()


def test_wrong_notes_file_stops_before_branching(tmp_path):
    bad = tmp_path / "notes.md"
    bad.write_text("<!-- title: v3.0.1 -->\nBody\n")
    calls, code = _run_main(tmp_path, ["minor", "--notes-file", str(bad)])
    assert code == 1
    assert "create_release_branch" not in calls


def test_reviewed_draft_is_what_gets_published(tmp_path):
    draft = release.notes_file_path(tmp_path, "3.1.0")
    release.write_notes_file(draft, "v3.1.0", "Reviewed body")
    seen = {}

    def capture(config, version):
        seen["notes"] = release.read_notes_file(draft)

    _, code = _run_main(
        tmp_path, ["minor"], overrides={"create_github_release": capture}
    )
    assert code == 0
    assert seen["notes"] == ("v3.1.0", "Reviewed body")


def test_create_github_release_posts_the_file_body(tmp_path):
    release.write_notes_file(
        release.notes_file_path(tmp_path, "3.1.0"), "v3.1.0", "Body text"
    )
    config = release.ReleaseConfig("minor", False, tmp_path)
    posted = {}

    def fake_run(cmd, **kw):
        path = Path(cmd[cmd.index("--notes-file") + 1])
        posted["title"] = cmd[cmd.index("--title") + 1]
        posted["body"] = path.read_text()
        return release.subprocess.CompletedProcess(cmd, 0, "", "")

    with patch.object(release, "run_command", side_effect=fake_run):
        release.create_github_release(config, "3.1.0")
    assert posted == {"title": "v3.1.0", "body": "Body text\n"}
    assert not list(tmp_path.glob("*.body.md"))
