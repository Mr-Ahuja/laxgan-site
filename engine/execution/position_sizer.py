"""Position sizing — capital, leverage, and quantity calculation.

Spec reference: product spec §8 Module 4.
"""

from __future__ import annotations

import math
from dataclasses import dataclass


@dataclass(slots=True)
class SizingResult:
    capital: float
    requested_leverage: float
    requested_notional: float
    approved_notional: float
    estimated_entry_price: float
    quantity: int
    estimated_arm_gross_pnl: float   # gross P&L if exit exactly at arm_pct


def compute_quantity(
    capital: float,
    target_leverage: float,
    estimated_entry_price: float,
    max_notional: float | None = None,
    arm_pct: float = 0.20,
) -> SizingResult:
    """Compute the position quantity from capital and leverage.

    Args:
        capital: Allocated capital in INR.
        target_leverage: Requested notional multiplier (e.g. 5.0 for 5×).
        estimated_entry_price: Approximate entry price per share.
        max_notional: Hard cap on notional (optional).
        arm_pct: Activation threshold in percentage points, used only to
                 compute the estimated_arm_gross_pnl informational field.

    Returns:
        SizingResult with computed fields. quantity may be 0 if entry_price
        is non-positive or the resulting qty rounds to zero.
    """
    if estimated_entry_price <= 0:
        return SizingResult(
            capital=capital,
            requested_leverage=target_leverage,
            requested_notional=0.0,
            approved_notional=0.0,
            estimated_entry_price=estimated_entry_price,
            quantity=0,
            estimated_arm_gross_pnl=0.0,
        )

    requested_notional = capital * target_leverage
    approved_notional = requested_notional
    if max_notional is not None:
        approved_notional = min(approved_notional, max_notional)

    qty = math.floor(approved_notional / estimated_entry_price)
    actual_notional = qty * estimated_entry_price

    # Gross P&L at arm threshold (informational only)
    arm_move = arm_pct / 100.0
    estimated_arm_gross_pnl = actual_notional * arm_move

    return SizingResult(
        capital=capital,
        requested_leverage=target_leverage,
        requested_notional=requested_notional,
        approved_notional=approved_notional,
        estimated_entry_price=estimated_entry_price,
        quantity=qty,
        estimated_arm_gross_pnl=round(estimated_arm_gross_pnl, 2),
    )
