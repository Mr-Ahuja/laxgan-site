"""Unit tests for engine.strategy.ratchet.compute_ratchet.

Covers spec §14.1 test cases for both SHORT and LONG directions, precision
boundary checks, gap-over-several-milestones, and state-machine invariants.
"""

from __future__ import annotations

from decimal import Decimal

import pytest

from engine.strategy.ratchet import RatchetState, compute_ratchet

# ── Helpers ───────────────────────────────────────────────────────────────────

_D = Decimal  # shorthand


def _rc(
    direction,
    opening,
    ltp,
    *,
    prev_best=_D("0"),
    prev_milestone=_D("0"),
    armed=False,
    arm=_D("0.20"),
    step=_D("0.05"),
    gap=_D("0.05"),
    lock=_D("0.20"),
    tick_size=0.05,
) -> RatchetState:
    return compute_ratchet(
        direction=direction,
        opening_reference=opening,
        current_ltp=ltp,
        prev_best_fav=prev_best,
        prev_milestone=prev_milestone,
        armed=armed,
        arm_pct=arm,
        step_pct=step,
        gap_pct=gap,
        minimum_lock_pct=lock,
        tick_size=tick_size,
    )


# ── SHORT: arm ────────────────────────────────────────────────────────────────

class TestShortArm:
    def test_no_arm_below_threshold(self):
        s = _rc("SHORT", 100, 99.90)
        assert not s.armed
        assert not s.arm_transition
        assert s.exit_trigger_price == 0.0

    def test_arm_exactly_at_threshold(self):
        s = _rc("SHORT", 100, 99.80)
        assert s.armed
        assert s.arm_transition
        assert s.current_milestone_pct == _D("0.20")
        assert s.protected_move_pct == _D("0.20")
        assert abs(s.exit_trigger_price - 99.80) < 0.001

    def test_arm_tick_exit_not_crossed_flag(self):
        """exit_crossed may be True on arm tick, but strategy will skip exit."""
        s = _rc("SHORT", 100, 99.80)
        assert s.arm_transition  # strategy uses this to skip exit

    def test_no_arm_before_9915(self):
        """Price 99.80 but armed=False and prev state unarmed stays unarmed
        if called with armed=False (represents pre-market tick check logic)."""
        # This is purely about the direction calc; arm condition is purely numerical.
        s = _rc("SHORT", 100, 99.81)  # just below threshold
        assert not s.armed


# ── SHORT: ratchet advance ────────────────────────────────────────────────────

class TestShortRatchet:
    def _seq(self, prices):
        """Run a sequence of prices; return final RatchetState."""
        state = None
        best = _D("0")
        milestone = _D("0")
        armed = False
        for p in prices:
            state = _rc("SHORT", 100, p, prev_best=best, prev_milestone=milestone, armed=armed)
            best = state.best_favourable_pct
            milestone = state.current_milestone_pct
            armed = state.armed
        return state

    def test_ratchet_sequence(self):
        """Spec §4.1 table: 99.80 → 99.75 → 99.70 → 99.50"""
        prices = [100.00, 99.90, 99.80, 99.75, 99.70, 99.50]
        states = []
        best, milestone, armed = _D("0"), _D("0"), False
        for p in prices:
            s = _rc("SHORT", 100, p, prev_best=best, prev_milestone=milestone, armed=armed)
            states.append(s)
            best = s.best_favourable_pct
            milestone = s.current_milestone_pct
            armed = s.armed

        # 99.80: arm
        assert states[2].armed and states[2].arm_transition
        assert states[2].current_milestone_pct == _D("0.20")
        assert states[2].protected_move_pct == _D("0.20")

        # 99.75: milestone 0.25, protected 0.20, trigger 99.80
        assert states[3].current_milestone_pct == _D("0.25")
        assert states[3].protected_move_pct == _D("0.20")
        assert abs(states[3].exit_trigger_price - 99.80) < 0.001

        # 99.70: milestone 0.30, protected 0.25, trigger 99.75
        assert states[4].current_milestone_pct == _D("0.30")
        assert states[4].protected_move_pct == _D("0.25")
        assert abs(states[4].exit_trigger_price - 99.75) < 0.001

        # 99.50: milestone 0.50, protected 0.45, trigger 99.55
        assert states[5].current_milestone_pct == _D("0.50")
        assert states[5].protected_move_pct == _D("0.45")
        assert abs(states[5].exit_trigger_price - 99.55) < 0.001

    def test_exit_crossed_at_reversal(self):
        """Price reverses to exit trigger → exit_crossed=True."""
        # After reaching 0.50% best, trigger is at 99.55
        best = _D("0.50")
        milestone = _D("0.50")
        # Price recovers: 99.53 not crossed, 99.55 crossed
        s53 = _rc("SHORT", 100, 99.53, prev_best=best, prev_milestone=milestone, armed=True)
        assert not s53.exit_crossed

        s55 = _rc("SHORT", 100, 99.55, prev_best=best, prev_milestone=milestone, armed=True)
        assert s55.exit_crossed

    def test_no_exit_before_arm(self):
        s = _rc("SHORT", 100, 99.90)
        assert not s.exit_crossed


