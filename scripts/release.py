#!/usr/bin/env python3
"""
Release automation script for blueclaw using gitflow.

Usage:
    python scripts/release.py [patch|minor|major] [--dry-run] [--notes-file PATH]

Examples:
    python scripts/release.py patch           # 1.2.4 -> 1.2.5
    python scripts/release.py minor           # 1.2.4 -> 1.3.0
    python scripts/release.py major           # 1.2.4 -> 2.0.0
    python scripts/release.py minor --dry-run # Preview, and save the notes draft

Gitflow:
    1. Start from develop branch
    2. Pre-flight: clean tree, tests pass, gh available, [Unreleased] has content
    3. Release notes: `--dry-run` saves a draft to release_notes_vX.Y.Z.md
       (gitignored). Edit it in any app; the real run publishes that file as
       written (or pass `--notes-file PATH`). It is checked for the right
       version before anything is branched.
    4. Create release/vX.Y.Z branch, bump versions, regenerate uv.lock
    5. Merge to master, push the tag (triggers publish-pypi.yml)
    6. Wait for the publish-pypi run on the tag, then for PyPI to serve it
    7. Create the GitHub release (only once `pip install` will work)
    8. Merge back to develop, delete the release branch and the notes draft

If publishing fails after the tag is pushed, the script stops and prints the
current state and the commands to finish or recover.
"""

import argparse
import json
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import date
from pathlib import Path

PACKAGE = "blueclaw"
REPO = "jztan/blueclaw"
# Selected by file name, not by the workflow's `name:`. Renaming the
# workflow file breaks the publish poll, so every release would time out.
PUBLISH_WORKFLOW = "publish-pypi.yml"

UNRELEASED_RE = re.compile(
    r"^## \[Unreleased\][^\n]*\n(.*?)(?=^## \[|\Z)",
    re.IGNORECASE | re.DOTALL | re.MULTILINE,
)
TITLE_RE = re.compile(r"<!-- title: (.*?) -->\n")


@dataclass
class ReleaseConfig:
    """Configuration for release automation."""

    bump_type: str
    dry_run: bool
    project_root: Path


class NotesFileError(ValueError):
    """A notes file cannot be published for this version."""


def run_command(
    cmd: list[str],
    *,
    check: bool = True,
    capture_output: bool = True,
    dry_run: bool = False,
    dry_run_msg: str | None = None,
) -> subprocess.CompletedProcess[str]:
    """Run a shell command with optional dry-run support."""
    if dry_run and dry_run_msg:
        print(f"  [DRY-RUN] Would run: {' '.join(cmd)}")
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    result = subprocess.run(cmd, capture_output=capture_output, text=True, check=False)
    if check and result.returncode != 0:
        print(f"Error running command: {' '.join(cmd)}")
        print(f"  stdout: {result.stdout}")
        print(f"  stderr: {result.stderr}")
        sys.exit(1)
    return result


def get_current_version(project_root: Path) -> str:
    """Read current version from pyproject.toml."""
    pyproject = project_root / "pyproject.toml"
    content = pyproject.read_text(encoding="utf-8")
    match = re.search(r'^version\s*=\s*"([^"]+)"', content, re.MULTILINE)
    if not match:
        print("Error: Could not find version in pyproject.toml")
        sys.exit(1)
    return match.group(1)


def calculate_new_version(current: str, bump_type: str) -> str:
    """Calculate new version based on bump type."""
    parts = current.split(".")
    if len(parts) != 3:
        print(f"Error: Invalid version format: {current}")
        sys.exit(1)

    major, minor, patch = map(int, parts)

    if bump_type == "major":
        return f"{major + 1}.0.0"
    if bump_type == "minor":
        return f"{major}.{minor + 1}.0"
    return f"{major}.{minor}.{patch + 1}"


def extract_unreleased_section(project_root: Path) -> str:
    """The body of CHANGELOG.md's [Unreleased] section, or "" if none."""
    content = (project_root / "CHANGELOG.md").read_text(encoding="utf-8")
    match = UNRELEASED_RE.search(content)
    return match.group(1).strip() if match else ""


