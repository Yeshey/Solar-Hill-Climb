"""Candidate battery arbitrage policy.

ONLY this file may be modified during hill-climb iterations.

Contract:
    def decide(state: State) -> float
        Return desired battery power in kW:
          +kW = charge battery (clamped by simulator to [0, +5.0] kW)
          -kW = discharge battery (clamped by simulator to [-5.0, 0] kW)
           0  = hold battery idle
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from evaluator.sim import State


def decide(state: State) -> float:
    """Day-0 baseline: naive static price threshold rule."""
    # Charge at fixed rate when grid price looks cheap
    if state.buy_price < 0.11:
        return 3.0

    # Discharge to cover household load when grid price looks expensive
    if state.buy_price > 0.22:
        net_load = max(0.0, state.load_kw - state.solar_kw)
        return -min(state.max_power_kw, net_load)

    # Otherwise stay idle
    return 0.0
