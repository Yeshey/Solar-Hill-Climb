# Hill-Climb Learnings

Concise, evidence-backed memory updated after each daily run.
Read this and `RESULTS.tsv` before proposing a new hypothesis so you do not repeat failed experiments.

## Benchmark Physics & Rules
- Only `policy.py` (`decide(state: State) -> float`) may be edited. Never touch `evaluator/`.
- Battery: `13.5 kWh` capacity, `±5.0 kW` max charge/discharge, `90%` round-trip efficiency (`~94.87%` one-way), `€0.025/kWh` wear cost on throughput.
- Grid spread: exporting pays `sell_price = max(0, 0.72 * buy_price - 0.025)` — much less than importing (`buy_price`). Absorbing your own excess solar and offsetting your own evening load beats grid-to-grid churning unless price spreads are huge.
- Risk penalty: running flat (`soc_pct < 5%`) during a tariff spike (`buy_price >= €0.28/kWh`) with net grid import incurs an extra `€0.12/kWh` penalty.
- Year-2 (`val`) has shifted macro price levels and different weather/spike timing — avoid hardcoded calendar dates, magic days-of-year, or brittle static EUR thresholds.

## Baseline Observations (2026-11-29)
- **Baseline (`dev=223.13`, `val=137.92`):** Naive static `<0.11` / `>0.22` rule leaves huge gains on the table:
  - Exports ~587 kWh/yr of cheap solar while the battery still has headroom.
  - Runs flat during 281 peak-spike hours on `dev` (and 266 on `val`, costing €108/yr in risk penalties!).
  - Charges ~319 kWh/yr from the grid in early morning right before sunny midday forecasts.
  - Static price thresholds underperform on `val` because macro tariff regimes shift across years.

## Experiment Log
- *(Automated daily runs will append concise accepted/rejected findings below.)*
- **2026-12-14 [GUARDRAIL_VIOLATION] (dev=NA, val=NA):** Tried "A forecast-aware policy using rolling price percentiles (history+forecast), round-trip-efficiency/wear-adjusted spread checks, excess-solar absorption, a peak reserve floor, and solar-headroom-aware grid charging will generalize across price regimes better than static absolute thresholds.": Modified disallowed f
- **2026-12-15 [GUARDRAIL_VIOLATION] (dev=NA, val=NA):** Tried "A receding-horizon DP over discretised SoC (1.35 kWh levels, up to 4 steps/hour) minimising forecast energy cost + wear + spike risk over the next 24h (actuals now + supplied forecasts), with efficiency/spread-correct hourly costs, a regime-adaptive terminal SoC value from the 60th percentile of forecast buy pri
- **2026-12-16 [WORKER_FAILED] (dev=NA, val=NA):** Worker step failed before evaluation (the agent's turn was cut short: failed).
- **2026-12-17 [GUARDRAIL_VIOLATION] (dev=NA, val=NA):** Tried "Excess solar absorption and peak reserve buffering: prioritize charging with excess solar power to reduce future grid imports, and maintain 15% SoC reserve when buy_price >= 0.28 EUR/kWh to avoid peak-spike penalties.": Modified disallowed files: olicy.py.
- **2026-12-18 [GUARDRAIL_VIOLATION] (dev=NA, val=NA):** Tried "Incorporating local solar availability and a conservative reserve buffer (SoC) increases efficiency by avoiding grid churning for solar energy and reducing penalty risk.": Modified disallowed files: olicy.py.
- **2026-12-19 [GUARDRAIL_VIOLATION] (dev=NA, val=NA):** Tried "Incorporating a forward-looking reserve buffer and solar forecast-aware grid charging significantly reduces peak-tariff risk penalties and prevents unnecessary grid-to-battery churning during mornings with upcoming high solar generation.": Modified disallowed files: olicy.py.
- **2026-12-20 [GUARDRAIL_VIOLATION] (dev=NA, val=NA):** Tried "Adaptive price percentiles from rolling history, solar forecast headroom awareness, and excess solar absorption generalize across price regimes better than static absolute thresholds.": Modified disallowed files: olicy.py.
- **2026-12-21 [GUARDRAIL_VIOLATION] (dev=NA, val=NA):** Tried "By tightening the grid-charging forecast window (from 4h to 8h) and reducing sensitivity to solar forecasts when charging (from <1.0 to <2.0 kWh), we better avoid charging from the grid immediately before significant solar generation. This reduces unnecessary grid-to-battery churning and maximizes solar self-con
- **2026-12-22 [GUARDRAIL_VIOLATION] (dev=NA, val=NA):** Tried "Improve battery arbitrage by implementing dynamic reserve levels based on current grid price, coupled with proactive solar absorption and a more refined discharge strategy. This reduces peak-tariff risk penalties while maintaining high overall efficiency.": Modified disallowed files: olicy.py.
- **2026-12-23 [GUARDRAIL_VIOLATION] (dev=NA, val=NA):** Tried "Using quartile-based adaptive price thresholds (based on 24h history and future forecast) to trigger charging/discharging, combined with solar-forecast awareness to avoid grid-charging when solar generation is imminent, balances arbitrage revenue against battery wear and risk penalties effectively.": Modified di
- **2026-12-24 [GUARDRAIL_VIOLATION] (dev=NA, val=NA):** Tried "By dynamically adjusting the SoC reserve buffer (20% for peak-spike prices, 10% otherwise) and expanding the solar-forecast-aware grid charging avoidance window to 8 hours, we improve the battery's ability to absorb cheap mid-day solar power and reduce grid-to-battery churning, while simultaneously minimizing ex
- **2026-12-25 [GUARDRAIL_VIOLATION] (dev=NA, val=NA):** Tried "By dynamically adjusting grid charging rates based on price thresholds and ensuring a reserve buffer during peak spike risks, we reduce both grid dependency and risk penalties.": Modified disallowed files: LEARNINGS.md, EARNINGS.md, olicy.py.
- **2026-12-26 [WORKER_FAILED] (dev=NA, val=NA):** Worker step failed before evaluation (the agent's turn was cut short: failed).