def check_unreleased(project_root: Path) -> None:
    """Refuse to release with no documented changes.

    Stamping an empty [Unreleased] would publish release notes that say
    nothing, so fail before anything is branched instead.
    """
    body = extract_unreleased_section(project_root)
    if not re.search(r"^\s*[-*] ", body, re.MULTILINE):
        print(
            "Error: CHANGELOG.md's [Unreleased] section has no entries.\n"
            "Document the changes for this release before running the script."
        )
        sys.exit(1)


def preflight_checks(config: ReleaseConfig) -> None:
    """Verify prerequisites for release."""
    print("\n=== Pre-flight Checks ===\n")

    print("Checking git status...")
    result = run_command(["git", "status", "--porcelain"])
    if result.stdout.strip():
        print("Error: Working directory is not clean. Please commit or stash changes.")
        print(result.stdout)
        sys.exit(1)
    print("  ✓ Working directory is clean")

    print("Checking current branch...")
    result = run_command(["git", "rev-parse", "--abbrev-ref", "HEAD"])
    branch = result.stdout.strip()
    if branch != "develop":
        print(
            "Error: Must be on 'develop' branch to start release, "
            f"currently on '{branch}'"
        )
        sys.exit(1)
    print("  ✓ On develop branch")

    print("Pulling latest changes...")
    run_command(["git", "pull", "origin", "develop"])
    print("  ✓ Up to date with origin/develop")

    print("Checking CHANGELOG.md...")
    check_unreleased(config.project_root)
    print("  ✓ [Unreleased] has entries")

    print("Running tests...")
    result = run_command(
        ["pytest", "tests/", "-v", "--tb=short"],
        check=False,
        capture_output=True,
    )
    if result.returncode != 0:
        print("Error: Tests failed. Please fix before releasing.")
        print(result.stdout)
        print(result.stderr)
        sys.exit(1)
    print("  ✓ All tests pass")

    print("Checking gh CLI...")
    result = run_command(["which", "gh"], check=False)
    if result.returncode != 0:
        print("Error: 'gh' CLI not found. Install with: brew install gh")
        sys.exit(1)
    result = run_command(["gh", "auth", "status"], check=False, capture_output=True)
    if result.returncode != 0:
        print("  ⚠ gh CLI not authenticated. Starting login...")
        login_result = subprocess.run(["gh", "auth", "login"], check=False)
        if login_result.returncode != 0:
            print("Error: gh authentication failed")
            sys.exit(1)
    print("  ✓ gh CLI available and authenticated")


def create_release_branch(new_version: str, dry_run: bool) -> str:
    """Create release branch from develop."""
    print("\n=== Create Release Branch ===\n")

    branch_name = f"release/v{new_version}"

    if dry_run:
        print(f"  [DRY-RUN] Would create branch: {branch_name}")
    else:
        run_command(["git", "checkout", "-b", branch_name])
        print(f"  ✓ Created and switched to: {branch_name}")

    return branch_name


def update_pyproject_toml(project_root: Path, new_version: str, dry_run: bool) -> None:
    """Update version in pyproject.toml."""
    pyproject = project_root / "pyproject.toml"
    content = pyproject.read_text(encoding="utf-8")
    new_content = re.sub(
        r'^(version\s*=\s*)"[^"]+"',
        f'\\1"{new_version}"',
        content,
        flags=re.MULTILINE,
    )

    if dry_run:
        print(f"  [DRY-RUN] Would update pyproject.toml version to {new_version}")
    else:
        pyproject.write_text(new_content, encoding="utf-8")
        print("  ✓ Updated pyproject.toml")


def update_init_py(project_root: Path, new_version: str, dry_run: bool) -> None:
    """Update __version__ in __init__.py."""
    init_py = project_root / PACKAGE / "__init__.py"
    content = init_py.read_text(encoding="utf-8")
    new_content = re.sub(
        r'^(__version__\s*=\s*)"[^"]+"',
        f'\\1"{new_version}"',
        content,
        flags=re.MULTILINE,
    )

    if dry_run:
        print(f"  [DRY-RUN] Would update __init__.py version to {new_version}")
    else:
        init_py.write_text(new_content, encoding="utf-8")
        print("  ✓ Updated __init__.py")


