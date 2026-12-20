from unittest.mock import MagicMock
import unittest
import pandas as pd

from pownet.core.record import SystemRecord
from pownet.data_utils import (
    calc_remaining_on_duration,
    calc_remaining_off_duration,
    get_capacity_value,
    parse_flow_variables,
    parse_lmp,
    parse_node_variables,
    parse_syswide_variables,
)
from pownet.input_models import SimulationConfig


class TestCalcMinOnlineDuration1(unittest.TestCase):

    def test_startup_within_horizon(self):
        """Test case where a unit has a startup within the simulation horizon.
        - Simulation horizon of 10 hours.
        - A minimum online duration (TU) of 3 hours
        - Latest start at hour 8.
        - The remaining minimum online duration is 0.
        """
        solution = pd.DataFrame(
            {
                "node": ["Unit1"] * 10 + ["Unit2"] * 10,
                "timestep": [x for x in range(1, 11)] + [x for x in range(1, 11)],
                "value": [0, 0, 0, 1, 1, 0, 0, 1, 0, 0]
                + [0, 0, 0, 0, 0, 0, 0, 0, 0, 0],
                "vartype": ["startup"] * 10 + ["shutdown"] * 10,
            }
        )
        sim_horizon = 10
        thermal_units = ["Unit1"]
        TU = {"Unit1": 3}

        expected_output = {
            "Unit1": 0,
        }  # Unit1 started recently, Unit2 has some time left
        result = calc_remaining_on_duration(solution, sim_horizon, thermal_units, TU)
        self.assertEqual(result, expected_output)

    def test_startup_outside_horizon(self):
        """Test case where a unit has a startup within the simulation horizon.

        Unit1
        -------
        - A minimum online duration (TU) of 5 hours
        - Latest start at hour 8.
        - The remaining minimum online duration is 2.

        Unit2
        -------
        - A minimum online duration (TU) of 2 hours
        - Latest start at hour 10.
        - The remaining minimum online duration is 1.


        """
        solution = pd.DataFrame(
            {
                "node": ["Unit1"] * 10 + ["Unit2"] * 10,
                "timestep": [x for x in range(1, 11)] + [x for x in range(1, 11)],
                "value": [0, 0, 0, 1, 1, 0, 0, 1, 0, 0]
                + [0, 0, 0, 0, 0, 0, 0, 0, 0, 1],
                "vartype": ["startup"] * 20,
            }
        )
        sim_horizon = 10
        thermal_units = ["Unit1", "Unit2"]
        TU = {"Unit1": 5, "Unit2": 2}

        expected_output = {
            "Unit1": 2,
            "Unit2": 1,
        }  # Unit1 started recently, Unit2 has some time left
        result = calc_remaining_on_duration(solution, sim_horizon, thermal_units, TU)
        self.assertEqual(result, expected_output)


class TestCalcMinOnlineDuration2(unittest.TestCase):

    def test_shutdown_within_horizon(self):
        """Test case where a unit has a shutdown within the simulation horizon.
        - Simulation horizon of 10 hours.
        - A minimum offline duration (TD) of 1 hours
        - Latest shutdown at hour 10.
        - The remaining minimum offline duration is 0.
        """
        solution = pd.DataFrame(
            {
                "node": ["Unit1"] * 10 + ["Unit2"] * 10,
                "timestep": [x for x in range(1, 11)] + [x for x in range(1, 11)],
                "value": [0, 0, 0, 1, 1, 0, 0, 1, 1, 1]
                + [0, 0, 0, 0, 0, 0, 0, 0, 0, 0],
                "vartype": ["dummy_var"] * 10 + ["shutdown"] * 10,
            }
        )
        sim_horizon = 10
        thermal_units = ["Unit2"]  # Only test for Unit2
        TD = {"Unit2": 1}

        expected_output = {
            "Unit2": 0,
        }  # Unit1 started recently, Unit2 has some time left
        result = calc_remaining_off_duration(solution, sim_horizon, thermal_units, TD)
        self.assertEqual(result, expected_output)

    def test_shutdown_outside_horizon(self):
        """Test case where a unit has a shutdown within the simulation horizon.

        Unit1
        -------
        - A minimum offline duration (TD) of 5 hours
        - Latest shutdown at hour 6.
        - The remaining minimum offline duration is 0.

        Unit2
        -------
        - A minimum offline duration (TD) of 2 hours
        - Latest shutdown at hour 10.
        - The remaining minimum offline duration is 1.


        """
        solution = pd.DataFrame(
            {
                "node": ["Unit1"] * 10 + ["Unit2"] * 10,
                "timestep": [x for x in range(1, 11)] + [x for x in range(1, 11)],
                "value": [0, 0, 0, 0, 0, 1, 0, 0, 0, 0]
                + [0, 0, 0, 0, 0, 0, 0, 0, 0, 1],
                "vartype": ["shutdown"] * 20,
            }
        )
        sim_horizon = 10
        thermal_units = ["Unit1", "Unit2"]
        TD = {"Unit1": 5, "Unit2": 2}

        expected_output = {
            "Unit1": 0,
            "Unit2": 1,
        }
        result = calc_remaining_off_duration(solution, sim_horizon, thermal_units, TD)
        self.assertEqual(result, expected_output)


