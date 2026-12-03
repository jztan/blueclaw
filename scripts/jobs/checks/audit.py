#!/usr/bin/env python3
"""Pass if audit.txt lists the port conflicts and debug services exactly."""

import sys
from pathlib import Path


def parse(text: str) -> dict[str, set[str]]:
    out = {}
    for line in text.splitlines():
        if ":" in line:
            key, _, vals = line.partition(":")
            out[key.strip().lower()] = {v.strip() for v in vals.split(",") if v.strip()}
    return out


expected = parse((Path(__file__).parent / "audit_answer.txt").read_text())
try:
    got = parse(Path("audit.txt").read_text())
except OSError as e:
    sys.exit(f"audit.txt missing: {e}")
problems = []
for k, v in expected.items():
    have = got.get(k, set())
    if got.get(k) != v:
        problems.append(f"{k}: missing {sorted(v - have)}, extra {sorted(have - v)}")
if problems:
    sys.exit("; ".join(problems))
print("ok")
