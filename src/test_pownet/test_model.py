"""test_model.py: Unit tests for PowerSystemModel on both Gurobi and HiGHS backends."""

import unittest

import pandas as pd

from pownet.optim_model import PowerSystemModel
from pownet.optim_model.backend import create_backend


class TestPowerSystemModel(unittest.TestCase):
    def _build_feasible(self, solver: str) -> PowerSystemModel:
        """min -x - 2y  s.t. x + y <= 1, x, y >= 0 -> solution: x=0, y=1, obj=-2."""
        b = create_backend(solver=solver, name=f"feasible_{solver}")
        x = b.add_var(lb=0.0, name="x")
        y = b.add_var(lb=0.0, name="y")
        b.set_objective(-x - 2 * y, sense="min")
        b.add_constr(x + y <= 1.0, name="c1")
        b.update()
        return PowerSystemModel(b)

    def _build_infeasible(self, solver: str) -> PowerSystemModel:
        b = create_backend(solver=solver, name=f"infeasible_{solver}")
        x = b.add_var(lb=0.0, name="x")
        y = b.add_var(lb=0.0, name="y")
        b.set_objective(x + y, sense="min")
        b.add_constr(x + y <= -1.0, name="c_bad")
        b.update()
        return PowerSystemModel(b)

    def setUp(self):
        self.expected_solution = pd.DataFrame(
            {"varname": ["x", "y"], "value": [0.0, 1.0]}
        )

    def test_optimize_gurobi(self):
        psm = self._build_feasible("gurobi")
        self.assertEqual(psm.solver, "gurobi")
        psm.optimize(log_to_console=False)
        self.assertTrue(psm.check_feasible())
        self.assertAlmostEqual(psm.get_objval(), -2.0)

    def test_optimize_highs(self):
        psm = self._build_feasible("highs")
        self.assertEqual(psm.solver, "highs")
        psm.optimize(log_to_console=False)
        self.assertTrue(psm.check_feasible())
        self.assertAlmostEqual(psm.get_objval(), -2.0)

    def test_check_infeasible_both_solvers(self):
        for solver in ("gurobi", "highs"):
            psm = self._build_infeasible(solver)
            psm.optimize(log_to_console=False)
            self.assertFalse(psm.check_feasible(), msg=solver)

    def test_get_solution_gurobi(self):
        psm = self._build_feasible("gurobi")
        psm.optimize(log_to_console=False)
        pd.testing.assert_frame_equal(psm.get_solution(), self.expected_solution)

    def test_get_solution_highs(self):
        psm = self._build_feasible("highs")
        psm.optimize(log_to_console=False)
        pd.testing.assert_frame_equal(psm.get_solution(), self.expected_solution)


if __name__ == "__main__":
    unittest.main()
