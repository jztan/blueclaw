#!/usr/bin/env python3
"""Regenerate the generated job fixtures (deterministic, seed 7).

Writes fixtures/data-report/sales.csv and fixtures/chain-long/hunt/, plus the
chain answer in checks/chain_answer.txt (outside the agent's workspace).
"""

import csv
import random
import shutil
import string
from pathlib import Path

HERE = Path(__file__).resolve().parent
rng = random.Random(7)


def sales() -> None:
    out = HERE / "fixtures" / "data-report"
    out.mkdir(parents=True, exist_ok=True)
    regions = ["North", "South", "East", "West", "Central"]
    products = ["widget", "gadget", "doohickey", "sprocket", "gizmo"]
    with open(out / "sales.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["order_id", "date", "region", "product", "quantity", "unit_price"])
        for i in range(1, 301):
            region = rng.choice(regions)
            if i % 37 == 0:
                region = region.lower()  # a few lower-case region names
            w.writerow(
                [
                    f"A{i:04d}",
                    f"2026-{rng.randint(1, 10):02d}-{rng.randint(1, 28):02d}",
                    region,
                    rng.choice(products),
                    rng.randint(1, 12),
                    f"{rng.randint(150, 9999) / 100:.2f}",
                ]
            )


def chain() -> None:
    hunt = HERE / "fixtures" / "chain-stepwise" / "hunt"
    if hunt.exists():
        shutil.rmtree(hunt)
    hunt.mkdir(parents=True)
    words = [
        "amber", "basil", "cedar", "delta", "ember", "fjord", "garnet", "harbor",
        "indigo", "juniper", "kelp", "lumen", "maple", "nectar", "onyx", "pepper",
        "quartz", "raven", "saffron", "tundra", "umber", "violet", "willow", "zephyr",
    ]
    names = set()
    while len(names) < 150:
        names.add("".join(rng.choices(string.ascii_lowercase + string.digits, k=6)))
    names = sorted(names)
    rng.shuffle(names)
    chain_names, decoys = names[:15], names[15:]
    answer = []
    for i, name in enumerate(chain_names):
        frag = rng.choice(words)
        answer.append(frag)
        nxt = chain_names[i + 1] + ".txt" if i + 1 < len(chain_names) else "END"
        (hunt / f"{name}.txt").write_text(f"fragment: {frag}\nnext: {nxt}\n")
    for name in decoys:
        nxt = rng.choice(decoys) + ".txt"
        (hunt / f"{name}.txt").write_text(
            f"fragment: {rng.choice(words)}\nnext: {nxt}\n"
        )
    (hunt.parent / "start.txt").write_text(
        f"The chain starts at hunt/{chain_names[0]}.txt\n"
    )
    (HERE / "checks" / "chain_answer.txt").write_text(" ".join(answer) + "\n")


def audit() -> None:
    root = HERE / "fixtures" / "audit-stepwise" / "services"
    if root.exists():
        shutil.rmtree(root)
    root.mkdir(parents=True)
    names = [
        "auth", "billing", "catalog", "checkout", "email", "events", "gateway",
        "images", "inventory", "ledger", "metrics", "notify", "orders", "payments",
        "profile", "search", "sessions", "shipping", "tax", "uploads",
    ]
    ports = {n: 8000 + i for i, n in enumerate(names)}
    for a, b in (("catalog", "search"), ("ledger", "tax"), ("images", "uploads")):
        ports[b] = ports[a]
    debug = {n for n in names if rng.random() < 0.3}
    for n in names:
        (root / f"{n}.ini").write_text(
            f"[service]\nname = {n}\nport = {ports[n]}\n"
            f"debug = {'true' if n in debug else 'false'}\n"
            f"owner = team-{rng.choice(['red', 'blue', 'green'])}\n"
        )
    by_port: dict[int, list[str]] = {}
    for n, p in ports.items():
        by_port.setdefault(p, []).append(n)
    conflicts = sorted(n for group in by_port.values() if len(group) > 1 for n in group)
    (HERE / "checks" / "audit_answer.txt").write_text(
        "conflicts: " + ", ".join(conflicts) + "\n"
        "debug: " + ", ".join(sorted(debug)) + "\n"
    )


if __name__ == "__main__":
    sales()
    chain()
    audit()
