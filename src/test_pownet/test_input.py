"""test_input.py: Unit tests for SystemInput loading, validation, and updates."""

import os
import tempfile
import unittest
from unittest.mock import patch

import pandas as pd

from pownet.input import SystemInput
from pownet.input_models import EdgeTimeSeries, SimulationConfig
from pownet.input_validator import InputValidator


def _write_csv(folder: str, filename: str, content: str) -> None:
    with open(os.path.join(folder, filename), "w", encoding="utf-8") as f:
        f.write(content.lstrip("\n"))


class TestSystemInput(unittest.TestCase):
    """Tests for SystemInput CSV loading, validation, and bug-fix regressions."""

    def _create_minimal_model(
        self,
        root: str,
        model_name: str = "tiny",
        num_days: int = 1,
        with_ess: bool = False,
        multiple_ess_same_target: bool = False,
        with_weekly_hydro: bool = False,
    ) -> str:
        model_dir = os.path.join(root, model_name)
        os.makedirs(model_dir, exist_ok=True)
        hours = num_days * 24

        # Demand: NodeA peaks early at 500 MW; NodeB peaks late at 100 MW
        demand_rows = ["year,month,day,hour,NodeA,NodeB"]
        for h in range(1, hours + 1):
            node_a = 500.0 if h == 2 else 200.0
            node_b = 100.0 if h == hours else 50.0
            demand_rows.append(f"2020,1,1,{h},{node_a},{node_b}")
        _write_csv(model_dir, "demand_export.csv", "\n".join(demand_rows) + "\n")

        # Transmission (raw + processed)
        _write_csv(
            model_dir,
            "transmission.csv",
            "source,sink\nNodeA,NodeB\n",
        )
        _write_csv(
            model_dir,
            "pownet_transmission.csv",
            "source,sink,susceptance,line_capacity\nNodeA,NodeB,10.0,600.0\n",
        )

        # Thermal unit
        _write_csv(
            model_dir,
            "thermal_unit.csv",
            (
                "name,node,fuel_type,fuel_contract,max_capacity,min_capacity,"
                "fixed_cost,operation_cost,startup_cost,heat_rate,"
                "min_downtime,min_uptime,ramp_rate,must_take\n"
                "T1,NodeA,gas,gas_c,400.0,50.0,10.0,20.0,100.0,8.0,2,2,100.0,0\n"
            ),
        )
        derate_rows = ["hour,T1"] + [f"{h},400.0" for h in range(1, hours + 1)]
        _write_csv(
            model_dir,
            "pownet_thermal_derated_capacity.csv",
            "\n".join(derate_rows) + "\n",
        )

        # Solar unit (2-level header: unit name, node)
        solar_rows = ["hour,S1", "hour,NodeB"] + [
            f"{h},80.0" for h in range(1, hours + 1)
        ]
        _write_csv(model_dir, "solar.csv", "\n".join(solar_rows) + "\n")

        nondispatch_lines = [
            "name,contract,contracted_capacity,must_take",
            "S1,solar_c,-1,1",
        ]
        if with_weekly_hydro:
            wh_rows = ["day,WH1", "day,NodeA"] + [
                f"{d},150.0" for d in range(1, num_days + 1)
            ]
            _write_csv(model_dir, "hydropower_weekly.csv", "\n".join(wh_rows) + "\n")
            hmin_rows = ["day,WH1"] + [f"{d},20.0" for d in range(1, num_days + 1)]
            _write_csv(model_dir, "hydro_min_capacity.csv", "\n".join(hmin_rows) + "\n")
            nondispatch_lines.append("WH1,hydro_c,150.0,0")

        _write_csv(
            model_dir, "nondispatch_unit.csv", "\n".join(nondispatch_lines) + "\n"
        )

        # Contract costs
        cost_cols = ["hour", "gas_c", "solar_c"]
        if with_weekly_hydro:
            cost_cols.append("hydro_c")
        if with_ess:
            cost_cols.append("ess_c")
        cost_rows = [",".join(cost_cols)]
        for h in range(1, hours + 1):
            vals = [str(h), "5.0", "0.0"]
            if with_weekly_hydro:
                vals.append("1.0")
            if with_ess:
                vals.append("2.0")
            cost_rows.append(",".join(vals))
        _write_csv(model_dir, "contract_cost.csv", "\n".join(cost_rows) + "\n")

        if with_ess:
            ess_lines = [
                "name,attach_to,cost_contract,max_charge,max_discharge,"
                "max_capacity,min_capacity,charge_efficiency,discharge_efficiency,"
                "self_discharge_rate",
                "E1,NodeA,ess_c,50.0,50.0,200.0,10.0,0.9,0.9,0.01",
            ]
            ess_derate_cols = ["hour", "E1"]
            if multiple_ess_same_target:
                ess_lines.append(
                    "E2,NodeA,ess_c,40.0,40.0,150.0,10.0,0.9,0.9,0.01"
                )
                ess_derate_cols.append("E2")
            _write_csv(model_dir, "energy_storage.csv", "\n".join(ess_lines) + "\n")
            ess_derate_rows = [",".join(ess_derate_cols)]
            for h in range(1, hours + 1):
                row = [str(h), "200.0"]
                if multiple_ess_same_target:
                    row.append("150.0")
                ess_derate_rows.append(",".join(row))
            _write_csv(
                model_dir,
                "pownet_ess_derated_capacity.csv",
                "\n".join(ess_derate_rows) + "\n",
            )

        return model_dir

    def test_max_demand_node_selects_highest_peak_not_latest_hour(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            self._create_minimal_model(tmpdir)
            inputs = SystemInput(
                input_folder=tmpdir,
                model_name="tiny",
                year=2020,
                sim_horizon=24,
                num_sim_days=1,
            )
            inputs.load_and_check_data()
            # NodeA peaks at 500 MW (hour 2); NodeB peaks at 100 MW (hour 24)
            self.assertEqual(inputs.max_demand_node, "NodeA")

    def test_multiple_ess_attached_to_same_target_passes_validation(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            self._create_minimal_model(
                tmpdir, with_ess=True, multiple_ess_same_target=True
            )
            inputs = SystemInput(
                input_folder=tmpdir,
                model_name="tiny",
                year=2020,
                sim_horizon=24,
                num_sim_days=1,
            )
            inputs.load_and_check_data()
            self.assertEqual(inputs.ess_substation_units["NodeA"], ["E1", "E2"])
            self.assertEqual(inputs.storage_units, ["E1", "E2"])

    def test_missing_optional_csvs_keep_contract_dicts(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            self._create_minimal_model(tmpdir, with_ess=False)
            inputs = SystemInput(
                input_folder=tmpdir,
                model_name="tiny",
                year=2020,
                sim_horizon=24,
                num_sim_days=1,
            )
            inputs.load_and_check_data()
            self.assertIsInstance(inputs.ess_contracts, dict)
            self.assertEqual(inputs.ess_contracts, {})
            contracts = inputs.get_unit_contracts()
            self.assertEqual(contracts, {"T1": "gas_c", "S1": "solar_c"})

    def test_weekly_hydro_max_capacity_and_min_capacity_indexing(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            self._create_minimal_model(tmpdir, with_weekly_hydro=True)
            inputs = SystemInput(
                input_folder=tmpdir,
                model_name="tiny",
                year=2020,
                sim_horizon=24,
                num_sim_days=1,
            )
            inputs.load_and_check_data()
            self.assertIn("WH1", inputs.hydro_max_capacity)
            self.assertEqual(inputs.hydro_max_capacity["WH1"], 150.0)
            # hydro_min_capacity should be 1-based and drop date/day columns
            self.assertEqual(list(inputs.hydro_min_capacity.index), [1])
            self.assertEqual(list(inputs.hydro_min_capacity.columns), ["WH1"])
            # update_capacity should support weekly_hydro
            updated = inputs.weekly_hydro_capacity * 0.5
            inputs.update_capacity(updated, "weekly_hydro")
            self.assertEqual(inputs.weekly_hydro_capacity.loc[1, "WH1"], 75.0)

    def test_thermal_unit_on_invalid_node_raises_value_error(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            model_dir = self._create_minimal_model(tmpdir)
            _write_csv(
                model_dir,
                "thermal_unit.csv",
                (
                    "name,node,fuel_type,fuel_contract,max_capacity,min_capacity,"
                    "fixed_cost,operation_cost,startup_cost,heat_rate,"
                    "min_downtime,min_uptime,ramp_rate,must_take\n"
                    "T1,GhostNode,gas,gas_c,400.0,50.0,10.0,20.0,100.0,8.0,2,2,100.0,0\n"
                ),
            )
            inputs = SystemInput(
                input_folder=tmpdir,
                model_name="tiny",
                year=2020,
                sim_horizon=24,
                num_sim_days=1,
            )
            with self.assertRaisesRegex(ValueError, "Thermal units must be connected"):
                inputs.load_and_check_data()

    def test_csv_files_are_read_at_most_once_during_load(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            self._create_minimal_model(tmpdir, with_ess=True)
            read_files: list[str] = []
            real_read_csv = pd.read_csv

            def tracking_read_csv(filepath_or_buffer, *args, **kwargs):
                read_files.append(os.path.basename(str(filepath_or_buffer)))
                return real_read_csv(filepath_or_buffer, *args, **kwargs)

            inputs = SystemInput(
                input_folder=tmpdir,
                model_name="tiny",
                year=2020,
                sim_horizon=24,
                num_sim_days=1,
            )
            with patch("pownet.input_loader.pd.read_csv", side_effect=tracking_read_csv):
                inputs.load_and_check_data()

            for filename in (
                "thermal_unit.csv",
                "nondispatch_unit.csv",
                "energy_storage.csv",
            ):
                self.assertEqual(
                    read_files.count(filename),
                    1,
                    f"Expected {filename} to be read once, got {read_files.count(filename)}",
                )

    def test_contract_costs_and_topology_mappings(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            self._create_minimal_model(tmpdir, with_ess=True)
            inputs = SystemInput(
                input_folder=tmpdir,
                model_name="tiny",
                year=2020,
                sim_horizon=24,
                num_sim_days=1,
            )
            inputs.load_and_check_data()
            self.assertEqual(inputs.contract_costs[("gas_c", 1)], 5.0)
            self.assertEqual(inputs.contract_costs[("solar_c", 24)], 0.0)
            self.assertEqual(inputs.contract_costs[("ess_c", 12)], 2.0)
            self.assertEqual(inputs.node_generator["NodeA"], ["T1"])
            self.assertEqual(inputs.node_generator["NodeB"], ["S1"])
            self.assertEqual(inputs.node_edge["NodeA"], [("NodeA", "NodeB")])
            self.assertEqual(inputs.node_edge["NodeB"], [("NodeA", "NodeB")])
            self.assertEqual(inputs.max_line_capacity, 600.0)

    def test_simulation_config_validation_and_from_config(self):
        with self.assertRaisesRegex(ValueError, "Line flow must be either"):
            SimulationConfig(
                input_folder=".", model_name="m", year=2020, sim_horizon=24, dc_opf="ac"
            )
        with self.assertRaisesRegex(ValueError, "Simulation horizon"):
            SimulationConfig(
                input_folder=".", model_name="m", year=2020, sim_horizon=12
            )
        with self.assertRaisesRegex(ValueError, "Generation loss factor"):
            SimulationConfig(
                input_folder=".",
                model_name="m",
                year=2020,
                sim_horizon=24,
                gen_loss_factor=1.5,
            )

        with tempfile.TemporaryDirectory() as tmpdir:
            self._create_minimal_model(tmpdir)
            cfg = SimulationConfig(
                input_folder=tmpdir,
                model_name="tiny",
                year=2020,
                sim_horizon=24,
                num_sim_days=1,
            )
            inputs = SystemInput.from_config(cfg)
            inputs.load_and_check_data()
            self.assertEqual(inputs.config, cfg)
            self.assertEqual(inputs.num_sim_hours, 24)
            self.assertEqual(inputs.max_demand_node, "NodeA")

    def test_input_validator_collects_multiple_errors(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            self._create_minimal_model(tmpdir)
            inputs = SystemInput(
                input_folder=tmpdir,
                model_name="tiny",
                year=2020,
                sim_horizon=24,
                num_sim_days=1,
            )
            inputs.load_data()
            # Introduce two independent validation errors
            inputs.solar_capacity.iloc[0, 0] = -5.0
            inputs.spin_reserve_mw = 99999.0

            errors = InputValidator.collect_errors(inputs)
            self.assertEqual(len(errors), 2)
            self.assertTrue(any("solar_capacity must be non-negative" in e for e in errors))
            self.assertTrue(any("Spin reserve cannot be larger" in e for e in errors))

            with self.assertRaisesRegex(ValueError, "failed with 2 errors"):
                inputs.check_data()

    def test_domain_dataclasses_and_property_shims_stay_in_sync(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            self._create_minimal_model(tmpdir, with_ess=True, with_weekly_hydro=True)
            inputs = SystemInput(
                input_folder=tmpdir,
                model_name="tiny",
                year=2020,
                sim_horizon=24,
                num_sim_days=1,
            )
            inputs.load_and_check_data()

            # Sub-models and legacy flat attributes reference the same data
            self.assertEqual(inputs.thermal.units, ["T1"])
            self.assertIs(inputs.thermal_units, inputs.thermal.units)
            self.assertEqual(inputs.storage.units, ["E1"])
            self.assertIs(inputs.storage_units, inputs.storage.units)
            self.assertEqual(inputs.demand_data.max_demand_node, "NodeA")
            self.assertEqual(inputs.nondispatch["solar"].units, ["S1"])
            self.assertIs(inputs.solar_capacity, inputs.nondispatch["solar"].capacity)
            self.assertEqual(inputs.network.max_line_capacity, 600.0)
            self.assertEqual(
                inputs.contracts.all_unit_contracts(), inputs.get_unit_contracts()
            )

    def test_static_transmission_edge_timeseries_behavior(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            self._create_minimal_model(tmpdir, num_days=2)
            inputs = SystemInput(
                input_folder=tmpdir,
                model_name="tiny",
                year=2020,
                sim_horizon=24,
                num_sim_days=2,
            )
            inputs.load_and_check_data()

            self.assertIsInstance(inputs.line_capacity, EdgeTimeSeries)
            self.assertIsInstance(inputs.susceptance, EdgeTimeSeries)
            self.assertTrue(inputs.line_capacity.is_static)
            self.assertEqual(len(inputs.line_capacity), 48)
            self.assertIn(("NodeA", "NodeB"), inputs.susceptance.columns)
            # Both DataFrame-style .loc and typed NetworkData accessors work
            self.assertEqual(inputs.line_capacity.loc[1, ("NodeA", "NodeB")], 600.0)
            self.assertEqual(inputs.line_capacity.loc[48, ("NodeA", "NodeB")], 600.0)
            self.assertEqual(
                inputs.network.get_susceptance(("NodeA", "NodeB"), 24), 10.0
            )
            # Materializing a DataFrame on demand produces 1-based 48-row DataFrame
            df = inputs.line_capacity.to_dataframe()
            self.assertEqual(df.shape, (48, 1))
            self.assertEqual(df.loc[48, ("NodeA", "NodeB")], 600.0)

            # Negative static susceptance is caught by InputValidator
            inputs.susceptance = EdgeTimeSeries.from_static(
                {("NodeA", "NodeB"): -1.0}, num_hours=48
            )
            with self.assertRaisesRegex(ValueError, "susceptance must be non-negative"):
                inputs.check_data()


if __name__ == "__main__":
    unittest.main()
