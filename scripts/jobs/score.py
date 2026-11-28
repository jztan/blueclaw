#!/usr/bin/env python3
"""Score `blueclaw test` invocations of jobs.yaml from their artifacts.

usage: score.py [--label NAME=DIR ...] DIR [DIR ...]
Per job: passes/runs and per-run means of tool steps, prompt tokens (input
plus cache reads and writes, i.e. everything the model read), output tokens,
cache reads, masked characters and cost. Reads each run's result.json and
events.jsonl.
"""

import json
import sys
from pathlib import Path
from statistics import mean


def run_stats(run_dir: Path) -> dict:
    r = json.loads((run_dir / "result.json").read_text())
    s = {"passed": r["passed"], "steps": r["steps"], "cost": r.get("cost") or 0.0}
    s.update(prompt=0, output=0, cache_read=0, masked=0, calls=0)
    s["why"] = "; ".join(r["failures"]) or (r.get("error") or "")
    ev = run_dir / "events.jsonl"
    if ev.exists():
        for line in ev.read_text().splitlines():
            e = json.loads(line)
            if e["type"] == "model.after":
                s["calls"] += 1
                s["prompt"] += e["input_tokens"] + e["cache_read"] + e["cache_creation"]
                s["output"] += e["output_tokens"]
                s["cache_read"] += e["cache_read"]
            elif e["type"] == "context.mask":
                s["masked"] += e["masked_chars"]
    return s


def score(label: str, inv: Path) -> list[dict]:
    rows = []
    print(f"== {label}  ({inv.name})")
    for case_dir in sorted(inv.glob("case-*")):
        runs = [run_stats(p.parent) for p in sorted(case_dir.glob("run-*/result.json"))]
        if not runs:
            continue
        row = {"case": case_dir.name, "n": len(runs), "pass": sum(r["passed"] for r in runs)}
        for k in ("steps", "prompt", "output", "cache_read", "masked", "cost"):
            row[k] = mean(r[k] for r in runs)
        rows.append(row)
        print(
            f"{row['case']}  {row['pass']}/{row['n']}  steps {row['steps']:5.1f}"
            f"  prompt {row['prompt']:8.0f}  out {row['output']:6.0f}"
            f"  cache {row['cache_read']:8.0f}  masked {row['masked']:8.0f}"
            f"  ${row['cost']:.4f}"
        )
        for r in runs:
            if not r["passed"]:
                print(f"      fail: {r['why'][:170]}")
    return rows


if __name__ == "__main__":
    for arg in sys.argv[1:]:
        label, _, path = arg.rpartition("=")
        score(label or Path(path).name, Path(path))
