#!/usr/bin/env python3
"""Score `blueclaw test` invocations of jobs.yaml from their artifacts.

usage: score.py [--label NAME=DIR ...] DIR [DIR ...]
Per job: passes/runs and per-run means of tool steps, prompt tokens (input
plus cache reads and writes, i.e. everything the model read), output tokens,
cache reads, masked characters and cost. Reads each run's result.json and
events.jsonl. A run that ended in an exception has no cost or steps in
result.json; those are rebuilt from events.jsonl (each model call priced with
the invocation's model) and the run is marked "recomputed".
"""

import json
import sys
from pathlib import Path
from statistics import mean

from blueclaw.models import calculate_cost


def run_stats(run_dir: Path, model_id: str) -> dict:
    r = json.loads((run_dir / "result.json").read_text())
    s = {"passed": r["passed"], "steps": r["steps"], "cost": r.get("cost")}
    s.update(prompt=0, output=0, cache_read=0, masked=0, calls=0)
    s["why"] = "; ".join(r["failures"]) or (r.get("error") or "")
    ev_cost, ev_steps = 0.0, 0
    ev = run_dir / "events.jsonl"
    if ev.exists():
        for line in ev.read_text().splitlines():
            e = json.loads(line)
            if e["type"] == "model.after":
                s["calls"] += 1
                s["prompt"] += e["input_tokens"] + e["cache_read"] + e["cache_creation"]
                s["output"] += e["output_tokens"]
                s["cache_read"] += e["cache_read"]
                ev_cost += (
                    calculate_cost(
                        model_id,
                        e["input_tokens"],
                        e["output_tokens"],
                        e["cache_read"],
                        e["cache_creation"],
                    )
                    or 0.0
                )
            elif e["type"] == "tool.after":
                ev_steps += 1
            elif e["type"] == "context.mask":
                s["masked"] += e["masked_chars"]
    # An exception leaves cost null and steps 0: counting that as $0 and
    # 0 steps understates exactly the runs that went worst.
    s["recomputed"] = s["cost"] is None
    if s["recomputed"]:
        s["cost"] = ev_cost
        s["steps"] = s["steps"] or ev_steps
    return s


def score(label: str, inv: Path) -> list[dict]:
    rows = []
    print(f"== {label}  ({inv.name})")
    model_id = json.loads((inv / "invocation.json").read_text())["model"]
    for case_dir in sorted(inv.glob("case-*")):
        runs = [
            run_stats(p.parent, model_id)
            for p in sorted(case_dir.glob("run-*/result.json"))
        ]
        if not runs:
            continue
        row = {
            "case": case_dir.name,
            "n": len(runs),
            "pass": sum(r["passed"] for r in runs),
        }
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
                note = " (cost and steps recomputed)" if r["recomputed"] else ""
                print(f"      fail{note}: {r['why'][:150]}")
    return rows


if __name__ == "__main__":
    for arg in sys.argv[1:]:
        label, _, path = arg.rpartition("=")
        score(label or Path(path).name, Path(path))
