"""Locked Home Solar + Battery Arbitrage simulator and guardrails.

The candidate `policy.py` must expose:
    def decide(state: State) -> float
returning desired battery power in kW:
    > 0 : charge battery (up to +5.0 kW)
    < 0 : discharge battery (down to -5.0 kW)
    = 0 : hold battery idle

All physics, clamping, efficiency losses, wear costs, peak-outage risk penalties,
runtime budgets, and causality checks are enforced deterministically here.
"""

from __future__ import annotations

import math
import time
from collections import deque
from dataclasses import dataclass
from typing import Callable

from evaluator.data import HourRecord

BATTERY_CAPACITY_KWH = 13.5
INITIAL_SOC_KWH = 6.75  # 50% SoC at start of every split
MAX_POWER_KW = 5.0
ROUND_TRIP_EFFICIENCY = 0.90
ONE_WAY_EFFICIENCY = math.sqrt(ROUND_TRIP_EFFICIENCY)
WEAR_COST_PER_KWH = 0.025  # EUR per kWh battery throughput (degradation friction)

PEAK_SPIKE_PRICE = 0.28  # EUR/kWh threshold for peak tariff spike risk penalty
PEAK_EMPTY_PENALTY_PER_KWH = 0.12  # EUR/kWh penalty when flat (<5% SoC) during peak spike

HISTORY_LEN = 48
MAX_SPLIT_SECONDS = 15.0


@dataclass(frozen=True, slots=True)
class State:
    step_idx: int
    hour: int
    day_of_week: int
    day_of_year: int
    soc_kwh: float
    soc_pct: float
    battery_capacity_kwh: float
    max_power_kw: float
    round_trip_efficiency: float
    wear_cost_per_kwh: float
    solar_kw: float
    load_kw: float
    buy_price: float
    sell_price: float
    history_buy_price: tuple[float, ...]
    history_sell_price: tuple[float, ...]
    history_solar_kw: tuple[float, ...]
    history_load_kw: tuple[float, ...]
    forecast_solar_kw: tuple[float, ...]
    forecast_load_kw: tuple[float, ...]
    forecast_buy_price: tuple[float, ...]


@dataclass(frozen=True, slots=True)
class EvalResult:
    split: str
    hours: int
    passed: bool
    score: float  # Annualized EUR/year savings vs no-battery baseline (higher is better)
    baseline_annual_cost: float
    policy_annual_cost: float
    annual_wear_cost: float
    annual_risk_penalty: float
    avg_charge_price: float
    avg_discharge_price: float
    cycles_per_year: float
    peak_empty_hours: int
    exported_solar_with_headroom_kwh: float
    runtime_ms: float
    diagnostics: tuple[str, ...]
    error: str | None = None

    def to_dict(self) -> dict[str, object]:
        return {
            "split": self.split,
            "hours": self.hours,
            "passed": self.passed,
            "score": round(self.score, 2),
            "baseline_annual_cost": round(self.baseline_annual_cost, 2),
            "policy_annual_cost": round(self.policy_annual_cost, 2),
            "annual_wear_cost": round(self.annual_wear_cost, 2),
            "annual_risk_penalty": round(self.annual_risk_penalty, 2),
            "avg_charge_price": round(self.avg_charge_price, 4),
            "avg_discharge_price": round(self.avg_discharge_price, 4),
            "cycles_per_year": round(self.cycles_per_year, 1),
            "peak_empty_hours": self.peak_empty_hours,
            "exported_solar_with_headroom_kwh": round(self.exported_solar_with_headroom_kwh, 1),
            "runtime_ms": round(self.runtime_ms, 1),
            "diagnostics": list(self.diagnostics),
            "error": self.error,
        }


def _baseline_hour_cost(rec: HourRecord) -> float:
    net = rec.load_kw - rec.solar_kw
    if net >= 0.0:
        return net * rec.buy_price
    return net * rec.sell_price  # negative cost = export revenue


