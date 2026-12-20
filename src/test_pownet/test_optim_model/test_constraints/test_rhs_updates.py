"""test_rhs_updates.py: Verify in-place RHS updates match fresh constraint creation."""

import unittest
import gurobipy as gp
import pandas as pd

from pownet.optim_model.constraints import (
    energy_storage_constr,
    nondispatch_constr,
    system_constr,
    thermal_unit_constr,
)


class TestInPlaceRHSUpdates(unittest.TestCase):

    def setUp(self):
        self.m1 = gp.Model("updated_in_place")
        self.m1.setParam("OutputFlag", 0)
        self.m2 = gp.Model("rebuilt_fresh")
        self.m2.setParam("OutputFlag", 0)

    def tearDown(self):
        self.m1.dispose()
        self.m2.dispose()

    def test_thermal_init_rhs_updates(self):
        units = ["T1", "T2"]
        ts = range(1, 3)
        min_cap = {"T1": 10.0, "T2": 20.0}
        RD = {"T1": 15.0, "T2": 25.0}
        SD = {"T1": 30.0, "T2": 50.0}
        RU = {"T1": 12.0, "T2": 22.0}
        SU = {"T1": 28.0, "T2": 45.0}

        init_1 = {"u": {"T1": 0, "T2": 1}, "p": {"T1": 0.0, "T2": 40.0}}
        init_2 = {"u": {"T1": 1, "T2": 0}, "p": {"T1": 35.0, "T2": 0.0}}

        def make_vars(m):
            return (
                m.addVars(units, ts, name="p"),
                m.addVars(units, ts, name="pbar"),
                m.addVars(units, ts, vtype=gp.GRB.BINARY, name="u"),
                m.addVars(units, ts, vtype=gp.GRB.BINARY, name="v"),
                m.addVars(units, ts, vtype=gp.GRB.BINARY, name="w"),
            )

        p1, pbar1, u1, v1, w1 = make_vars(self.m1)
        p2, pbar2, u2, v2, w2 = make_vars(self.m2)

        c_uvw_1 = thermal_unit_constr.add_c_link_uvw_init(self.m1, u1, v1, w1, units, init_1["u"])
        c_rd_1 = thermal_unit_constr.add_c_ramp_down_init(self.m1, p1, w1, units, init_1["p"], init_1["u"], min_cap, RD, SD)
        c_ru_1 = thermal_unit_constr.add_c_ramp_up_init(self.m1, pbar1, u1, v1, units, init_1["p"], min_cap, RU, SU)
        self.m1.update()

        thermal_unit_constr.update_c_link_uvw_init(c_uvw_1, units, init_2["u"])
        thermal_unit_constr.update_c_ramp_down_init(c_rd_1, units, init_2["p"], init_2["u"], RD)
        thermal_unit_constr.update_c_ramp_up_init(c_ru_1, units, init_2["p"])
        self.m1.update()

        c_uvw_2 = thermal_unit_constr.add_c_link_uvw_init(self.m2, u2, v2, w2, units, init_2["u"])
        c_rd_2 = thermal_unit_constr.add_c_ramp_down_init(self.m2, p2, w2, units, init_2["p"], init_2["u"], min_cap, RD, SD)
        c_ru_2 = thermal_unit_constr.add_c_ramp_up_init(self.m2, pbar2, u2, v2, units, init_2["p"], min_cap, RU, SU)
        self.m2.update()

        for unit in units:
            self.assertAlmostEqual(c_uvw_1[unit].RHS, c_uvw_2[unit].RHS)
            self.assertAlmostEqual(c_rd_1[unit].RHS, c_rd_2[unit].RHS)
            self.assertAlmostEqual(c_ru_1[unit].RHS, c_ru_2[unit].RHS)

    def test_ess_balance_init_rhs_update(self):
        units = ["E1"]
        ts = range(1, 3)
        eff_c = {"E1": 0.9}
        eff_d = {"E1": 0.95}
        sd = {"E1": 0.02}

        def make_vars(m):
            return (
                m.addVars(units, ts, name="pc"),
                m.addVars(units, ts, name="pd"),
                m.addVars(units, ts, name="cs"),
            )

        pc1, pd1, cs1 = make_vars(self.m1)
        pc2, pd2, cs2 = make_vars(self.m2)

        c1 = energy_storage_constr.add_c_unit_ess_balance_init(self.m1, pc1, pd1, cs1, units, {"E1": 10.0}, eff_c, eff_d, sd)
        self.m1.update()
        energy_storage_constr.update_c_unit_ess_balance_init(c1, units, {"E1": 45.0}, sd)
        self.m1.update()

        c2 = energy_storage_constr.add_c_unit_ess_balance_init(self.m2, pc2, pd2, cs2, units, {"E1": 45.0}, eff_c, eff_d, sd)
        self.m2.update()

        self.assertAlmostEqual(c1["E1"].RHS, c2["E1"].RHS)

    def test_hydro_daily_limit_rhs_updates(self):
        units = ["H1"]
        ts = range(1, 49)
        cap_df = pd.DataFrame({"H1": [100.0, 200.0, 300.0, 400.0]}, index=[1, 2, 3, 4])

        ph1 = self.m1.addVars(units, ts, name="phydro")
        ph2 = self.m2.addVars(units, ts, name="phydro")

        c1 = nondispatch_constr.add_c_hydro_limit_daily(self.m1, ph1, 1, 48, units, cap_df, hours_per_step=48)
        self.m1.update()
        nondispatch_constr.update_c_hydro_limit_daily(c1, 2, 48, units, cap_df, hours_per_step=48)
        self.m1.update()

        c2 = nondispatch_constr.add_c_hydro_limit_daily(self.m2, ph2, 2, 48, units, cap_df, hours_per_step=48)
        self.m2.update()

        for key in c1:
            self.assertAlmostEqual(c1[key].RHS, c2[key].RHS)

        # Also test dict-based update (used by PowerWaterCoupler)
        new_cap = {("H1", 3): 250.0, ("H1", 4): 350.0}
        nondispatch_constr.update_c_hydro_limit_daily_dict(c1, 2, 48, units, new_cap, hours_per_step=48)
        self.m1.update()
        self.assertAlmostEqual(c1["hydro_limit_daily[H1,1]"].RHS, 250.0)
        self.assertAlmostEqual(c1["hydro_limit_daily[H1,2]"].RHS, 350.0)

    def test_system_reserve_and_flow_balance_rhs_updates(self):
        ts = range(1, 3)
        idx = range(1, 30)
        spin_req = pd.Series([float(i * 10) for i in idx], index=idx)
        tot_dem = pd.Series([float(i * 100) for i in idx], index=idx)
        demand_df = pd.DataFrame({"N1": [float(i * 50) for i in idx]}, index=idx)

        def setup_sys(m, step_k):
            spin = m.addVars(["T1"], ts, name="spin")
            pbar = m.addVars(["T1"], ts, name="pbar")
            u = m.addVars(["T1"], ts, vtype=gp.GRB.BINARY, name="u")
            pthermal = m.addVars(["T1"], ts, name="pthermal")
            cs = m.addVars([], ts, name="cs")
            sf = m.addVars(ts, name="sf")
            pos_m = m.addVars(["N1"], ts, name="pos_m")
            neg_m = m.addVars(["N1"], ts, name="neg_m")
            empty = gp.tupledict()
            c_r1 = system_constr.add_c_reserve_req_1(m, spin, cs, sf, ts, step_k, ["T1"], [], spin_req)
            c_r2 = system_constr.add_c_reserve_req_2(m, pbar, u, cs, sf, ts, step_k, ["T1"], {"T1": 5.0}, [], tot_dem, spin_req)
            c_fb = system_constr.add_c_flow_balance(
                m, pthermal, empty, empty, empty, empty, empty, empty,
                pos_m, neg_m, empty, empty, ts, step_k,
                ["T1"], [], [], [], [], ["N1"], {}, {"N1": ["T1"]}, {}, {},
                ["N1"], demand_df, 0.01, 0.01,
            )
            return c_r1, c_r2, c_fb

        r1_a, r2_a, fb_a = setup_sys(self.m1, step_k=1)
        self.m1.update()
        system_constr.update_c_reserve_req_1(r1_a, ts, 2, spin_req)
        system_constr.update_c_reserve_req_2(r2_a, ts, 2, tot_dem, spin_req)
        system_constr.update_c_flow_balance(fb_a, ts, 2, ["N1"], demand_df)
        self.m1.update()

        r1_b, r2_b, fb_b = setup_sys(self.m2, step_k=2)
        self.m2.update()

        for t in ts:
            self.assertAlmostEqual(r1_a[t].RHS, r1_b[t].RHS)
            self.assertAlmostEqual(r2_a[t].RHS, r2_b[t].RHS)
            self.assertAlmostEqual(fb_a[f"flowBal[N1,{t}]"].RHS, fb_b[f"flowBal[N1,{t}]"].RHS)


if __name__ == "__main__":
    unittest.main()
