"""test_cross_solver_audit.py: Audit native HighsBackend against GurobiBackend on dummy."""

import os
import unittest

import numpy as np

from pownet.core import ModelBuilder, Simulator
from pownet.data_utils import create_init_condition
from pownet.input import SystemInput


class TestCrossSolverAuditDummy(unittest.TestCase):
    """Use gurobipy as reference oracle to audit HighsBackend model construction and solves."""

    def _load_dummy_inputs(self, sim_horizon: int = 24) -> SystemInput:
        inp = SystemInput(
            input_folder="model_library",
            model_name="dummy",
            year=2022,
            sim_horizon=sim_horizon,
            hours_per_step=24,
        )
        inp.load_and_check_data()
        return inp

    def test_model_construction_matches_gurobi_on_build_and_update(self):
        """Audit variable names, bounds, costs, and constraint names on step 1 and step 2."""
        inp_g = self._load_dummy_inputs(sim_horizon=24)
        inp_h = self._load_dummy_inputs(sim_horizon=24)

        mb_g = ModelBuilder(inp_g, solver="gurobi")
        mb_h = ModelBuilder(inp_h, solver="highs")

        init_1 = create_init_condition(inp_g.thermal_units, inp_g.storage_units)
        try:
            mb_g.build(step_k=1, init_conds=init_1)
            mb_h.build(step_k=1, init_conds=init_1)

            self._assert_models_structurally_identical(mb_g, mb_h, step_label="build(step_k=1)")

            # Advance to step 2 with non-trivial initial conditions
            init_2 = {
                "initial_p": {u: 10.0 for u in inp_g.thermal_units},
                "initial_u": {u: 1 for u in inp_g.thermal_units},
                "initial_v": {u: 0 for u in inp_g.thermal_units},
                "initial_w": {u: 0 for u in inp_g.thermal_units},
                "initial_min_on": {u: 2 for u in inp_g.thermal_units},
                "initial_min_off": {u: 0 for u in inp_g.thermal_units},
                "initial_charge_state": {},
            }
            mb_g.update(step_k=2, init_conds=init_2)
            mb_h.update(step_k=2, init_conds=init_2)

            self._assert_models_structurally_identical(mb_g, mb_h, step_label="update(step_k=2)")
        finally:
            mb_g.model.dispose()
            mb_h.model.dispose()

    def _assert_models_structurally_identical(
        self, mb_g: ModelBuilder, mb_h: ModelBuilder, step_label: str
    ) -> None:
        g_raw = mb_g.model.raw_model
        h_raw = mb_h.model.raw_model
        h_lp = h_raw.getLp()

        # 1. Exact variable count & names
        g_vars = g_raw.getVars()
        g_var_names = [v.VarName for v in g_vars]
        h_var_names = [h_raw.getColName(i)[1] for i in range(h_raw.getNumCol())]
        self.assertEqual(g_var_names, h_var_names, f"{step_label}: variable names differ")

        # 2. Exact bounds & objective coefficients for every variable
        g_lb = np.array([v.LB for v in g_vars])
        g_ub = np.array([v.UB for v in g_vars])
        g_obj = np.array([v.Obj for v in g_vars])
        h_lb = np.array(h_lp.col_lower_, dtype=float)
        h_ub = np.array(h_lp.col_upper_, dtype=float)
        h_obj = np.array(h_lp.col_cost_, dtype=float)

        # Normalize solver-specific infinity constants before comparing
        g_ub_norm = np.where(g_ub >= 1e20, np.inf, g_ub)
        h_ub_norm = np.where(h_ub >= 1e20, np.inf, h_ub)
        g_lb_norm = np.where(g_lb <= -1e20, -np.inf, g_lb)
        h_lb_norm = np.where(h_lb <= -1e20, -np.inf, h_lb)

        np.testing.assert_allclose(h_lb_norm, g_lb_norm, atol=1e-7, err_msg=f"{step_label}: LB mismatch")
        np.testing.assert_allclose(h_ub_norm, g_ub_norm, atol=1e-7, err_msg=f"{step_label}: UB mismatch")
        np.testing.assert_allclose(h_obj, g_obj, atol=1e-7, err_msg=f"{step_label}: Obj mismatch")

        # 3. Exact constraint count & names
        g_constr_names = sorted(mb_g.model.get_constr_names())
        h_constr_names = sorted(mb_h.model.get_constr_names())
        self.assertEqual(g_constr_names, h_constr_names, f"{step_label}: constraint names differ")

        # 4. Exact RHS and sense values for every constraint
        sense_map = {"<": "<=", ">": ">=", "=": "=="}
        g_constr_info = {
            c.ConstrName: (sense_map[c.Sense], c.RHS) for c in g_raw.getConstrs()
        }
        h_constr_info = {}
        for ref in mb_h.model._row_refs:
            lo = float(h_lp.row_lower_[ref.index])
            hi = float(h_lp.row_upper_[ref.index])
            h_rhs = lo if ref.sense in ("==", ">=") else hi
            h_constr_info[ref.name] = (ref.sense, h_rhs)

        for cname, (g_sense, g_rhs) in g_constr_info.items():
            h_sense, h_rhs = h_constr_info[cname]
            if h_sense == g_sense:
                self.assertAlmostEqual(
                    h_rhs,
                    g_rhs,
                    places=5,
                    msg=f"{step_label}: RHS mismatch on {cname}",
                )
            else:
                # Non-updatable constraints written as expr1 <= expr2 may be negated by highspy
                flipped = {"<=": ">=", ">=": "<="}
                self.assertEqual(
                    h_sense,
                    flipped.get(g_sense),
                    msg=f"{step_label}: incompatible sense on {cname}",
                )
                self.assertAlmostEqual(
                    h_rhs,
                    -g_rhs,
                    places=5,
                    msg=f"{step_label}: negated RHS mismatch on {cname}",
                )

    def test_end_to_end_dummy_24h_gurobi_vs_highs_and_lmp_zero_mps_io(self):
        """Run 3-step dummy simulation with both native backends and verify objvals, LMPs, and zero MPS I/O."""
        mps_temp = "temp_instance_for_HiGHs.mps"
        if os.path.exists(mps_temp):
            os.remove(mps_temp)

        sim_g = Simulator(input_folder="model_library", model_name="dummy", model_year=2022)
        sim_g.run(
            sim_horizon=24,
            steps_to_run=3,
            hours_per_step=24,
            to_process_inputs=False,
            solver="gurobi",
            mipgap=1e-5,
            log_to_console=False,
            find_lmp=True,
        )

        sim_h = Simulator(input_folder="model_library", model_name="dummy", model_year=2022)
        sim_h.run(
            sim_horizon=24,
            steps_to_run=3,
            hours_per_step=24,
            to_process_inputs=False,
            solver="highs",
            mipgap=1e-5,
            log_to_console=False,
            find_lmp=True,
        )

        # No temporary MPS file created
        self.assertFalse(os.path.exists(mps_temp))

        # Exact objective parity across all 3 rolling steps
        np.testing.assert_allclose(
            sim_h.system_record.objvals,
            sim_g.system_record.objvals,
            rtol=1e-4,
            atol=1e-2,
        )

        # LMP parity across all nodes and hours
        lmp_g = sim_g.system_record.get_lmp().sort_index()
        lmp_h = sim_h.system_record.get_lmp().sort_index()
        self.assertEqual(lmp_h.index.tolist(), lmp_g.index.tolist())
        self.assertEqual(sorted(lmp_h.columns.tolist()), sorted(lmp_g.columns.tolist()))
        np.testing.assert_allclose(
            lmp_h[lmp_g.columns].values,
            lmp_g.values,
            rtol=1e-3,
            atol=1e-2,
        )


if __name__ == "__main__":
    unittest.main()