# ── LONG: mirror ──────────────────────────────────────────────────────────────

class TestLongMirror:
    def test_arm_exactly_at_threshold(self):
        s = _rc("LONG", 100, 100.20)
        assert s.armed
        assert s.arm_transition
        assert s.current_milestone_pct == _D("0.20")
        assert s.protected_move_pct == _D("0.20")
        assert abs(s.exit_trigger_price - 100.20) < 0.001

    def test_ratchet_sequence(self):
        """Spec §4.2: 100.20 → 100.25 → 100.30 → 100.50 → 100.47 → 100.45(exit)"""
        prices = [100.00, 100.10, 100.20, 100.25, 100.30, 100.50]
        states = []
        best, milestone, armed = _D("0"), _D("0"), False
        for p in prices:
            s = _rc("LONG", 100, p, prev_best=best, prev_milestone=milestone, armed=armed)
            states.append(s)
            best = s.best_favourable_pct
            milestone = s.current_milestone_pct
            armed = s.armed

        # 100.20: arm at 0.20
        assert states[2].armed and states[2].arm_transition

        # 100.25: milestone 0.25, protected 0.20, trigger 100.20
        assert states[3].current_milestone_pct == _D("0.25")
        assert states[3].protected_move_pct == _D("0.20")
        assert abs(states[3].exit_trigger_price - 100.20) < 0.001

        # 100.30: milestone 0.30, protected 0.25, trigger 100.25
        assert states[4].current_milestone_pct == _D("0.30")
        assert abs(states[4].exit_trigger_price - 100.25) < 0.001

        # 100.50: milestone 0.50, protected 0.45, trigger 100.45
        assert states[5].current_milestone_pct == _D("0.50")
        assert abs(states[5].exit_trigger_price - 100.45) < 0.001

    def test_exit_at_reversal(self):
        best = _D("0.50")
        milestone = _D("0.50")
        # trigger = 100.45
        s47 = _rc("LONG", 100, 100.47, prev_best=best, prev_milestone=milestone, armed=True)
        assert not s47.exit_crossed

        s45 = _rc("LONG", 100, 100.45, prev_best=best, prev_milestone=milestone, armed=True)
        assert s45.exit_crossed


# ── Boundary precision ────────────────────────────────────────────────────────

class TestBoundaryPrecision:
    def test_just_below_threshold_not_armed(self):
        """0.1999% < 0.20% — must NOT arm."""
        # 0.1999% below 100 = 99.8001
        s = _rc("SHORT", 100, 99.8001)
        assert not s.armed

    def test_exactly_at_threshold_armed(self):
        """0.2000% == 0.20% — must arm."""
        s = _rc("SHORT", 100, 99.80)
        assert s.armed

    def test_just_above_threshold_armed(self):
        """0.2001% > 0.20% — must arm."""
        s = _rc("SHORT", 100, 99.7999)
        assert s.armed

    def test_step_boundary_exact(self):
        """At exactly 0.25% (next milestone) the milestone advances."""
        s_just_below = _rc("SHORT", 100, 99.7501,
                            prev_best=_D("0.20"), prev_milestone=_D("0.20"), armed=True)
        assert s_just_below.current_milestone_pct == _D("0.20")

        s_exact = _rc("SHORT", 100, 99.75,
                       prev_best=_D("0.20"), prev_milestone=_D("0.20"), armed=True)
        assert s_exact.current_milestone_pct == _D("0.25")


