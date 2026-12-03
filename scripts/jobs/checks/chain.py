#!/usr/bin/env python3
"""Pass if answer.txt holds the chain fragments in order."""

import sys
from pathlib import Path

expected = (Path(__file__).parent / "chain_answer.txt").read_text().split()
try:
    got = Path("answer.txt").read_text().split()
except OSError as e:
    sys.exit(f"answer.txt missing: {e}")
if got != expected:
    first = next((i for i, (a, b) in enumerate(zip(got, expected)) if a != b), None)
    sys.exit(
        f"wrong: {len(got)} fragments (want {len(expected)}), first diff at {first}"
    )
print("ok")
