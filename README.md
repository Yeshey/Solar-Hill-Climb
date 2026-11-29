# Solar + Battery Arbitrage Daily Hill-Climb

A deterministic, multi-plateau benchmark for testing **T3 Code Durable Workflows** (`~/.t3/workflows/daily-hill-climb.ts`) with cross-model verification.

## Structure

```text
.
├── evaluator/          # LOCKED — verified by git diff + SHA-256 manifest in the workflow
│   ├── data.py         # Deterministic 2-year Iberian/OMIE-style hourly solar/load/price data
│   ├── sim.py          # Physics, 90% RTE, wear cost, bid-ask spread, peak-outage penalty, causality guard
│   └── run.py          # CLI evaluator (--split dev | val | all | vault [--json])
├── policy.py           # ONLY file the daily worker agent is allowed to edit
├── RESULTS.tsv         # Append-only daily climb scoreboard (dev + val)
└── LEARNINGS.md        # Compact cross-day memory of what worked and what failed
```

## Quick Commands

```bash
# Worker development evaluation (dev split only, ~80 ms)
python3 evaluator/run.py --split dev

# Full promotion gate evaluation (dev + unseen val split, JSON)
python3 evaluator/run.py --split all --json

# Manual holdout vault audit (never shown to the automated loop)
python3 evaluator/run.py --split vault
```

## Automated Daily Loop (`~/.t3/workflows/daily-hill-climb.ts`)

1. **`prepare` (deterministic TS):** Resets working tree to clean `main`, verifies `evaluator/` SHA-256 hashes, reads current best `dev`/`val` scores from `RESULTS.tsv`, creates an isolated attempt branch.
2. **`propose` (`pi` / `omniroute/auto/best-free`):** Reads `RESULTS.tsv`, `LEARNINGS.md`, and `policy.py`, implements ONE focused improvement to `policy.py`, and tests against `dev`.
3. **`evaluate` (deterministic TS + Python):** Asserts zero changes outside `policy.py`, re-verifies locked `evaluator/` SHA-256 hashes, runs `evaluator/run.py --split all --json`, and gates on `passed && dev_score > best_dev && val_score >= best_val`.
4. **`audit` (fresh cross-provider agent — only if step 3 improved):** Reviews `git diff main -- policy.py` and metrics for overfitting, look-ahead bias, magic-date memorization, or reward hacking; returns `PASS` or `REJECT`.
5. **`finalize` (deterministic TS):** Re-verifies `policy.py` hash; if `PASS`, commits the new `policy.py` + `RESULTS.tsv` + `LEARNINGS.md` to `main`; otherwise reverts `policy.py` and records the rejected attempt + lesson.
