"""Ratcheting trailing-stop calculator — pure domain logic, no I/O.

Computes the trailing state for the Open Drive strategy on every tick.
Direction-neutral: pass direction="LONG" or direction="SHORT".
Uses Decimal internally to avoid float-precision errors at milestone boundaries.

Spec reference: product spec §3 (Precise Trailing Rule) and §5 (Module 5).
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_DOWN, ROUND_UP, Decimal
from typing import Literal

_EPSILON = Decimal("0.0000001")   # prevents fp boundary errors at exact milestone
_HUNDRED = Decimal("100")
_ZERO = Decimal("0")


@dataclass(slots=True)
class RatchetState:
    """Output of one compute_ratchet() call."""

    favourable_move_pct: Decimal       # current tick's favourable movement (pp)
    best_favourable_pct: Decimal       # running high-water mark (pp)
    armed: bool                        # True once arm_pct has been reached
    current_milestone_pct: Decimal     # highest completed step milestone (pp)
    next_milestone_pct: Decimal        # next step milestone to achieve (pp)
    protected_move_pct: Decimal        # current protected profit level (pp)
    exit_trigger_price: float          # raw price at which exit is triggered
    arm_transition: bool               # True only on the exact tick that armed
    ratchet_transition: bool           # True when current_milestone advanced
    exit_crossed: bool                 # True when LTP has crossed the exit trigger


def compute_ratchet(
    *,
    direction: Literal["LONG", "SHORT"],
    opening_reference: float,
    current_ltp: float,
    prev_best_fav: Decimal,
    prev_milestone: Decimal,
    armed: bool,
    arm_pct: Decimal,
    step_pct: Decimal,
    gap_pct: Decimal,
    minimum_lock_pct: Decimal,
    tick_size: float = 0.05,
) -> RatchetState:
    """Compute ratchet state for one tick.

    All percentage parameters are in percentage-point units (e.g. Decimal("0.20")
    means 0.20%, not 20%). Do not pass raw fractions.

    Given the same ordered tick sequence and configuration this function is
    deterministic: identical inputs always produce identical output.
    """
    O = Decimal(str(opening_reference))
    P = Decimal(str(current_ltp))

    # ── Favourable movement ────────────────────────────────────────────────────
    if direction == "LONG":
        fav = ((P - O) / O) * _HUNDRED
    else:
        fav = ((O - P) / O) * _HUNDRED

    best_fav = fav if fav > prev_best_fav else prev_best_fav

    # ── Arm check ─────────────────────────────────────────────────────────────
    arm_transition = False
    if not armed and best_fav >= arm_pct:
        armed = True
        arm_transition = True

    if not armed:
        return RatchetState(
            favourable_move_pct=fav,
            best_favourable_pct=best_fav,
            armed=False,
            current_milestone_pct=_ZERO,
            next_milestone_pct=arm_pct,
            protected_move_pct=_ZERO,
            exit_trigger_price=0.0,
            arm_transition=False,
            ratchet_transition=False,
            exit_crossed=False,
        )

    # ── Milestone calculation ─────────────────────────────────────────────────
    # steps_completed = floor((best_fav - arm_pct + epsilon) / step_pct)
    # epsilon prevents exact floating-point misses at the step boundary.
    steps = int((best_fav - arm_pct + _EPSILON) / step_pct)
    if steps < 0:
        steps = 0
    current_milestone = arm_pct + steps * step_pct
    next_milestone = current_milestone + step_pct

    # Protected movement: max(minimum_lock_pct, milestone - gap_pct)
    protected = current_milestone - gap_pct
    if protected < minimum_lock_pct:
        protected = minimum_lock_pct

    # Protected movement never decreases across ticks (maintained by prev_milestone monotonicity)
    ratchet_transition = current_milestone > prev_milestone

    # ── Exit trigger price ────────────────────────────────────────────────────
    if direction == "LONG":
        raw = float(O * (Decimal("1") + protected / _HUNDRED))
    else:
        raw = float(O * (Decimal("1") - protected / _HUNDRED))

    # Normalise to tick size for order construction.
    # LONG trigger (exit when LTP falls to trigger) → round DOWN (we exit no earlier).
    # SHORT trigger (exit when LTP rises to trigger) → round UP (we exit no earlier).
    ts = Decimal(str(tick_size))
    rd = Decimal(str(raw))
    if direction == "LONG":
        exit_trigger = float((rd / ts).to_integral_value(rounding=ROUND_DOWN) * ts)
    else:
        exit_trigger = float((rd / ts).to_integral_value(rounding=ROUND_UP) * ts)

    # ── Exit crossed? ─────────────────────────────────────────────────────────
    et = Decimal(str(exit_trigger))
    if direction == "LONG":
        exit_crossed = P <= et
    else:
        exit_crossed = P >= et

    return RatchetState(
        favourable_move_pct=fav,
        best_favourable_pct=best_fav,
        armed=True,
        current_milestone_pct=current_milestone,
        next_milestone_pct=next_milestone,
        protected_move_pct=protected,
        exit_trigger_price=exit_trigger,
        arm_transition=arm_transition,
        ratchet_transition=ratchet_transition,
        exit_crossed=exit_crossed,
    )