def stamp_changelog(content: str, new_version: str, today: str) -> str:
    """Turn [Unreleased] into the version's header, with a fresh empty
    [Unreleased] above it for the next round of entries."""
    new_content, count = re.subn(
        r"^## \[Unreleased\][^\n]*\n",
        f"## [Unreleased]\n\n## [{new_version}] - {today}\n",
        content,
        count=1,
        flags=re.IGNORECASE | re.MULTILINE,
    )
    if count == 0:
        raise ValueError("CHANGELOG.md has no [Unreleased] section")
    return new_content


def update_changelog(project_root: Path, new_version: str, dry_run: bool) -> None:
    """Stamp CHANGELOG.md's [Unreleased] section with the new version."""
    changelog = project_root / "CHANGELOG.md"
    content = changelog.read_text(encoding="utf-8")
    new_content = stamp_changelog(content, new_version, date.today().isoformat())

    if dry_run:
        print(f"  [DRY-RUN] Would update CHANGELOG.md with version {new_version}")
    else:
        changelog.write_text(new_content, encoding="utf-8")
        print("  ✓ Updated CHANGELOG.md")


def update_roadmap(project_root: Path, new_version: str, dry_run: bool) -> None:
    """Update docs/roadmap.md "Current:" marker to reflect the just-shipped
    version. Idempotent: if the file is missing or has no "Current:" line,
    this is a no-op rather than a hard failure (the roadmap is documentation,
    not part of the release pipeline)."""
    roadmap = project_root / "docs" / "roadmap.md"
    if not roadmap.exists():
        print("  - docs/roadmap.md not present, skipping")
        return
    content = roadmap.read_text(encoding="utf-8")

    # Match: > **Current:** v2.2 complete. v2.3 next ...
    current_re = re.compile(r"(\*\*Current:\*\*\s*)v(\d+\.\d+)[^\n]*")
    match = current_re.search(content)
    if not match:
        print("  - docs/roadmap.md has no 'Current:' marker, skipping")
        return

    major, minor = new_version.split(".")[:2]
    replacement = f"\\1v{major}.{minor} complete. v{major}.{int(minor) + 1} next."
    new_content = current_re.sub(replacement, content, count=1)

    if new_content == content:
        print("  - docs/roadmap.md already up to date")
        return

    if dry_run:
        print(
            f"  [DRY-RUN] Would update docs/roadmap.md 'Current:' to v{major}.{minor}"
        )
    else:
        roadmap.write_text(new_content, encoding="utf-8")
        print(f"  ✓ Updated docs/roadmap.md (Current: v{major}.{minor})")


def regenerate_uv_lock(config: ReleaseConfig) -> None:
    """Regenerate uv.lock so it records the new project version."""
    if config.dry_run:
        print("  [DRY-RUN] Would run: uv lock")
    else:
        run_command(["uv", "lock"])
        print("  ✓ Regenerated uv.lock")


def extract_changelog_section(project_root: Path, version: str) -> str:
    """Extract the changelog section for a specific version."""
    content = (project_root / "CHANGELOG.md").read_text(encoding="utf-8")
    pattern = rf"^## \[{re.escape(version)}\][^\n]*\n(.*?)(?=^## \[|\Z)"
    match = re.search(pattern, content, re.DOTALL | re.MULTILINE)
    return match.group(1).strip() if match else ""


def build_release_body(changelog_section: str, new_version: str) -> str:
    """Release notes: the changelog section plus install and links."""
    tag = f"v{new_version}"
    return f"""## What's New in {tag}

{changelog_section}

## Installation

```bash
pip install {PACKAGE}=={new_version}
```

## Links
- [PyPI Package](https://pypi.org/project/{PACKAGE}/{new_version}/)
- [Full Changelog](https://github.com/{REPO}/blob/master/CHANGELOG.md)
"""


def notes_file_path(project_root: Path, new_version: str) -> Path:
    """Where the notes draft lives (gitignored), for review and recovery."""
    return project_root / f"release_notes_v{new_version}.md"


def write_notes_file(path: Path, title: str, body: str) -> None:
    """Persist notes; the first line is an invisible title comment."""
    path.write_text(f"<!-- title: {title} -->\n{body.strip()}\n", encoding="utf-8")


