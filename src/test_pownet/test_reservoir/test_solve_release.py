"""test_solve_release.py: Unit tests for reservoir release optimization helpers."""

import unittest
import pandas as pd

from pownet.reservoir.solve_release import (
    solve_release_from_dispatch,
    solve_release_from_target_storage,
)


class TestSolveReleaseFromTargetStorage(unittest.TestCase):

    def test_no_false_spill_when_below_max_storage(self):
        """Spill must stay 0 whenever storage < max_storage, even if storage > target."""
        days = range(1, 5)
        target = pd.Series([20.0, 20.0, 20.0, 20.0], index=days)
        minflow = pd.Series([5.0, 5.0, 5.0, 5.0], index=days)
        inflow = pd.Series([15.0, 15.0, 15.0, 15.0], index=days)

        release, spill, storage, obj = solve_release_from_target_storage(
            reservoir_name="R_test",
            start_day=1,
            end_day=4,
            max_release=10.0,
            max_storage=100.0,
            initial_storage=50.0,
            target_storage=target,
            minflow=minflow,
            total_inflow=inflow,
        )

        # Max release is 10, inflow is 15 -> storage grows by +5/day: 55, 60, 65, 70 (< 100)
        # No spill is physically possible because reservoir never fills to max_storage.
        for d in days:
            self.assertAlmostEqual(spill[d], 0.0, places=6)
            self.assertAlmostEqual(release[d], 10.0, places=6)
            self.assertAlmostEqual(storage[d], 50.0 + 5.0 * d, places=6)
        self.assertAlmostEqual(obj, (35.0 + 40.0 + 45.0 + 50.0), places=5)

    def test_spills_only_excess_above_max_storage(self):
        """Spill equals max(0, prev_storage + inflow - release - max_storage)."""
        days = range(1, 4)
        target = pd.Series([80.0, 80.0, 80.0], index=days)
        minflow = pd.Series([5.0, 5.0, 5.0], index=days)
        inflow = pd.Series([60.0, 10.0, 10.0], index=days)

        release, spill, storage, _ = solve_release_from_target_storage(
            reservoir_name="R_spill",
            start_day=1,
            end_day=3,
            max_release=30.0,
            max_storage=100.0,
            initial_storage=90.0,
            target_storage=target,
            minflow=minflow,
            total_inflow=inflow,
        )

        # Day 1: 90 + 60 - 30 = 120 -> storage = 100, spill = 20
        self.assertAlmostEqual(release[1], 30.0, places=6)
        self.assertAlmostEqual(storage[1], 100.0, places=6)
        self.assertAlmostEqual(spill[1], 20.0, places=6)
        # Days 2-3: no spill
        self.assertAlmostEqual(spill[2], 0.0, places=6)
        self.assertAlmostEqual(spill[3], 0.0, places=6)

        # Verify native HiGHS gives the exact same result as Gurobi (including int64 Series)
        r_h, sp_h, st_h, obj_h = solve_release_from_target_storage(
            reservoir_name="R_spill",
            start_day=1,
            end_day=3,
            max_release=30.0,
            max_storage=100.0,
            initial_storage=90.0,
            target_storage=target.astype("int64"),
            minflow=minflow.astype("int64"),
            total_inflow=inflow.astype("int64"),
            solver="highs",
        )
        for d in days:
            self.assertAlmostEqual(r_h[d], release[d], places=5)
            self.assertAlmostEqual(sp_h[d], spill[d], places=5)
            self.assertAlmostEqual(st_h[d], storage[d], places=5)


class TestSolveReleaseFromDispatch(unittest.TestCase):

    def _base_params(self) -> dict:
        return dict(
            reservoir_name="R1",
            turbine_factor=0.9,
            max_head=100.0,
            max_level=200.0,
            min_level=150.0,
            level_t0=180.0,
            storage_max=1e8,
            min_release=1e5,
            max_release=5e6,
            max_generation=50.0,
        )

    def test_exact_match_non_spilling(self):
        params = self._base_params()
        r, spill, storage, level, hr, day, mismatch = solve_release_from_dispatch(
            daily_dispatch=500.0, storage_t0=8e7, inflow=5e6, **params
        )
        self.assertAlmostEqual(mismatch, 0.0, places=6)
        self.assertAlmostEqual(day, 500.0, places=6)
        self.assertAlmostEqual(spill, 0.0, places=6)
        self.assertGreaterEqual(r, params["min_release"])
        self.assertLessEqual(r, params["max_release"])
        self.assertAlmostEqual(storage, 8e7 + 5e6 - r - spill, places=3)

    def test_exact_match_while_spilling(self):
        params = self._base_params()
        r, spill, storage, level, hr, day, mismatch = solve_release_from_dispatch(
            daily_dispatch=600.0, storage_t0=9.8e7, inflow=8e6, **params
        )
        self.assertAlmostEqual(mismatch, 0.0, places=6)
        self.assertAlmostEqual(day, 600.0, places=6)
        self.assertGreater(spill, 0.0)
        self.assertAlmostEqual(storage, params["storage_max"], places=3)

    def test_turbine_capacity_capped(self):
        params = self._base_params()
        r, spill, storage, level, hr, day, mismatch = solve_release_from_dispatch(
            daily_dispatch=5000.0, storage_t0=9e7, inflow=5e6, **params
        )
        self.assertAlmostEqual(hr, 44.6176, places=2)
        self.assertAlmostEqual(mismatch, 5000.0 - day, places=6)

    def test_zero_dispatch_hits_min_release(self):
        params = self._base_params()
        r, spill, storage, level, hr, day, mismatch = solve_release_from_dispatch(
            daily_dispatch=0.0, storage_t0=5e7, inflow=1e6, **params
        )
        self.assertAlmostEqual(r, params["min_release"], places=6)
        self.assertAlmostEqual(mismatch, day, places=6)

    def test_infeasible_raises_value_error(self):
        params = self._base_params()
        with self.assertRaises(ValueError):
            solve_release_from_dispatch(
                daily_dispatch=100.0, storage_t0=1e4, inflow=1e4, **params
            )


if __name__ == "__main__":
    unittest.main()
