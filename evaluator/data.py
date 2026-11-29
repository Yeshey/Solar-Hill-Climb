"""Deterministic 2-year Iberian/OMIE-style hourly dataset generator.

Generates 24 months (17,520 hours) of realistic solar PV output, household
electricity demand, retail buy/sell electricity prices (with bid-ask spread,
duck curve, weekend effects, seasonal regimes, and tariff spikes), and
realistically noisy 24-hour forecasts.

Splits (strictly chronological walk-forward, zero overlap):
  - dev:   hours [0, 8760)       — 12 months (365 days)
  - val:   hours [8760, 13140)   —  6 months (182.5 days), unseen promotion gate
  - vault: hours [13140, 17520)  —  6 months (182.5 days), hidden final holdout
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass

TOTAL_HOURS = 17520  # 2 full years (730 days)
FORECAST_HORIZON = 24
EXTRA_TAIL_HOURS = FORECAST_HORIZON + 24

SPLITS: dict[str, tuple[int, int]] = {
    "dev": (0, 8760),
    "val": (8760, 13140),
    "vault": (13140, 17520),
}


@dataclass(frozen=True, slots=True)
class HourRecord:
    hour: int
    day_of_week: int
    day_of_year: int
    solar_kw: float
    load_kw: float
    buy_price: float
    sell_price: float
    forecast_solar_kw: tuple[float, ...]
    forecast_load_kw: tuple[float, ...]
    forecast_buy_price: tuple[float, ...]


def _clamp(value: float, lo: float, hi: float) -> float:
    return lo if value < lo else (hi if value > hi else value)


def generate_dataset(seed: int = 20261129) -> list[HourRecord]:
    """Generate the full 2-year deterministic hourly series plus 24h noisy forecasts."""
    rng = random.Random(seed)
    n = TOTAL_HOURS + EXTRA_TAIL_HOURS

    hours = [0] * n
    dows = [0] * n
    doys = [0] * n
    solar = [0.0] * n
    load = [0.0] * n
    buy_price = [0.0] * n
    sell_price = [0.0] * n

    # AR(1) macro factors so weather & gas/wind price regimes persist across days/weeks
    cloud_state = 0.25
    gas_regime = 0.0
    wind_factor = 0.0
    temp_anomaly = 0.0

    for t in range(n):
        day = t // 24
        hour = t % 24
        dow = day % 7  # 0=Mon .. 6=Sun
        doy = day % 365
        year_idx = day // 365  # 0 for dev, 1 for val/vault
        is_weekend = dow >= 5

        hours[t] = hour
        dows[t] = dow
        doys[t] = doy

        # Seasonal angle: peak summer around day 172 (late June)
        season = math.cos(2.0 * math.pi * (doy - 172) / 365.0)  # +1 summer, -1 winter

        # Update slow weather/market states
        cloud_state = _clamp(
            0.94 * cloud_state + 0.06 * (0.28 - 0.14 * season) + rng.gauss(0.0, 0.06),
            0.0,
            0.92,
        )
        gas_regime = _clamp(
            0.992 * gas_regime + rng.gauss(0.0, 0.012),
            -0.055,
            0.095,
        )
        wind_factor = _clamp(
            0.96 * wind_factor + rng.gauss(0.0, 0.03),
            -0.06,
            0.06,
        )
        temp_anomaly = _clamp(
            0.97 * temp_anomaly + rng.gauss(0.0, 0.12),
            -1.5,
            1.5,
        )

        # Shift macro price baseline slightly in year 2 so static thresholds degrade
        # while adaptive rolling-percentile / forecast-based policies generalize.
        regime_shift = 0.0 if year_idx == 0 else (0.022 if doy < 182 else -0.015)

        # --- 1. Solar PV generation (6 kWp rooftop array, Iberian profile) ---
        sunrise = 6.8 - 1.3 * season  # ~5.5h summer, ~8.1h winter
        sunset = 19.2 + 1.3 * season  # ~20.5h summer, ~17.9h winter
        if sunrise < hour + 0.5 < sunset:
            day_frac = (hour + 0.5 - sunrise) / (sunset - sunrise)
            clear_sky = (4.2 + 1.65 * season) * (math.sin(math.pi * day_frac) ** 1.35)
            # Passing cloud burst
            cloud_burst = 0.72 if rng.random() < (0.08 + 0.18 * cloud_state) else 1.0
            cloud_attenuation = (1.0 - 0.72 * cloud_state) * cloud_burst
            s_kw = max(0.0, clear_sky * cloud_attenuation + rng.gauss(0.0, 0.08))
        else:
            s_kw = 0.0
        solar[t] = round(_clamp(s_kw, 0.0, 6.2), 4)

        # --- 2. Household electrical load (kW) ---
        base_load = 0.42 + 0.08 * abs(season)
        morning_peak = (0.95 if not is_weekend else 0.55) * math.exp(
            -((hour - (8.0 if not is_weekend else 9.5)) ** 2) / 3.2
        )
        evening_peak = (1.85 if not is_weekend else 1.55) * math.exp(
            -((hour - 20.0) ** 2) / 5.5
        )
        midday_bump = (0.45 if is_weekend else 0.18) * math.exp(-((hour - 13.5) ** 2) / 4.0)
        # Heating in winter evenings, AC in summer afternoons
        winter_heat = max(0.0, -season) * (0.65 + 0.20 * max(0.0, -temp_anomaly)) * math.exp(
            -((hour - 20.5) ** 2) / 14.0
        )
        summer_ac = max(0.0, season) * (0.75 + 0.25 * max(0.0, temp_anomaly)) * math.exp(
            -((hour - 16.0) ** 2) / 12.0
        )
        appliance_spike = rng.uniform(0.9, 1.9) if (7 <= hour <= 22 and rng.random() < 0.055) else 0.0
        l_kw = (
            base_load
            + morning_peak
            + evening_peak
            + midday_bump
            + winter_heat
            + summer_ac
            + appliance_spike
            + rng.gauss(0.0, 0.09)
        )
        load[t] = round(_clamp(l_kw, 0.25, 5.2), 4)

        # --- 3. Iberian/OMIE-style retail buy & sell prices (EUR/kWh) ---
        # Base wholesale + network tariff with duck curve:
        #   - Overnight valley (02:00-06:00)
        #   - Midday solar trough (11:00-16:00, deepest on sunny spring/summer days)
        #   - Steep evening peak (19:00-22:00)
        base_tariff = 0.145 + gas_regime - wind_factor + regime_shift
        if is_weekend:
            base_tariff -= 0.018

        overnight_dip = -0.042 * math.exp(-((hour - 3.5) ** 2) / 6.0)
        morning_ramp = (0.032 if not is_weekend else 0.010) * math.exp(-((hour - 8.5) ** 2) / 3.5)

        # Solar cannibalization depresses midday prices when regional solar is strong
        regional_solar_depress = -(0.068 + 0.045 * max(0.0, season)) * (
            1.0 - 0.55 * cloud_state
        ) * math.exp(-((hour - 13.5) ** 2) / 6.5)

        # Evening peak tariff (P1 punta + sunset ramp)
        evening_ramp = (0.115 if not is_weekend else 0.065) * math.exp(-((hour - 20.2) ** 2) / 4.2)
        if season < -0.2:
            evening_ramp *= 1.18  # Winter peak demand premium

        # Rare high-price scarcity spikes (cold snaps / wind lulls / heatwaves)
        spike = 0.0
        if (18 <= hour <= 22 or 8 <= hour <= 10) and rng.random() < (0.028 if not is_weekend else 0.010):
            spike = rng.uniform(0.11, 0.26)

        bp = (
            base_tariff
            + overnight_dip
            + morning_ramp
            + regional_solar_depress
            + evening_ramp
            + spike
            + rng.gauss(0.0, 0.010)
        )
        # Allow slight negative/zero midday wholesale prices (floor at -0.01 EUR/kWh)
        bp = round(_clamp(bp, -0.01, 0.58), 5)

        # Feed-in export price has a realistic bid-ask spread / network fee wedge
        sp = round(max(0.0, bp * 0.72 - 0.025), 5)

        buy_price[t] = bp
        sell_price[t] = sp

    # --- 4. Generate noisy 24h forecasts (error increases with lead time) ---
    f_rng = random.Random(seed ^ 0x5A5A5A5A)
    records: list[HourRecord] = []
    for t in range(TOTAL_HOURS):
        f_solar: list[float] = []
        f_load: list[float] = []
        f_price: list[float] = []

        # Correlated day-ahead bias (e.g., missed weather front or mispriced evening peak)
        solar_bias = f_rng.gauss(0.0, 0.14)
        price_bias = f_rng.gauss(0.0, 0.012)
        load_bias = f_rng.gauss(0.0, 0.10)

        for lead in range(1, FORECAST_HORIZON + 1):
            idx = t + lead
            horizon_scale = math.sqrt(lead / 6.0)

            # Solar forecast is exact zero at night, noisy during daylight
            true_s = solar[idx]
            if true_s <= 0.01:
                fs = 0.0
            else:
                fs = _clamp(
                    true_s * (1.0 + solar_bias * 0.5 + f_rng.gauss(0.0, 0.11 * horizon_scale))
                    + f_rng.gauss(0.0, 0.08 * horizon_scale),
                    0.0,
                    6.2,
                )

            fl = _clamp(
                load[idx] + load_bias * 0.6 + f_rng.gauss(0.0, 0.14 * horizon_scale),
                0.25,
                5.2,
            )

            # Price forecasts smooth out sudden scarcity spikes (realistic!)
            true_bp = buy_price[idx]
            if true_bp > 0.32 and lead > 3:
                # Spikes are only partially foreseen in advance
                foreseen = 0.24 + 0.45 * (true_bp - 0.24)
            else:
                foreseen = true_bp
            fp = _clamp(
                foreseen + price_bias * 0.6 + f_rng.gauss(0.0, 0.014 * horizon_scale),
                -0.01,
                0.58,
            )

            f_solar.append(round(fs, 4))
            f_load.append(round(fl, 4))
            f_price.append(round(fp, 5))

        records.append(
            HourRecord(
                hour=hours[t],
                day_of_week=dows[t],
                day_of_year=doys[t],
                solar_kw=solar[t],
                load_kw=load[t],
                buy_price=buy_price[t],
                sell_price=sell_price[t],
                forecast_solar_kw=tuple(f_solar),
                forecast_load_kw=tuple(f_load),
                forecast_buy_price=tuple(f_price),
            )
        )

    return records


def get_split(records: list[HourRecord], split: str) -> list[HourRecord]:
    if split not in SPLITS:
        raise ValueError(f"Unknown split {split!r}; expected one of {tuple(SPLITS)}")
    start, end = SPLITS[split]
    return records[start:end]
