#!/usr/bin/env python3
"""Score a `blueclaw test` invocation of jobs.yaml from its artifacts.

usage: score.py <artifacts dir> [<artifacts dir> ...]
Prints, per job: passes/runs, and mean steps, tokens and cost per run.
"""

import json
import sys
from pathlib import Path
from statistics import mean


def score(inv: Path) -> None:
    meta = json.loads((inv / "invocation.json").read_text())
    print(f"== {inv.name}  config={meta.get('config', {}).get('context', '')}")
    for case_dir in sorted(inv.glob("case-*")):
        runs = [json.loads(p.read_text()) for p in sorted(case_dir.glob("run-*/result.json"))]
        if not runs:
            continue
        ok = sum(r["passed"] for r in runs)
        steps = mean(r["steps"] for r in runs)
        toks = [r["tokens"] for r in runs if r.get("tokens") is not None]
        costs = [r["cost"] for r in runs if r.get("cost") is not None]
        print(
            f"{case_dir.name}  {ok}/{len(runs)} pass  steps {steps:5.1f}"
            f"  tokens {mean(toks) if toks else 0:9.0f}"
            f"  cost ${mean(costs) if costs else 0:.4f}  | {runs[0]['goal'][:50]}"
        )
        for r in runs:
            if not r["passed"]:
                why = "; ".join(r["failures"]) or r.get("error") or ""
                print(f"      fail: {why[:160]}")


for arg in sys.argv[1:]:
    score(Path(arg))
