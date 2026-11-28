#!/usr/bin/env python3
"""Pass if answer.txt holds the total errors along the log chain."""

import re
import sys
from pathlib import Path

expected = int((Path(__file__).parent / "chain_big_answer.txt").read_text())
try:
    text = Path("answer.txt").read_text()
except OSError as e:
    sys.exit(f"answer.txt missing: {e}")
nums = [int(n) for n in re.findall(r"-?\d+", text)]
if nums != [expected]:
    sys.exit(f"want exactly one number {expected}, got {nums[:5]}")
print("ok")