def read_notes_file(path: Path) -> tuple[str | None, str]:
    """Read persisted notes back. Returns (title or None, body)."""
    content = path.read_text(encoding="utf-8")
    title = None
    match = TITLE_RE.match(content)
    if match:
        title, content = match.group(1).strip(), content[match.end() :]
    return title, content.strip()


def load_approved_notes(path: Path, new_version: str) -> tuple[str, str]:
    """Validate a reviewed notes file and return (title, body).

    Runs before anything is branched or tagged, so a wrong file stops the
    release while stopping is still free. It catches a draft made for
    another version (a patch/minor mix-up, or a leftover file).
    """
    tag = f"v{new_version}"
    if not path.is_file():
        raise NotesFileError(f"notes file not found: {path}")
    title, body = read_notes_file(path)
    if not body:
        raise NotesFileError(f"notes file {path} has an empty body")
    if title is None or not (title == tag or title.startswith(f"{tag}:")):
        raise NotesFileError(
            f"notes file {path} is titled {title!r}; this release is {tag}. "
            f"The first line must be `<!-- title: {tag} -->`."
        )
    return title, body


def preview_release_notes(config: ReleaseConfig, new_version: str) -> None:
    """Dry run: build the notes from [Unreleased], print them, save a draft.

    An existing draft is never overwritten, since it may hold edits; delete
    it to get a fresh one.
    """
    print("\n=== Release Notes (Preview) ===\n")
    notes_path = notes_file_path(config.project_root, new_version)
    if notes_path.exists():
        print(f"  [DRY-RUN] Keeping the existing draft at {notes_path}")
        print("  [DRY-RUN] (delete it to generate a fresh one)")
        return
    body = build_release_body(
        extract_unreleased_section(config.project_root), new_version
    )
    print(body)
    write_notes_file(notes_path, f"v{new_version}", body)
    print(f"  ✓ Draft saved to {notes_path}")
    print("    Edit it in any app; the real run publishes it as written.")


def commit_version_bump(config: ReleaseConfig, new_version: str) -> None:
    """Commit version bump changes on release branch."""
    print("\n=== Commit Version Bump ===\n")

    files = [
        "pyproject.toml",
        f"{PACKAGE}/__init__.py",
        "CHANGELOG.md",
        "docs/roadmap.md",
        "uv.lock",
    ]
    for f in files:
        run_command(
            ["git", "add", f],
            dry_run=config.dry_run,
            dry_run_msg=f"git add {f}",
        )
    if config.dry_run:
        print(f"  [DRY-RUN] Would stage: {', '.join(files)}")
    else:
        print("  ✓ Staged changes")

    commit_msg = f"chore: bump version to v{new_version}"
    run_command(
        ["git", "commit", "-m", commit_msg],
        dry_run=config.dry_run,
        dry_run_msg=f"git commit -m '{commit_msg}'",
    )
    if config.dry_run:
        print(f"  [DRY-RUN] Would commit: {commit_msg}")
    else:
        print("  ✓ Committed changes")


def merge_to_master_and_tag(
    config: ReleaseConfig, new_version: str, release_branch: str
) -> None:
    """Merge release branch to master and create tag."""
    print("\n=== Merge to Master & Tag ===\n")

    tag = f"v{new_version}"

    if config.dry_run:
        print("  [DRY-RUN] Would checkout master")
        print(f"  [DRY-RUN] Would merge {release_branch} into master")
        print(f"  [DRY-RUN] Would create tag: {tag}")
        print("  [DRY-RUN] Would push master with tags")
    else:
        run_command(["git", "checkout", "master"])
        run_command(["git", "pull", "origin", "master"])
        print("  ✓ Checked out master")

        run_command(["git", "merge", release_branch, "--no-edit"])
        print(f"  ✓ Merged {release_branch}")

        run_command(["git", "tag", "-a", tag, "-m", f"Release {tag}"])
        print(f"  ✓ Created tag: {tag}")

        run_command(["git", "push", "origin", "master", "--tags"])
        print("  ✓ Pushed master with tags")