class TestHoursPerStepParsingAndRecord(unittest.TestCase):
    """Verify rolling horizon (lookahead > 24h) and uniform block horizon indexing."""

    def _build_solution(self, sim_horizon: int) -> pd.DataFrame:
        rows = []
        for t in range(1, sim_horizon + 1):
            rows.append({"varname": f"vpower[G1,{t}]", "value": float(t)})
            rows.append({"varname": f"status[G1,{t}]", "value": 1.0})
            rows.append({"varname": f"startup[G1,{t}]", "value": 1.0 if t == 1 else 0.0})
            rows.append({"varname": f"shutdown[G1,{t}]", "value": 0.0})
            rows.append({"varname": f"charge_state[ESS1,{t}]", "value": float(t * 10)})
            rows.append({"varname": f"flow_fwd[A,B,{t}]", "value": float(t)})
            rows.append({"varname": f"spin_shortfall[{t}]", "value": 0.0})
        return pd.DataFrame(rows)

    def _build_lmp(self, sim_horizon: int) -> dict[str, float]:
        return {f"flowBal[A,{t}]": float(50 + t) for t in range(1, sim_horizon + 1)}

    def _mock_inputs(self, sim_horizon: int, hours_per_step: int) -> MagicMock:
        inputs = MagicMock()
        inputs.sim_horizon = sim_horizon
        inputs.hours_per_step = hours_per_step
        inputs.thermal_units = ["G1"]
        inputs.TU = {"G1": 2}
        inputs.TD = {"G1": 2}
        return inputs

    def test_rolling_horizon_72h_keeps_contiguous_24h_steps(self):
        """72h optimization window advancing 24h/step must record contiguous hours 1..72."""
        inputs = self._mock_inputs(sim_horizon=72, hours_per_step=24)
        record = SystemRecord(inputs)

        for step_k in (1, 2, 3):
            sol = self._build_solution(sim_horizon=72)
            lmp = self._build_lmp(sim_horizon=72)
            record.keep(runtime=0.1, objval=100.0, solution=sol, step_k=step_k, lmp=lmp)

            # Initial conditions must come from timestep == 24 (end of committed window)
            self.assertEqual(record.current_p["G1"], 24.0)
            self.assertEqual(record.current_charge_state["ESS1"], 240.0)

        vpower_hours = sorted(
            record.node_vars[record.node_vars["vartype"] == "vpower"]["hour"].tolist()
        )
        flow_hours = sorted(record.flow_vars["hour"].tolist())
        sys_hours = sorted(record.syswide_vars["hour"].tolist())
        lmp_hours = sorted(record.lmp_df["hour"].tolist())

        expected_hours = list(range(1, 73))
        self.assertEqual(vpower_hours, expected_hours)
        self.assertEqual(flow_hours, expected_hours)
        self.assertEqual(sys_hours, expected_hours)
        self.assertEqual(lmp_hours, expected_hours)

    def test_block_horizon_48h_keeps_all_block_hours_and_end_state(self):
        """48h uniform block horizon (hours_per_step == sim_horizon) records 1..96 across 2 blocks."""
        inputs = self._mock_inputs(sim_horizon=48, hours_per_step=48)
        record = SystemRecord(inputs)

        for step_k in (1, 2):
            sol = self._build_solution(sim_horizon=48)
            lmp = self._build_lmp(sim_horizon=48)
            record.keep(runtime=0.1, objval=100.0, solution=sol, step_k=step_k, lmp=lmp)

            # Initial conditions must come from timestep == 48 (end of block)
            self.assertEqual(record.current_p["G1"], 48.0)
            self.assertEqual(record.current_charge_state["ESS1"], 480.0)

        expected_hours = list(range(1, 97))
        self.assertEqual(
            sorted(record.node_vars[record.node_vars["vartype"] == "vpower"]["hour"].tolist()),
            expected_hours,
        )
        self.assertEqual(sorted(record.flow_vars["hour"].tolist()), expected_hours)
        self.assertEqual(sorted(record.syswide_vars["hour"].tolist()), expected_hours)
        self.assertEqual(sorted(record.lmp_df["hour"].tolist()), expected_hours)

    def test_get_capacity_value_with_block_hours_per_step(self):
        cap_df = pd.DataFrame({"G1": list(range(1, 241))}, index=range(1, 241))
        # Step 2 of a 120h block, t=1 -> absolute hour 121
        self.assertEqual(
            get_capacity_value(t=1, unit="G1", step_k=2, capacity_df=cap_df, hours_per_step=120),
            121,
        )
        # Step 2 of a 24h rolling horizon, t=1 -> absolute hour 25
        self.assertEqual(
            get_capacity_value(t=1, unit="G1", step_k=2, capacity_df=cap_df, hours_per_step=24),
            25,
        )

    def test_simulation_config_hours_per_step_validation(self):
        # Valid rolling horizon (72h window, 24h step) and block horizon (120h window, 120h step)
        SimulationConfig(input_folder=".", model_name="m", year=2020, sim_horizon=72, hours_per_step=24)
        SimulationConfig(input_folder=".", model_name="m", year=2020, sim_horizon=120, hours_per_step=120)

        # Invalid: not a multiple of 24
        with self.assertRaises(ValueError):
            SimulationConfig(input_folder=".", model_name="m", year=2020, sim_horizon=48, hours_per_step=12)

        # Invalid: exceeds sim_horizon
        with self.assertRaises(ValueError):
            SimulationConfig(input_folder=".", model_name="m", year=2020, sim_horizon=24, hours_per_step=48)


if __name__ == "__main__":
    unittest.main()