# ── Gap over several milestones ───────────────────────────────────────────────

class TestLargeJump:
    def test_single_tick_to_high_milestone(self):
        """Price jumps from just armed to 0.47% in one tick (no intermediate ticks)."""
        # Start from armed state (best=0.20, milestone=0.20)
        s = _rc("SHORT", 100, 99.53,
                prev_best=_D("0.20"), prev_milestone=_D("0.20"), armed=True)
        # 0.47% → steps = floor((0.47 - 0.20 + ε) / 0.05) = floor(5.4 + ε) = 5
        # milestone = 0.20 + 5 * 0.05 = 0.45
        assert s.current_milestone_pct == _D("0.45")
        # protected = max(0.20, 0.45 - 0.05) = 0.40
        assert s.protected_move_pct == _D("0.40")

    def test_best_fav_not_reset_on_reversal(self):
        """After reaching 0.50%, best_fav stays at 0.50% even as price recovers."""
        best = _D("0.50")
        milestone = _D("0.50")
        s = _rc("SHORT", 100, 99.60,  # price recovers slightly
                prev_best=best, prev_milestone=milestone, armed=True)
        assert s.best_favourable_pct == _D("0.50")  # not reduced
        assert s.current_milestone_pct == _D("0.50")  # not reduced


# ── Protected movement never decreases ────────────────────────────────────────

class TestMonotonicity:
    def test_protected_never_decreases(self):
        """Simulate a full sequence and verify protected_move_pct only increases."""
        prices = [100.00, 99.80, 99.75, 99.60, 99.55, 99.60, 99.70, 99.65]
        best, milestone, armed = _D("0"), _D("0"), False
        prev_protected = _D("0")
        for p in prices:
            s = _rc("SHORT", 100, p, prev_best=best, prev_milestone=milestone, armed=armed)
            if s.armed:
                assert s.protected_move_pct >= prev_protected, (
                    f"Protected moved backward at price {p}: "
                    f"{prev_protected} → {s.protected_move_pct}"
                )
                prev_protected = s.protected_move_pct
            best = s.best_favourable_pct
            milestone = s.current_milestone_pct
            armed = s.armed

    def test_milestone_never_decreases(self):
        prices = [100.00, 99.80, 99.75, 99.60, 99.70]
        best, milestone, armed = _D("0"), _D("0"), False
        prev_milestone = _D("0")
        for p in prices:
            s = _rc("SHORT", 100, p, prev_best=best, prev_milestone=milestone, armed=armed)
            if s.armed:
                assert s.current_milestone_pct >= prev_milestone
                prev_milestone = s.current_milestone_pct
            best = s.best_favourable_pct
            milestone = s.current_milestone_pct
            armed = s.armed


# ── Spec table verification ────────────────────────────────────────────────────

class TestSpecTable:
    """Directly verify the table in spec §3.5."""

    @pytest.mark.parametrize("best,expected_milestone,expected_protected", [
        ("0.20", "0.20", "0.20"),
        ("0.24", "0.20", "0.20"),
        ("0.25", "0.25", "0.20"),
        ("0.30", "0.30", "0.25"),
        ("0.40", "0.40", "0.35"),
        ("0.50", "0.50", "0.45"),
        ("0.55", "0.55", "0.50"),
    ])
    def test_table_row(self, best, expected_milestone, expected_protected):
        best_d = _D(best)
        # Fake the state as if we've been at best_d already
        # Use SHORT direction; LONG is mirrored
        # To get the milestone correct, we call compute_ratchet with prev armed
        s = compute_ratchet(
            direction="SHORT",
            opening_reference=100.0,
            # LTP doesn't matter; best_fav is the input
            current_ltp=100.0 * (1 - float(best_d) / 100),
            prev_best_fav=best_d,
            prev_milestone=_D("0.20"),  # already armed
            armed=True,
            arm_pct=_D("0.20"),
            step_pct=_D("0.05"),
            gap_pct=_D("0.05"),
            minimum_lock_pct=_D("0.20"),
        )
        assert s.current_milestone_pct == _D(expected_milestone), (
            f"best={best}: expected milestone={expected_milestone}, got {s.current_milestone_pct}"
        )
        assert s.protected_move_pct == _D(expected_protected), (
            f"best={best}: expected protected={expected_protected}, got {s.protected_move_pct}"
        )