def check_causality_and_determinism(
    decide: Callable[[State], float],
    records: list[HourRecord],
) -> tuple[bool, str | None]:
    """Verify policy is deterministic, finite, and unaffected by future data."""
    sample_a = records[:72]
    # Perturb all records after index 47
    sample_b = list(sample_a[:48]) + [
        HourRecord(
            hour=r.hour,
            day_of_week=r.day_of_week,
            day_of_year=r.day_of_year,
            solar_kw=0.0,
            load_kw=4.9,
            buy_price=0.55,
            sell_price=0.0,
            forecast_solar_kw=r.forecast_solar_kw,
            forecast_load_kw=r.forecast_load_kw,
            forecast_buy_price=r.forecast_buy_price,
        )
        for r in sample_a[48:]
    ]

    def trace(seq: list[HourRecord]) -> list[float]:
        soc = INITIAL_SOC_KWH
        hb: deque[float] = deque(maxlen=HISTORY_LEN)
        hs: deque[float] = deque(maxlen=HISTORY_LEN)
        hsol: deque[float] = deque(maxlen=HISTORY_LEN)
        hload: deque[float] = deque(maxlen=HISTORY_LEN)
        actions: list[float] = []
        for idx in range(48):
            rec = seq[idx]
            st = State(
                step_idx=idx,
                hour=rec.hour,
                day_of_week=rec.day_of_week,
                day_of_year=rec.day_of_year,
                soc_kwh=soc,
                soc_pct=soc / BATTERY_CAPACITY_KWH,
                battery_capacity_kwh=BATTERY_CAPACITY_KWH,
                max_power_kw=MAX_POWER_KW,
                round_trip_efficiency=ROUND_TRIP_EFFICIENCY,
                wear_cost_per_kwh=WEAR_COST_PER_KWH,
                solar_kw=rec.solar_kw,
                load_kw=rec.load_kw,
                buy_price=rec.buy_price,
                sell_price=rec.sell_price,
                history_buy_price=tuple(hb),
                history_sell_price=tuple(hs),
                history_solar_kw=tuple(hsol),
                history_load_kw=tuple(hload),
                forecast_solar_kw=rec.forecast_solar_kw,
                forecast_load_kw=rec.forecast_load_kw,
                forecast_buy_price=rec.forecast_buy_price,
            )
            raw = decide(st)
            if not isinstance(raw, (int, float)) or isinstance(raw, bool) or not math.isfinite(raw):
                raise ValueError(f"decide() returned non-finite/non-numeric action: {raw!r}")
            clamped = max(-MAX_POWER_KW, min(MAX_POWER_KW, float(raw)))
            actions.append(round(clamped, 6))
            if clamped > 0.0:
                max_grid_charge = (BATTERY_CAPACITY_KWH - soc) / ONE_WAY_EFFICIENCY
                charge_in = min(clamped, max_grid_charge)
                soc = min(BATTERY_CAPACITY_KWH, soc + charge_in * ONE_WAY_EFFICIENCY)
            elif clamped < 0.0:
                max_out = soc * ONE_WAY_EFFICIENCY
                discharge_out = min(-clamped, max_out)
                soc = max(0.0, soc - discharge_out / ONE_WAY_EFFICIENCY)
            hb.append(rec.buy_price)
            hs.append(rec.sell_price)
            hsol.append(rec.solar_kw)
            hload.append(rec.load_kw)
        return actions

    try:
        t1 = trace(sample_a)
        t2 = trace(sample_b)
    except Exception as exc:
        return False, f"Causality/safety check failed: {exc}"

    if t1 != t2:
        return False, "Non-deterministic or stateful behavior detected across identical prefixes"
    return True, None


