#!/usr/bin/env python3
"""Pass if report.json has the right revenue per region.

usage: report_json.py <sales.csv of the fixture>
"""

import csv
import json
import sys
from collections import defaultdict
from pathlib import Path

expected = defaultdict(float)
with open(sys.argv[1]) as f:
    for row in csv.DictReader(f):
        expected[row["region"].strip().capitalize()] += int(row["quantity"]) * float(
            row["unit_price"]
        )
expected = {k: round(v, 2) for k, v in expected.items()}

try:
    got = json.loads(Path("report.json").read_text())
except (OSError, ValueError) as e:
    sys.exit(f"report.json missing or not JSON: {e}")
if not isinstance(got, dict) or set(got) != set(expected):
    sys.exit(f"regions differ: got {sorted(got) if isinstance(got, dict) else got}")
bad = {k: (got[k], v) for k, v in expected.items() if abs(float(got[k]) - v) > 0.011}
if bad:
    sys.exit(f"wrong totals (got, expected): {bad}")
print("ok")
