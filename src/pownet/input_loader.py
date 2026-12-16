"""input_loader.py: CSV loading and parsing logic for PowNet SystemInput."""

from __future__ import annotations

from dataclasses import dataclass
import json
import os
from typing import TYPE_CHECKING

import gurobipy as gp
from gurobipy import GRB
import pandas as pd

if TYPE_CHECKING:
    from .input import SystemInput


DATE_COLS = frozenset({"year", "month", "day", "hour", "date", "datetime"})


@dataclass(frozen=True)
class NondispatchSpec:
    """Declarative specification for a non-dispatchable generator type."""

    unit_type: str
    csv_filename: str
    fuel_type: str
    capacity_group: str


NONDISPATCH_SPECS: tuple[NondispatchSpec, ...] = (
    NondispatchSpec("hydro", "hydropower.csv", "hydropower", "hydro"),
    NondispatchSpec("daily_hydro", "hydropower_daily.csv", "hydropower", "hydro"),
    NondispatchSpec("weekly_hydro", "hydropower_weekly.csv", "hydropower", "hydro"),
    NondispatchSpec("solar", "solar.csv", "solar", "solar"),
    NondispatchSpec("wind", "wind.csv", "wind", "wind"),
    NondispatchSpec("import", "import.csv", "import", "import"),
)