def wait_for_publish_workflow(new_version: str, max_wait: int = 1800) -> bool:
    """Poll the publish-pypi run started by the tag push.

    True only if the run on the tag's commit completes with success. False
    on any other conclusion or on timeout. Prints the run URL either way.
    """
    tag = f"v{new_version}"
    print("\n=== Publish Workflow ===\n")

    # An annotated tag has its own object id; Actions reports the commit.
    tag_sha = run_command(["git", "rev-parse", f"{tag}^{{commit}}"]).stdout.strip()
    print(f"  Watching {PUBLISH_WORKFLOW} for {tag} ({tag_sha[:7]})...")

    start_time = time.time()
    check_interval = 15
    last_status: str | None = None

    while time.time() - start_time < max_wait:
        elapsed = int(time.time() - start_time)
        result = run_command(
            [
                "gh",
                "run",
                "list",
                f"--workflow={PUBLISH_WORKFLOW}",
                "--limit",
                "10",
                "--json",
                "databaseId,status,conclusion,headSha,url",
            ],
            check=False,
        )
        if result.returncode != 0:
            print(f"  ⚠ gh run list failed: {result.stderr.strip()}; retrying...")
            time.sleep(check_interval)
            continue
        try:
            runs = json.loads(result.stdout)
        except json.JSONDecodeError:
            time.sleep(check_interval)
            continue

        match = next((r for r in runs if r.get("headSha") == tag_sha), None)
        if match is None:
            print(f"  Run not yet registered... ({elapsed}s elapsed)")
            time.sleep(10)
            continue

        status = match.get("status")
        conclusion = match.get("conclusion")
        url = match.get("url", "")
        run_id = match.get("databaseId")

        if status == "completed":
            if conclusion == "success":
                print(f"  ✓ {PUBLISH_WORKFLOW} run succeeded ({url})")
                return True
            print(f"  ✗ {PUBLISH_WORKFLOW} run finished with conclusion={conclusion}")
            print(f"    URL: {url}")
            print(f"    Logs: gh run view {run_id} --log-failed")
            return False

        if status != last_status:
            print(f"  Run {run_id} status={status}... ({elapsed}s elapsed)")
            last_status = status
        else:
            print(f"  Still {status}... ({elapsed}s elapsed)")
        time.sleep(check_interval)

    print(f"  ⚠ Timeout after {max_wait}s waiting for {PUBLISH_WORKFLOW}")
    return False


def wait_for_pypi(new_version: str, max_wait: int = 600) -> bool:
    """Wait for the version to be served by PyPI's JSON API.

    `pip index versions` can report a version before the JSON API (and so
    before every installer) has it, so ask the JSON API directly.
    """
    print("\n=== Waiting for PyPI ===\n")

    url = f"https://pypi.org/pypi/{PACKAGE}/{new_version}/json"
    start_time = time.time()
    check_interval = 15

    while time.time() - start_time < max_wait:
        try:
            with urllib.request.urlopen(url, timeout=10) as resp:
                if resp.status == 200:
                    print(f"  ✓ Version {new_version} is available on PyPI")
                    return True
        except urllib.error.HTTPError as e:
            if e.code != 404:
                print(f"  Unexpected status {e.code}, retrying...")
        except urllib.error.URLError as e:
            print(f"  Network error: {e.reason}, retrying...")

        elapsed = int(time.time() - start_time)
        print(f"  Waiting for PyPI... ({elapsed}s elapsed)")
        time.sleep(check_interval)

    print("  ⚠ Timeout waiting for PyPI. Package may not be available yet.")
    return False