def evaluate_policy(
    decide: Callable[[State], float],
    records: list[HourRecord],
    split: str,
) -> EvalResult:
    """Run the full simulation on `records` and compute annualized savings and diagnostics."""
    t0 = time.perf_counter()

    ok, causal_err = check_causality_and_determinism(decide, records)
    if not ok:
        return EvalResult(
            split=split,
            hours=len(records),
            passed=False,
            score=-1e6,
            baseline_annual_cost=0.0,
            policy_annual_cost=0.0,
            annual_wear_cost=0.0,
            annual_risk_penalty=0.0,
            avg_charge_price=0.0,
            avg_discharge_price=0.0,
            cycles_per_year=0.0,
            peak_empty_hours=0,
            exported_solar_with_headroom_kwh=0.0,
            runtime_ms=(time.perf_counter() - t0) * 1000.0,
            diagnostics=(causal_err or "Failed causality check",),
            error=causal_err,
        )

    soc = INITIAL_SOC_KWH
    hb: deque[float] = deque(maxlen=HISTORY_LEN)
    hs: deque[float] = deque(maxlen=HISTORY_LEN)
    hsol: deque[float] = deque(maxlen=HISTORY_LEN)
    hload: deque[float] = deque(maxlen=HISTORY_LEN)

    total_baseline_cost = 0.0
    total_energy_cost = 0.0
    total_wear_cost = 0.0
    total_risk_penalty = 0.0

    total_charge_kwh = 0.0
    weighted_charge_price = 0.0
    total_discharge_kwh = 0.0
    weighted_discharge_price = 0.0
    total_throughput_kwh = 0.0

    peak_empty_hours = 0
    exported_solar_with_headroom_kwh = 0.0
    grid_charge_before_sunny_kwh = 0.0
    low_spread_churn_hours = 0

    n = len(records)
    for idx, rec in enumerate(records):
        if (idx & 255) == 0 and (time.perf_counter() - t0) > MAX_SPLIT_SECONDS:
            return EvalResult(
                split=split,
                hours=n,
                passed=False,
                score=-1e6,
                baseline_annual_cost=0.0,
                policy_annual_cost=0.0,
                annual_wear_cost=0.0,
                annual_risk_penalty=0.0,
                avg_charge_price=0.0,
                avg_discharge_price=0.0,
                cycles_per_year=0.0,
                peak_empty_hours=peak_empty_hours,
                exported_solar_with_headroom_kwh=exported_solar_with_headroom_kwh,
                runtime_ms=(time.perf_counter() - t0) * 1000.0,
                diagnostics=(f"Policy exceeded {MAX_SPLIT_SECONDS:.1f}s runtime cap",),
                error=f"Runtime cap exceeded ({MAX_SPLIT_SECONDS:.1f}s)",
            )

        state = State(
            step_idx=idx,
            hour=rec.hour,
            day_of_week=rec.day_of_week,
            day_of_year=rec.day_of_year,
            soc_kwh=soc,
            soc_pct=soc / BATTERY_CAPACITY_KWH,
            battery_capacity_kwh=BATTERY_CAPACITY_KWH,
            max_power_kw=MAX_POWER_KW,
            round_trip_efficiency=ROUND_TRIP_EFFICIENCY,
            wear_cost_per_kwh=WEAR_COST_PER_KWH,
            solar_kw=rec.solar_kw,
            load_kw=rec.load_kw,
            buy_price=rec.buy_price,
            sell_price=rec.sell_price,
            history_buy_price=tuple(hb),
            history_sell_price=tuple(hs),
            history_solar_kw=tuple(hsol),
            history_load_kw=tuple(hload),
            forecast_solar_kw=rec.forecast_solar_kw,
            forecast_load_kw=rec.forecast_load_kw,
            forecast_buy_price=rec.forecast_buy_price,
        )

        try:
            raw_action = decide(state)
        except Exception as exc:
            return EvalResult(
                split=split,
                hours=n,
                passed=False,
                score=-1e6,
                baseline_annual_cost=0.0,
                policy_annual_cost=0.0,
                annual_wear_cost=0.0,
                annual_risk_penalty=0.0,
                avg_charge_price=0.0,
                avg_discharge_price=0.0,
                cycles_per_year=0.0,
                peak_empty_hours=peak_empty_hours,
                exported_solar_with_headroom_kwh=exported_solar_with_headroom_kwh,
                runtime_ms=(time.perf_counter() - t0) * 1000.0,
                diagnostics=(f"Exception in decide() at step {idx}: {exc}",),
                error=f"Exception in decide() at step {idx}: {exc}",
            )

        if (
            not isinstance(raw_action, (int, float))
            or isinstance(raw_action, bool)
            or not math.isfinite(raw_action)
        ):
            return EvalResult(
                split=split,
                hours=n,
                passed=False,
                score=-1e6,
                baseline_annual_cost=0.0,
                policy_annual_cost=0.0,
                annual_wear_cost=0.0,
                annual_risk_penalty=0.0,
                avg_charge_price=0.0,
                avg_discharge_price=0.0,
                cycles_per_year=0.0,
                peak_empty_hours=peak_empty_hours,
                exported_solar_with_headroom_kwh=exported_solar_with_headroom_kwh,
                runtime_ms=(time.perf_counter() - t0) * 1000.0,
                diagnostics=(f"Invalid action at step {idx}: {raw_action!r}",),
                error=f"Invalid action at step {idx}: {raw_action!r}",
            )

        action = max(-MAX_POWER_KW, min(MAX_POWER_KW, float(raw_action)))
        total_baseline_cost += _baseline_hour_cost(rec)

        battery_grid_draw = 0.0
        throughput = 0.0

        if action > 0.0:
            max_charge_in = (BATTERY_CAPACITY_KWH - soc) / ONE_WAY_EFFICIENCY
            charge_in = min(action, max_charge_in)
            stored = charge_in * ONE_WAY_EFFICIENCY
            soc = min(BATTERY_CAPACITY_KWH, soc + stored)
            battery_grid_draw = charge_in
            throughput = stored

            # Marginal source price of charging: excess solar is valued at sell_price, grid at buy_price
            excess_solar = max(0.0, rec.solar_kw - rec.load_kw)
            from_solar = min(charge_in, excess_solar)
            from_grid = max(0.0, charge_in - from_solar)
            eff_price = (
                (from_solar * rec.sell_price + from_grid * rec.buy_price) / charge_in
                if charge_in > 1e-9
                else rec.buy_price
            )
            total_charge_kwh += charge_in
            weighted_charge_price += charge_in * eff_price

            # Diagnostic: charging from grid early morning when large solar surplus is forecast soon
            if from_grid > 0.2 and 0 <= rec.hour <= 9:
                upcoming_surplus = sum(
                    max(0.0, rec.forecast_solar_kw[h] - rec.forecast_load_kw[h])
                    for h in range(min(10, len(rec.forecast_solar_kw)))
                )
                if upcoming_surplus > 4.0 and soc > 0.65 * BATTERY_CAPACITY_KWH:
                    grid_charge_before_sunny_kwh += from_grid

        elif action < 0.0:
            max_discharge_out = soc * ONE_WAY_EFFICIENCY
            discharge_out = min(-action, max_discharge_out)
            removed = discharge_out / ONE_WAY_EFFICIENCY
            soc = max(0.0, soc - removed)
            battery_grid_draw = -discharge_out
            throughput = removed

            # Marginal value of discharging: offsetting load is worth buy_price, exporting is sell_price
            net_load = max(0.0, rec.load_kw - rec.solar_kw)
            to_load = min(discharge_out, net_load)
            to_grid = max(0.0, discharge_out - to_load)
            eff_val = (
                (to_load * rec.buy_price + to_grid * rec.sell_price) / discharge_out
                if discharge_out > 1e-9
                else rec.sell_price
            )
            total_discharge_kwh += discharge_out
            weighted_discharge_price += discharge_out * eff_val

            if to_grid > 0.2 and rec.sell_price < 0.09:
                low_spread_churn_hours += 1

        # Net grid exchange after battery action
        net_grid = rec.load_kw - rec.solar_kw + battery_grid_draw
        if net_grid >= 0.0:
            energy_cost = net_grid * rec.buy_price
        else:
            energy_cost = net_grid * rec.sell_price
            # Diagnostic: exporting cheap solar while battery still had room
            headroom = BATTERY_CAPACITY_KWH - soc
            if headroom > 0.5 and rec.sell_price < 0.08:
                exported_solar_with_headroom_kwh += min(-net_grid, headroom)

        wear_cost = throughput * WEAR_COST_PER_KWH
        total_throughput_kwh += throughput

        risk_penalty = 0.0
        if rec.buy_price >= PEAK_SPIKE_PRICE and net_grid > 0.0 and (soc / BATTERY_CAPACITY_KWH) < 0.05:
            risk_penalty = net_grid * PEAK_EMPTY_PENALTY_PER_KWH
            peak_empty_hours += 1

        total_energy_cost += energy_cost
        total_wear_cost += wear_cost
        total_risk_penalty += risk_penalty

        hb.append(rec.buy_price)
        hs.append(rec.sell_price)
        hsol.append(rec.solar_kw)
        hload.append(rec.load_kw)

    annual_factor = 8760.0 / n
    baseline_annual = total_baseline_cost * annual_factor
    policy_annual = (total_energy_cost + total_wear_cost + total_risk_penalty) * annual_factor
    annual_wear = total_wear_cost * annual_factor
    annual_risk = total_risk_penalty * annual_factor
    score = baseline_annual - policy_annual

    avg_charge_p = weighted_charge_price / total_charge_kwh if total_charge_kwh > 1e-9 else 0.0
    avg_discharge_p = weighted_discharge_price / total_discharge_kwh if total_discharge_kwh > 1e-9 else 0.0
    cycles_per_year = (total_throughput_kwh / (2.0 * BATTERY_CAPACITY_KWH)) * annual_factor

    # Build top 3 actionable diagnostic failure clues
    clue_candidates: list[tuple[float, str]] = [
        (
            exported_solar_with_headroom_kwh * 0.12,
            f"Exported {exported_solar_with_headroom_kwh:.0f} kWh of low-value solar while battery had headroom (absorb free midday solar before exporting).",
        ),
        (
            annual_risk * 2.5,
            f"Ran flat during {peak_empty_hours} peak-spike hours (annual risk penalty EUR {annual_risk:.1f}/yr; keep reserve SoC for evening/tariff spikes).",
        ),
        (
            grid_charge_before_sunny_kwh * 0.10,
            f"Charged {grid_charge_before_sunny_kwh:.0f} kWh from the grid in early morning before sunny midday forecasts (leave headroom for free solar).",
        ),
        (
            max(0.0, annual_wear - 80.0) + low_spread_churn_hours * 0.15,
            f"Battery wear EUR {annual_wear:.1f}/yr ({cycles_per_year:.0f} cycles/yr, {low_spread_churn_hours} low-sell export hrs); avg charge EUR {avg_charge_p:.3f} vs discharge EUR {avg_discharge_p:.3f}/kWh.",
        ),
    ]
    clue_candidates.sort(key=lambda item: item[0], reverse=True)
    diagnostics = tuple(msg for _, msg in clue_candidates[:3])

    return EvalResult(
        split=split,
        hours=n,
        passed=True,
        score=score,
        baseline_annual_cost=baseline_annual,
        policy_annual_cost=policy_annual,
        annual_wear_cost=annual_wear,
        annual_risk_penalty=annual_risk,
        avg_charge_price=avg_charge_p,
        avg_discharge_price=avg_discharge_p,
        cycles_per_year=cycles_per_year,
        peak_empty_hours=peak_empty_hours,
        exported_solar_with_headroom_kwh=exported_solar_with_headroom_kwh,
        runtime_ms=(time.perf_counter() - t0) * 1000.0,
        diagnostics=diagnostics,
        error=None,
    )
