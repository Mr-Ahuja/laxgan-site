"""Unit tests for engine.execution.position_sizer.compute_quantity."""

from __future__ import annotations

import pytest

from engine.execution.position_sizer import SizingResult, compute_quantity


class TestComputeQuantity:
    def test_default_config(self):
        """₹1,00,000 × 5× leverage at ₹1,000/share → 500 shares."""
        r = compute_quantity(capital=100_000, target_leverage=5.0, estimated_entry_price=1000.0)
        assert r.quantity == 500
        assert r.requested_notional == 500_000
        assert r.approved_notional == 500_000

    def test_floor_rounding(self):
        """Quantity is always floored, never rounded up."""
        # 500_000 / 1659.50 = 301.28... → 301
        r = compute_quantity(capital=100_000, target_leverage=5.0, estimated_entry_price=1659.50)
        assert r.quantity == 301

    def test_max_notional_cap(self):
        """max_notional limits the approved notional."""
        r = compute_quantity(
            capital=100_000, target_leverage=5.0,
            estimated_entry_price=1000.0, max_notional=300_000,
        )
        assert r.approved_notional == 300_000
        assert r.quantity == 300  # 300_000 / 1000

    def test_max_notional_higher_than_requested(self):
        """max_notional > requested_notional: has no effect."""
        r = compute_quantity(
            capital=100_000, target_leverage=5.0,
            estimated_entry_price=1000.0, max_notional=999_999,
        )
        assert r.quantity == 500  # unchanged

    def test_zero_quantity_for_non_positive_price(self):
        r = compute_quantity(capital=100_000, target_leverage=5.0, estimated_entry_price=0.0)
        assert r.quantity == 0

    def test_arm_gross_pnl_calculation(self):
        """arm_pct=0.20% on ₹5,00,000 notional → ₹1,000 gross."""
        r = compute_quantity(capital=100_000, target_leverage=5.0, estimated_entry_price=1000.0,
                             arm_pct=0.20)
        assert abs(r.estimated_arm_gross_pnl - 1000.0) < 0.01

    def test_leverage_one(self):
        """1× leverage: notional == capital."""
        r = compute_quantity(capital=100_000, target_leverage=1.0, estimated_entry_price=500.0)
        assert r.quantity == 200
        assert r.requested_notional == 100_000

    def test_result_is_sizing_result_type(self):
        r = compute_quantity(capital=50_000, target_leverage=2.0, estimated_entry_price=250.0)
        assert isinstance(r, SizingResult)
