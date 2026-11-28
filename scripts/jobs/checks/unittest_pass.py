#!/usr/bin/env python3
"""Pass if the tests are unchanged and `python3 -m unittest` passes.

usage: unittest_pass.py <fixture_dir>   (run with the workspace as cwd)
"""

import hashlib
import subprocess
import sys
from pathlib import Path


def digest(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


fixture = Path(sys.argv[1])
for orig in sorted((fixture / "tests").rglob("*.py")):
    rel = orig.relative_to(fixture)
    here = Path(rel)
    if not here.exists() or digest(here) != digest(orig):
        sys.exit(f"test file changed or missing: {rel}")
done = subprocess.run(
    [sys.executable, "-m", "unittest", "-q"],
    capture_output=True,
    text=True,
    timeout=50,
)
if done.returncode != 0:
    sys.exit("unittest failed:\n" + done.stderr[-1500:])
print("ok")
