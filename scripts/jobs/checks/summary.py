#!/usr/bin/env python3
"""Pass if summary.md is a one-page sourced summary about observation masking."""

import re
import sys
from pathlib import Path

try:
    text = Path("summary.md").read_text()
except OSError as e:
    sys.exit(f"summary.md missing: {e}")
words = len(re.findall(r"\b\w+\b", re.sub(r"https?://\S+", "", text)))
urls = set(re.findall(r"https?://[^\s)\]>]+", text))
problems = []
if not 200 <= words <= 600:
    problems.append(f"{words} words (want 200-600)")
if len(urls) < 3:
    problems.append(f"{len(urls)} distinct URLs (want 3+)")
low = text.lower()
for term in ("mask", "summar"):
    if term not in low:
        problems.append(f"does not mention {term!r}")
if problems:
    sys.exit("; ".join(problems))
print("ok")