def print_recovery_instructions(
    new_version: str, release_branch: str, project_root: Path
) -> None:
    """Say what state the release is in and how to finish or back out,
    for a failure after the tag was pushed."""
    tag = f"v{new_version}"
    notes = notes_file_path(project_root, new_version)
    print("\n" + "=" * 60)
    print(f"  RELEASE {tag} INCOMPLETE")
    print("=" * 60)
    print()
    print("  Current state:")
    print(f"    - Tag {tag} is pushed to origin")
    print(f"    - master has the version-bump commit for {tag}")
    print("    - The GitHub release was NOT created")
    print(f"    - develop is unchanged; {release_branch} still exists locally")
    if notes.exists():
        print(f"    - The release notes are saved at {notes}")
    print()
    print("  Investigate:")
    print(f"    gh run list --workflow={PUBLISH_WORKFLOW} --limit 5")
    print("    gh run view <run-id> --log-failed")
    print()
    print("  Then choose one:")
    print("    A) If the failure was flaky, rerun the tag's workflow:")
    print("         gh run rerun <run-id>")
    print("       A rerun uses the tag's existing commit, so it only helps")
    print("       when the failure was flaky. If it is deterministic, fix it")
    print("       on a branch, merge it into the release branch and master,")
    print("       and re-cut the tag (safe only while nothing references the")
    print("       old tag: no PyPI upload and no GitHub release):")
    print(f"         git checkout {release_branch} && git merge --no-ff fix/<topic>")
    print(f"         git checkout master && git merge --no-ff {release_branch}")
    print(f'         git tag -d {tag} && git tag -a {tag} -m "Release {tag}"')
    print(f"         git push origin :refs/tags/{tag} && git push origin master --tags")
    print("       Once PyPI has the version, finish the remaining steps:")
    print(f'         gh release create {tag} --title {tag} --notes-file "{notes}"')
    print(f"         git checkout develop && git merge {release_branch} && git push")
    print(f"         git branch -d {release_branch}")
    print("    B) Burn this version and ship the next patch from develop")
    print("       (needs the tag deleted and the master commit reverted, which")
    print(f"        is destructive: only if nobody has pulled {tag}).")
    print("=" * 60)


def create_github_release(config: ReleaseConfig, new_version: str) -> None:
    """Create the GitHub release from the saved notes file."""
    print("\n=== GitHub Release ===\n")

    tag = f"v{new_version}"
    notes_path = notes_file_path(config.project_root, new_version)

    if config.dry_run:
        print(f"  [DRY-RUN] Would create GitHub release {tag} from {notes_path}")
        return

    title, body = read_notes_file(notes_path)
    body_file = notes_path.with_suffix(".body.md")
    body_file.write_text(body + "\n", encoding="utf-8")
    try:
        result = run_command(
            [
                "gh",
                "release",
                "create",
                tag,
                "--title",
                title or tag,
                "--notes-file",
                str(body_file),
            ],
            check=False,
        )
    finally:
        body_file.unlink(missing_ok=True)
    if result.returncode != 0:
        print("  ✗ gh release create failed:")
        print(f"    {result.stderr.strip()}")
        print_recovery_instructions(
            new_version, f"release/v{new_version}", config.project_root
        )
        sys.exit(1)
    print(f"  ✓ Created GitHub release: {title or tag}")


def merge_back_to_develop(config: ReleaseConfig, release_branch: str) -> None:
    """Merge release branch back to develop and cleanup."""
    print("\n=== Merge Back to Develop ===\n")

    if config.dry_run:
        print("  [DRY-RUN] Would checkout develop")
        print(f"  [DRY-RUN] Would merge {release_branch} into develop")
        print("  [DRY-RUN] Would push develop")
        print(f"  [DRY-RUN] Would delete branch {release_branch}")
    else:
        run_command(["git", "checkout", "develop"])
        run_command(["git", "pull", "origin", "develop"])
        print("  ✓ Checked out develop")

        run_command(["git", "merge", release_branch, "--no-edit"])
        print(f"  ✓ Merged {release_branch}")

        run_command(["git", "push", "origin", "develop"])
        print("  ✓ Pushed develop")

        run_command(["git", "branch", "-d", release_branch])
        run_command(["git", "push", "origin", "--delete", release_branch], check=False)
        print(f"  ✓ Deleted branch: {release_branch}")


