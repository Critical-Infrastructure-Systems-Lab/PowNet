"""test_backend.py: Contract tests for SolverBackend implementations."""

import os
import tempfile
import unittest

from pownet.optim_model.backend import (
    INF,
    VarType,
    create_backend,
    flatten_index_keys,
    format_indexed_name,
)


class TestBackendHelpers(unittest.TestCase):

    def test_flatten_index_keys_and_naming(self):
        self.assertEqual(flatten_index_keys(range(1, 3)), [1, 2])
        self.assertEqual(
            flatten_index_keys(["G1", "G2"], range(1, 3)),
            [("G1", 1), ("G1", 2), ("G2", 1), ("G2", 2)],
        )
        self.assertEqual(
            flatten_index_keys([("A", "B")], range(1, 3)),
            [("A", "B", 1), ("A", "B", 2)],
        )
        self.assertEqual(format_indexed_name("flow_fwd", ("A", "B", 1)), "flow_fwd[A,B,1]")
        self.assertEqual(format_indexed_name("spin_shortfall", 3), "spin_shortfall[3]")


class TestGurobiBackendContract(unittest.TestCase):

    SOLVER = "gurobi"

    def test_milp_build_update_fixed_duals_and_relax(self):
        b = create_backend(self.SOLVER, name="contract_test")
        try:
            b.set_minimize()
            # Variables: continuous dispatch p[u, t] and binary commitment u[u, t]
            p = b.add_vars(["G1"], [1, 2], lb=0.0, ub={("G1", 1): 10.0, ("G1", 2): 10.0}, name="p")
            u = b.add_vars(["G1"], [1, 2], vtype=VarType.BINARY, name="status")
            flow = b.add_vars([("A", "B")], [1], lb=0.0, ub=5.0, name="flow_fwd")

            b.set_uniform_cost(u, 20.0)
            b.set_var_costs(p, {("G1", 1): 2.0, ("G1", 2): 3.0})

            c_cap = b.add_constrs(
                {("G1", t): p["G1", t] <= 10.0 * u["G1", t] for t in (1, 2)},
                name="cap",
            )
            c_bal = b.add_constrs(
                {("N1", t): p["G1", t] == 4.0 for t in (1, 2)},
                name="flowBal",
            )
            c_dummy = b.add_constr(flow["A", "B", 1] <= 5.0, name="dummy_flow")
            b.update()

            # Solve step 1: demand = 4 at t=1,2 -> u=1, p=4 -> obj = 20*2 + 2*4 + 3*4 = 60
            b.optimize(log_to_console=False)
            self.assertTrue(b.is_feasible())
            self.assertTrue(b.is_optimal())
            self.assertAlmostEqual(b.get_objval(), 60.0, places=5)
            self.assertAlmostEqual(b.get_var_value(p["G1", 1]), 4.0, places=5)
            self.assertAlmostEqual(b.get_var_value(u["G1", 2]), 1.0, places=5)

            sol = b.get_solution()
            sol_map = dict(zip(sol["varname"], sol["value"]))
            self.assertAlmostEqual(sol_map["p[G1,1]"], 4.0, places=5)
            self.assertIn("flow_fwd[A,B,1]", sol_map)

            # Fixed LP + duals (LMPs)
            fixed_b = b.fixed()
            try:
                fixed_b.optimize(log_to_console=False)
                duals = fixed_b.get_duals(name_filter="flowBal")
                self.assertAlmostEqual(duals["flowBal[N1,1]"], 2.0, places=5)
                self.assertAlmostEqual(duals["flowBal[N1,2]"], 3.0, places=5)
            finally:
                fixed_b.dispose()

            # LP relaxation: u = 0.4 -> obj = 20*0.8 + 2*4 + 3*4 = 36
            relax_b = b.relax()
            try:
                relax_b.optimize(log_to_console=False)
                self.assertAlmostEqual(relax_b.get_objval(), 36.0, places=5)
                status_vars = relax_b.get_vars_by_prefix(["status"])
                self.assertEqual(set(status_vars.keys()), {"status[G1,1]", "status[G1,2]"})
                self.assertAlmostEqual(relax_b.get_var_value(status_vars["status[G1,1]"]), 0.4, places=5)
            finally:
                relax_b.dispose()

            # In-place updates: change demand RHS, variable cost, ub, and remove dummy constraint
            b.set_constr_rhs(c_bal["N1", 1], 6.0)
            b.set_constr_rhs(c_bal["N1", 2], 0.0)
            b.set_var_costs(p, {("G1", 1): 5.0, ("G1", 2): 5.0})
            b.set_var_ub(p["G1", 1], 8.0)
            b.remove_constrs(c_dummy)
            b.update()

            self.assertNotIn("dummy_flow", b.get_constr_names())
            b.optimize(log_to_console=False)
            # t=1: u=1, p=6 -> 20 + 30 = 50; t=2: u=0, p=0 -> 0; total = 50
            self.assertAlmostEqual(b.get_objval(), 50.0, places=5)
        finally:
            b.dispose()

    def test_infeasible_and_write_model(self):
        b = create_backend(self.SOLVER, name="infeas_test")
        try:
            x = b.add_var(lb=0.0, ub=INF, name="x")
            b.set_objective(x, sense="min")
            b.add_constr(x <= -1.0, name="bad")
            b.update()
            b.optimize(log_to_console=False)
            self.assertTrue(b.is_infeasible())
            self.assertFalse(b.is_feasible())

            with tempfile.TemporaryDirectory() as tmpdir:
                mps_path = os.path.join(tmpdir, "out.mps")
                b.write_model(mps_path)
                self.assertTrue(os.path.exists(mps_path))
                b.write_iis(tmpdir, "test_case")
                self.assertTrue(os.path.exists(os.path.join(tmpdir, "infeasible_test_case.mps")))
        finally:
            b.dispose()

    def test_invalid_solver_raises(self):
        with self.assertRaises(ValueError):
            create_backend("nonexistent_solver")


class TestHighsBackendContract(TestGurobiBackendContract):
    """Run the exact same SolverBackend contract suite on native HighsBackend."""

    SOLVER = "highs"


if __name__ == "__main__":
    unittest.main()
