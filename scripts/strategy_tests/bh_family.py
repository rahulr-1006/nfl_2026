"""Benjamini-Hochberg over EVERY primary test this branch ran (q = 0.05).

Reads the session results file the card scripts wrote, so the family is the
record of what actually ran, not a list typed from memory. Controls (C-a,
C-b, C+) are calibration checks, not hypotheses, and are excluded.

    .venv/bin/python -m scripts.strategy_tests.bh_family
"""

from __future__ import annotations

import json

import numpy as np

from scripts.strategy_tests._common import RESULTS_JSON, record
from src.backtest.validation import benjamini_hochberg

# Bootstrap p of exactly 0 means "below 1 / N_BOOT"; report it as that bound.
P_FLOOR = 1 / 2000


def family() -> list[tuple[str, float]]:
    data = json.loads(RESULTS_JSON.read_text())
    tests = [("B1-slope", data["B1-slope"]["bh_p"]), ("C1", data["C1"]["bh_p"])]
    for name, res in data["A2_screen"].items():
        if isinstance(res, dict) and not res["is_control"]:
            tests.append((f"A2 {name}", res["bh_p"]))
    return [(n, max(float(p), P_FLOOR)) for n, p in tests]


def main() -> None:
    tests = family()
    keep = benjamini_hochberg([p for _, p in tests], q=0.05)
    m = len(tests)
    order = np.argsort([p for _, p in tests])
    print(f"BH family: m = {m}, q = 0.05\n")
    print("| rank | test | p | BH threshold | reject |")
    print("|---|---|---|---|---|")
    for rank, i in enumerate(order, start=1):
        name, p = tests[i]
        print(f"| {rank} | {name} | {p:.4f} | {rank / m * 0.05:.4f} | {'yes' if keep[i] else 'no'} |")
    record("BH_family", {"m": m, "tests": {n: {"p": p, "reject": bool(k)} for (n, p), k in zip(tests, keep, strict=True)}})


if __name__ == "__main__":
    main()