class CsvInputLoader:
    """Loads PowNet model CSV/JSON files from a model directory into SystemInput."""

    def __init__(self, model_dir: str) -> None:
        self.model_dir = model_dir
        self._csv_cache: dict[str, pd.DataFrame] = {}

    def _path(self, filename: str) -> str:
        return os.path.join(self.model_dir, filename)

    def read_csv(self, filename: str) -> pd.DataFrame:
        """Read a CSV file if it exists, caching the result for the loader's lifetime."""
        if filename in self._csv_cache:
            return self._csv_cache[filename]
        filepath = self._path(filename)
        if os.path.exists(filepath):
            df = pd.read_csv(filepath, header=0)
        else:
            df = pd.DataFrame()
        self._csv_cache[filename] = df
        return df

    def read_timeseries(self, filename: str, header_levels: int) -> pd.DataFrame:
        """Load a timeseries CSV with 1-based indexing and date columns removed."""
        filepath = self._path(filename)
        if header_levels == 0:
            timeseries = pd.read_csv(
                filepath,
                header=0,
                usecols=lambda col: col not in DATE_COLS,
            )
        else:
            timeseries = pd.read_csv(
                filepath,
                header=list(range(header_levels + 1)),
            ).drop(list(DATE_COLS), level=0, axis=1, errors="ignore")
        timeseries.index += 1
        return timeseries

    def check_and_read_timeseries(
        self, filename: str, header_levels: int
    ) -> pd.DataFrame:
        """Read a timeseries CSV if it exists, otherwise return an empty DataFrame."""
        if os.path.exists(self._path(filename)):
            return self.read_timeseries(filename, header_levels=header_levels)
        return pd.DataFrame()

    @staticmethod
    def _extract_column_pairs(df: pd.DataFrame) -> dict[str, str]:
        """Extract {unit_name: node_name} from a 2-level column MultiIndex."""
        return dict(df.columns.to_flat_index().tolist())

    def load_into(self, inputs: SystemInput) -> None:
        """Populate a SystemInput instance from all CSV/JSON files in model_dir."""
        self._csv_cache.clear()
        try:
            self.load_thermal(inputs)
            self.load_demand(inputs)
            self.load_nondispatch(inputs)
            self.load_transmission(inputs)
            self.load_system_requirements(inputs)
            self.load_unit_lists_and_topology(inputs)
            self.load_ess(inputs)
            self.load_contracts(inputs)
        finally:
            self._csv_cache.clear()

    def load_thermal(self, inputs: SystemInput) -> None:
        """Load thermal unit parameters and derated capacity timeseries."""
        thermal_unit_df = self.read_csv("thermal_unit.csv")
        if thermal_unit_df.empty:
            return

        thermal_unit_df = thermal_unit_df.set_index("name")

        inputs.thermal_unit_node = thermal_unit_df["node"].to_dict()
        inputs.thermal_fixed_cost = thermal_unit_df["fixed_cost"].to_dict()
        inputs.thermal_opex = thermal_unit_df["operation_cost"].to_dict()
        inputs.thermal_startup_cost = thermal_unit_df["startup_cost"].to_dict()
        inputs.thermal_heat_rate = thermal_unit_df["heat_rate"].to_dict()

        inputs.TD = thermal_unit_df["min_downtime"].to_dict()
        inputs.TU = thermal_unit_df["min_uptime"].to_dict()

        # Startup/shutdown ramp rates default to min_capacity; ramp up/down are symmetric
        inputs.SD = thermal_unit_df["min_capacity"].to_dict()
        inputs.SU = inputs.SD.copy()
        inputs.RD = thermal_unit_df["ramp_rate"].to_dict()
        inputs.RU = inputs.RD.copy()

        inputs.thermal_rated_capacity = thermal_unit_df["max_capacity"].to_dict()
        inputs.thermal_min_capacity = thermal_unit_df["min_capacity"].to_dict()

        inputs.thermal_derated_capacity = self.read_timeseries(
            "pownet_thermal_derated_capacity.csv", header_levels=0
        )
        inputs.fuelmap.update(thermal_unit_df["fuel_type"].to_dict())
        inputs.thermal_must_take_units = (
            thermal_unit_df.loc[thermal_unit_df["must_take"] == 1].index.tolist()
        )

    def load_demand(self, inputs: SystemInput) -> None:
        """Load demand timeseries and derived demand summaries."""
        inputs.demand = self.read_timeseries("demand_export.csv", header_levels=0)
        inputs.total_demand = inputs.demand.sum(axis=1)
        inputs.demand_nodes = inputs.demand.columns.tolist()
        inputs.max_demand_node = inputs.demand.max().idxmax()

    def load_nondispatch(self, inputs: SystemInput) -> None:
        """Load all non-dispatchable capacity timeseries, contracts, and must-take flags."""
        for spec in NONDISPATCH_SPECS:
            capacity_df = self.check_and_read_timeseries(
                spec.csv_filename, header_levels=1
            )
            unit_node_map = self._extract_column_pairs(capacity_df)
            if len(capacity_df.columns) >= 1:
                capacity_df.columns = capacity_df.columns.droplevel(1)

            inputs.fuelmap.update({k: spec.fuel_type for k in unit_node_map})
            setattr(inputs, f"{spec.unit_type}_capacity", capacity_df)
            setattr(inputs, f"{spec.unit_type}_unit_node", unit_node_map)

            if not capacity_df.empty:
                max_cap_dict = getattr(inputs, f"{spec.capacity_group}_max_capacity")
                max_cap_dict.update(capacity_df.max().to_dict())

        if os.path.exists(self._path("hydro_min_capacity.csv")):
            inputs.hydro_min_capacity = self.read_timeseries(
                "hydro_min_capacity.csv", header_levels=0
            )

        # Ensure hydro unit names do not repeat across hourly/daily/weekly formulations
        hydro_pairs = (
            ("hourly", inputs.hydro_unit_node, "daily", inputs.daily_hydro_unit_node),
            ("hourly", inputs.hydro_unit_node, "weekly", inputs.weekly_hydro_unit_node),
            (
                "daily",
                inputs.daily_hydro_unit_node,
                "weekly",
                inputs.weekly_hydro_unit_node,
            ),
        )
        for label_a, map_a, label_b, map_b in hydro_pairs:
            repeated = set(map_a).intersection(map_b)
            if repeated:
                raise ValueError(
                    f"PowNet: Found hydropower units to formulate with both "
                    f"{label_a} and {label_b} formulations: {repeated}"
                )

        # Check global generator name uniqueness across all types
        all_gen_list = list(inputs.thermal_unit_node)
        for spec in NONDISPATCH_SPECS:
            all_gen_list.extend(getattr(inputs, f"{spec.unit_type}_unit_node"))
        all_gen_set = set(all_gen_list)
        if len(all_gen_list) != len(all_gen_set):
            raise ValueError(
                "PowNet: Generator names cannot repeat across different types."
            )
        inputs.all_generators = all_gen_set

        # Load contracted capacities and must-take flags from nondispatch_unit.csv once
        nondispatch_df = self.read_csv("nondispatch_unit.csv")
        if nondispatch_df.empty:
            return

        indexed_nd = nondispatch_df.set_index("name")
        contracted_series = (
            indexed_nd["contracted_capacity"].astype(float).replace(-1, GRB.INFINITY)
        )
        must_take_series = indexed_nd["must_take"]

        for spec in NONDISPATCH_SPECS:
            unit_names = list(getattr(inputs, f"{spec.unit_type}_unit_node").keys())
            matched_contracted = contracted_series.reindex(unit_names).dropna().to_dict()
            getattr(inputs, f"{spec.capacity_group}_contracted_capacity").update(
                matched_contracted
            )
            setattr(
                inputs,
                f"{spec.unit_type}_must_take_units",
                [u for u in unit_names if must_take_series.get(u) == 1],
            )

    @staticmethod
    def _create_timeseries_of_edges(
        edges: gp.tuplelist, num_sim_hours: int, data, column_name: str
    ) -> pd.DataFrame:
        """Expand static edge values into an hourly MultiIndex DataFrame."""
        df = pd.DataFrame(
            data,
            index=pd.MultiIndex.from_tuples(edges, names=["source", "sink"]),
            columns=[column_name],
        ).T
        df = df.loc[df.index.repeat(num_sim_hours)].reset_index(drop=True)
        df.index += 1
        return df

    def load_transmission(self, inputs: SystemInput) -> None:
        """Load transmission topology, capacities, susceptance, locations, and cycle map."""
        transmission = self.read_csv("pownet_transmission.csv")

        if not transmission.empty:
            inputs.nodes = set(transmission.source).union(set(transmission.sink))
            inputs.edges = gp.tuplelist(
                transmission.set_index(["source", "sink"]).index.tolist()
            )
            inputs.susceptance = self._create_timeseries_of_edges(
                edges=inputs.edges,
                num_sim_hours=inputs.num_sim_hours,
                data=transmission.susceptance.values,
                column_name="susceptance",
            )
            inputs.line_capacity = self._create_timeseries_of_edges(
                edges=inputs.edges,
                num_sim_hours=inputs.num_sim_hours,
                data=transmission.line_capacity.values,
                column_name="line_capacity",
            )
            inputs.max_line_capacity = transmission["line_capacity"].max()
            inputs.rated_line_capacities = (
                transmission[["source", "sink", "line_capacity"]]
                .set_index(["source", "sink"])
                .to_dict()["line_capacity"]
            )

            try:
                inputs.line_locations = pd.read_csv(
                    self._path("transmission.csv"),
                    header=0,
                    usecols=[
                        "source",
                        "sink",
                        "source_lon",
                        "source_lat",
                        "sink_lon",
                        "sink_lat",
                    ],
                ).set_index(["source", "sink"])
            except ValueError as exc:
                error_msg = exc.args[0]
                if "columns expected but not found" not in error_msg:
                    raise ValueError(f"Unexpected error: {error_msg}") from exc

            if inputs.dc_opf == "kirchhoff":
                cycle_path = self._path("pownet_cycle_map.json")
                if os.path.exists(cycle_path):
                    with open(cycle_path, encoding="utf-8") as f:
                        inputs.cycle_map = json.load(f)
        else:
            if len(inputs.demand_nodes) != 1:
                raise ValueError(
                    "PowNet: When there is no transmission.csv, there must be only one demand node."
                )
            inputs.nodes = set(inputs.demand.columns)

    @staticmethod
    def load_system_requirements(inputs: SystemInput) -> None:
        """Compute system-wide spinning reserve requirement timeseries."""
        if inputs.spin_reserve_mw is not None:
            inputs.spin_requirement = pd.Series(
                inputs.spin_reserve_mw, index=range(1, inputs.num_sim_hours + 1)
            )
        else:
            inputs.spin_requirement = inputs.total_demand * inputs.spin_reserve_factor

    @staticmethod
    def load_unit_lists_and_topology(inputs: SystemInput) -> None:
        """Populate per-type unit lists and O(|V|+|G|) / O(|V|+|E|) node mappings."""
        inputs.thermal_units = list(inputs.thermal_unit_node.keys())
        inputs.hydro_units = (
            list(inputs.hydro_unit_node.keys())
            + list(inputs.daily_hydro_unit_node.keys())
            + list(inputs.weekly_hydro_unit_node.keys())
        )
        inputs.solar_units = list(inputs.solar_unit_node.keys())
        inputs.wind_units = list(inputs.wind_unit_node.keys())
        inputs.import_units = list(inputs.import_unit_node.keys())

        inputs.node_generator = {node: [] for node in inputs.nodes}
        for unit_node_dict in (
            inputs.thermal_unit_node,
            *(getattr(inputs, f"{spec.unit_type}_unit_node") for spec in NONDISPATCH_SPECS),
        ):
            for unit, node in unit_node_dict.items():
                if node in inputs.node_generator:
                    inputs.node_generator[node].append(unit)

        inputs.node_edge = {node: [] for node in inputs.nodes}
        for edge in inputs.edges:
            src, dst = edge
            if src in inputs.node_edge:
                inputs.node_edge[src].append(edge)
            if dst in inputs.node_edge and dst != src:
                inputs.node_edge[dst].append(edge)

    def load_ess(self, inputs: SystemInput) -> None:
        """Load energy storage system parameters, attachments, and derated capacity."""
        ess_df = self.read_csv("energy_storage.csv")
        if ess_df.empty:
            return

        for col in ("charge_efficiency", "discharge_efficiency", "self_discharge_rate"):
            if not 0 <= ess_df[col].min() <= ess_df[col].max() <= 1:
                raise ValueError(f"PowNet: {col} must be between 0 and 1.")

        if not (ess_df["min_capacity"] <= ess_df["max_capacity"]).all():
            raise ValueError(
                "PowNet: Min capacity must be less than or equal to max capacity."
            )

        ess_df = ess_df.set_index("name")

        inputs.ess_max_charge = ess_df["max_charge"].to_dict()
        inputs.ess_max_discharge = ess_df["max_discharge"].to_dict()
        inputs.ess_max_capacity = ess_df["max_capacity"].to_dict()
        inputs.ess_min_capacity = ess_df["min_capacity"].to_dict()
        inputs.ess_charge_efficiency = ess_df["charge_efficiency"].to_dict()
        inputs.ess_discharge_efficiency = ess_df["discharge_efficiency"].to_dict()
        inputs.ess_self_discharge_rate = ess_df["self_discharge_rate"].to_dict()

        inputs.ess_unit_attach = ess_df["attach_to"].to_dict()
        attachment_targets = (
            (inputs.hydro_unit_node, inputs.ess_hydro_units),
            (inputs.daily_hydro_unit_node, inputs.ess_daily_hydro_units),
            (inputs.weekly_hydro_unit_node, inputs.ess_weekly_hydro_units),
            (inputs.solar_unit_node, inputs.ess_solar_units),
            (inputs.wind_unit_node, inputs.ess_wind_units),
            (inputs.thermal_unit_node, inputs.ess_thermal_units),
            # Lowest priority so storage attached to a generator is matched before a node
            (inputs.nodes, inputs.ess_substation_units),
        )
        for unit, attached in inputs.ess_unit_attach.items():
            inputs.ess_attach_unit.setdefault(attached, []).append(unit)
            for target_collection, group_dict in attachment_targets:
                if attached in target_collection:
                    group_dict[attached] = inputs.ess_attach_unit[attached]
                    break

        inputs.storage_units = list(inputs.ess_unit_attach.keys())
        inputs.ess_derated_capacity = self.read_timeseries(
            "pownet_ess_derated_capacity.csv", header_levels=0
        )

    def load_contracts(self, inputs: SystemInput) -> None:
        """Load unit-to-contract mappings and hourly contract costs."""
        thermal_df = self.read_csv("thermal_unit.csv")
        if not thermal_df.empty:
            inputs.fuel_contracts = thermal_df.set_index("name")[
                "fuel_contract"
            ].to_dict()

        nondispatch_df = self.read_csv("nondispatch_unit.csv")
        if not nondispatch_df.empty:
            inputs.nondispatch_contracts = nondispatch_df.set_index("name")[
                "contract"
            ].to_dict()

        ess_df = self.read_csv("energy_storage.csv")
        if not ess_df.empty:
            inputs.ess_contracts = ess_df.set_index("name")["cost_contract"].to_dict()

        contract_costs_df = self.check_and_read_timeseries(
            "contract_cost.csv", header_levels=0
        )
        if len(contract_costs_df) not in (0, inputs.num_sim_hours):
            raise ValueError(
                f"PowNet: Marginal cost timeseries must be of length {inputs.num_sim_hours}."
            )

        inputs.contract_costs = (
            contract_costs_df.unstack().to_dict()
            if not contract_costs_df.empty
            else {}
        )