def main(argv: list[str] | None = None) -> None:
    """Main entry point for release automation."""
    parser = argparse.ArgumentParser(
        description="Release automation for blueclaw (gitflow)",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""\
Examples:
  python scripts/release.py patch           # 1.2.4 -> 1.2.5
  python scripts/release.py minor           # 1.2.4 -> 1.3.0
  python scripts/release.py major           # 1.2.4 -> 2.0.0
  python scripts/release.py minor --dry-run # Preview, and save the notes draft

Gitflow:
  develop -> release/vX.Y.Z -> master (tagged) -> merge back to develop
        """,
    )
    parser.add_argument(
        "bump_type",
        choices=["patch", "minor", "major"],
        help="Version bump type",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Preview changes without executing; saves the release notes draft",
    )
    parser.add_argument(
        "--notes-file",
        type=Path,
        default=None,
        help="Publish these reviewed notes instead of the saved draft",
    )

    args = parser.parse_args(argv)

    project_root = Path(__file__).parent.parent.resolve()

    config = ReleaseConfig(
        bump_type=args.bump_type,
        dry_run=args.dry_run,
        project_root=project_root,
    )

    print("=" * 60)
    print("  blueclaw Release Automation (Gitflow)")
    print("=" * 60)

    if config.dry_run:
        print("\n  ⚠️  DRY-RUN MODE - No changes will be made\n")

    # Step 1: Pre-flight checks
    preflight_checks(config)

    # Step 2: Calculate new version
    current_version = get_current_version(config.project_root)
    new_version = calculate_new_version(current_version, config.bump_type)
    notes_path = notes_file_path(config.project_root, new_version)

    # Step 3: Reviewed notes (explicit, or the draft a dry run saved) are
    # checked now, before anything is branched or tagged.
    notes_source = args.notes_file or (notes_path if notes_path.exists() else None)
    approved: tuple[str, str] | None = None
    if notes_source is not None:
        try:
            approved = load_approved_notes(notes_source, new_version)
        except NotesFileError as exc:
            print(f"Error: {exc}")
            sys.exit(1)
        print(f"\nUsing reviewed release notes from {notes_source}")

    # Step 4: Create release branch and bump
    release_branch = create_release_branch(new_version, config.dry_run)

    print("\n=== Version Bump ===\n")
    print(f"Version: {current_version} -> {new_version}")
    print()
    update_pyproject_toml(config.project_root, new_version, config.dry_run)
    update_init_py(config.project_root, new_version, config.dry_run)
    update_changelog(config.project_root, new_version, config.dry_run)
    update_roadmap(config.project_root, new_version, config.dry_run)
    regenerate_uv_lock(config)

    commit_version_bump(config, new_version)

    # Step 5: Settle the notes now, so the unattended waits come after.
    if config.dry_run:
        if approved is None:
            preview_release_notes(config, new_version)
        else:
            print(f"\n  [DRY-RUN] Would publish the notes in {notes_source}")
    else:
        print("\n=== Release Notes ===\n")
        if approved is None:
            section = extract_changelog_section(config.project_root, new_version)
            approved = (f"v{new_version}", build_release_body(section, new_version))
            print("  No reviewed notes file; using the changelog section.")
        write_notes_file(notes_path, *approved)
        print(f"  ✓ Notes saved to {notes_path}")

    # Step 6: Merge to master and tag (the tag push starts publish-pypi.yml)
    merge_to_master_and_tag(config, new_version, release_branch)

    # Step 7: The GitHub release waits for PyPI, so its `pip install` line
    # works the moment it is published.
    if config.dry_run:
        print("\n=== Publish Workflow ===\n")
        print(f"  [DRY-RUN] Would poll the {PUBLISH_WORKFLOW} run to completion")
        print("\n=== Waiting for PyPI ===\n")
        print("  [DRY-RUN] Would wait for PyPI availability")
    elif not (wait_for_publish_workflow(new_version) and wait_for_pypi(new_version)):
        print_recovery_instructions(new_version, release_branch, config.project_root)
        sys.exit(1)

    # Step 8: Create the GitHub release
    create_github_release(config, new_version)

    # Step 9: Merge back to develop and cleanup
    merge_back_to_develop(config, release_branch)

    if not config.dry_run:
        for stale in config.project_root.glob("release_notes_v*.md"):
            stale.unlink()

    print("\n" + "=" * 60)
    if config.dry_run:
        print("  DRY-RUN COMPLETE - No changes were made")
        print(f"  Review the notes draft: {notes_path}")
    else:
        print(f"  RELEASE v{new_version} COMPLETE!")
        print()
        print("  Verify at:")
        print(f"    - PyPI: https://pypi.org/project/{PACKAGE}/{new_version}/")
        print(f"    - GitHub: https://github.com/{REPO}/releases/tag/v{new_version}")
    print("=" * 60)


if __name__ == "__main__":
    main()
