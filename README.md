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

Everything is already installed and pre-configured:
- **Workflow file:** `~/.t3/workflows/daily-hill-climb.ts` (`solar-daily-hill-climb@1`, trigger `every("1 day")`, `concurrency: 1`)
- **Worker model:** Pi coding agent (`instanceId: "pi"`) with OmniRoute `omniroute/auto/best-free`
- **Auditor model:** OpenCode (`instanceId: "opencode"`) with `opencode/deepseek-v4.1-flash-free` (change `AUDITOR_MODEL` at the top of `~/.t3/workflows/daily-hill-climb.ts` to use another model)
- **Official `t3-workflows` skill:** installed in `.agents/skills/t3-workflows/SKILL.md`, `~/.agents/skills/t3-workflows/SKILL.md`, and `~/.pi/agent/skills/t3-workflows/SKILL.md`
- **NixOS service (`~/.setup/modules/services/hosting/t3code [N]/t3code.nix`):** `python3` is already added to `t3code`'s `PATH`, telemetry is disabled (`DO_NOT_TRACK=1`, `T3CODE_OTEL_SDK_DISABLED=true`), and `.t3` is persisted in `impermanence.nix`.

### Step-by-step pipeline
1. **`prepare` (deterministic TS):** Resets working tree to clean `main`, fast-forward syncs from `origin/main` (best-effort), verifies `evaluator/` SHA-256 hashes, reads current best `dev`/`val` scores from `RESULTS.tsv`, and creates an isolated attempt branch.
2. **`propose` (`pi` / `omniroute/auto/best-free`):** Reads `RESULTS.tsv`, `LEARNINGS.md`, and `policy.py`, implements ONE focused improvement to `policy.py`, and tests against `dev`.
3. **`evaluate` (deterministic TS + Python):** Asserts zero changes outside `policy.py`, re-verifies locked `evaluator/` SHA-256 hashes, runs `evaluator/run.py --split all --json`, and gates on `passed && dev_score > best_dev + 0.05 && val_score >= best_val`.
4. **`audit` (fresh cross-provider agent — only if step 3 improved):** Reviews `git diff main -- policy.py` and metrics for overfitting, look-ahead bias, magic-date memorization, or reward hacking; returns `PASS` or `REJECT`.
5. **`finalize` (deterministic TS):** Re-verifies `policy.py` hash; if `PASS`, commits the new `policy.py` + `RESULTS.tsv` + `LEARNINGS.md` to `main` and pushes `origin/main`; otherwise reverts `policy.py`, records the rejected attempt + lesson, and pushes `origin/main`.

---

## How to Activate Once `t3code >= 0.1.12` Lands in `nixpkgs-unstable`

Durable Workflows were introduced in T3 Code `v0.1.12` (tracked in [NixOS/nixpkgs#589125](https://github.com/NixOS/nixpkgs/pull/589125) for `0.1.8 -> 0.1.13`). Once that PR is merged and reaches `nixos-unstable`:

### 1. Update `nixpkgs-unstable` and switch NixOS
```bash
cd ~/.setup
nix flake update nixpkgs-unstable
update
# (equivalent to: sudo nh os switch --bypass-root-check /home/yeshey/.setup -- --max-jobs 2 --cores 5)
```

### 2. Confirm `t3code` has workflow support
```bash
t3 --version          # should show >= v0.1.12 (e.g. v0.1.13)
t3 workflow --help    # should list start, list, show, resume, cancel, etc.
```

### 3. Enable Workflows in T3 Code
Open T3 Code (web/desktop) → **Settings → Labs → Workflows** and toggle it **on**.

Once enabled, the server automatically watches `~/.t3/workflows/` and registers `solar-daily-hill-climb@1` with no restart needed. The first automatic run fires 24 hours after loading (`every("1 day")`).

### 4. (Optional) Trigger Day 1 immediately & inspect runs
```bash
# Start a run right away instead of waiting 24h
t3 workflow start solar-daily-hill-climb \
  --input "{\"scheduledAt\":\"$(date -u +%Y-%m-%dT%H:%M:%SZ)\"}" \
  --key "day-1-$(date -u +%Y%m%d)"

# Monitor runs
t3 workflow list
t3 workflow show <run-id>

# Resume a paused run after inspecting why it paused
t3 workflow resume <run-id>

# Periodically check unseen holdout generalization (never shown to the agent)
python3 /home/yeshey/Documents/HillClimbSolarPanelst3CodeTestProject/evaluator/run.py --split vault
```
