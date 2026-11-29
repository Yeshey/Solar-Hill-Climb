#!/usr/bin/env python3
"""Locked CLI runner for the Home Solar + Battery Arbitrage benchmark.

Usage:
    python3 evaluator/run.py --split dev           # Worker development loop
    python3 evaluator/run.py --split all --json    # Workflow deterministic gate (dev + val)
    python3 evaluator/run.py --split vault --json  # Manual holdout audit (never shown to worker)
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from evaluator.data import generate_dataset, get_split
from evaluator.sim import evaluate_policy


def load_policy_decide(policy_path: Path):
    spec = importlib.util.spec_from_file_location("candidate_policy", policy_path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Could not load module from {policy_path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    decide = getattr(module, "decide", None)
    if not callable(decide):
        raise RuntimeError(f"{policy_path} must define a callable `decide(state)` function")
    return decide


def main() -> int:
    parser = argparse.ArgumentParser(description="Evaluate policy.py on Solar + Battery Arbitrage")
    parser.add_argument(
        "--split",
        choices=("dev", "val", "all", "vault"),
        default="dev",
        help="Dataset split to evaluate ('all' evaluates both dev and val)",
    )
    parser.add_argument(
        "--policy",
        type=Path,
        default=ROOT_DIR / "policy.py",
        help="Path to candidate policy.py",
    )
    parser.add_argument("--json", action="store_true", help="Output machine-readable JSON")
    args = parser.parse_args()

    try:
        decide = load_policy_decide(args.policy)
    except Exception as exc:
        payload = {"passed": False, "error": str(exc)}
        if args.json:
            print(json.dumps(payload, indent=2))
        else:
            print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    records = generate_dataset()
    requested = ("dev", "val") if args.split == "all" else (args.split,)
    results = {}
    all_passed = True

    for split_name in requested:
        res = evaluate_policy(decide, get_split(records, split_name), split_name)
        results[split_name] = res.to_dict()
        if not res.passed:
            all_passed = False

    if args.split == "all":
        output = {
            "passed": all_passed,
            "dev_score": results["dev"]["score"],
            "val_score": results["val"]["score"],
            "dev": results["dev"],
            "val": results["val"],
        }
    else:
        single = results[args.split]
        output = {
            "passed": all_passed,
            f"{args.split}_score": single["score"],
            args.split: single,
        }

    if args.json:
        print(json.dumps(output, indent=2))
    else:
        for split_name in requested:
            r = results[split_name]
            print(f"=== Split: {split_name} ({r['hours']}h) ===")
            print(f"  Passed:          {r['passed']}")
            print(f"  Score (EUR/yr):  {r['score']:.2f}")
            print(f"  Baseline cost:   EUR {r['baseline_annual_cost']:.2f}/yr")
            print(f"  Policy cost:     EUR {r['policy_annual_cost']:.2f}/yr")
            print(f"  Wear / Risk:     EUR {r['annual_wear_cost']:.2f} / EUR {r['annual_risk_penalty']:.2f}/yr")
            print(f"  Avg chg / dis:   EUR {r['avg_charge_price']:.4f} / EUR {r['avg_discharge_price']:.4f}/kWh")
            print(f"  Cycles / yr:     {r['cycles_per_year']:.1f}  (peak empty hrs: {r['peak_empty_hours']})")
            print(f"  Runtime:         {r['runtime_ms']:.1f} ms")
            print("  Diagnostics:")
            for clue in r["diagnostics"]:
                print(f"    - {clue}")
            if r["error"]:
                print(f"  Error:           {r['error']}")

    return 0 if all_passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
