"""input_validator.py: Consolidated validation rules for SystemInput."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pandas as pd

from .input_models import EdgeTimeSeries

if TYPE_CHECKING:
    from .input import SystemInput


HOURLY_CAPACITY_ATTRS = (
    "solar_capacity",
    "wind_capacity",
    "import_capacity",
    "hydro_capacity",
    "susceptance",
    "line_capacity",
)

NODE_UNIT_GROUPS = (
    ("thermal_unit_node", "Thermal units"),
    ("hydro_unit_node", "Hydropower units"),
    ("daily_hydro_unit_node", "Daily hydropower units"),
    ("weekly_hydro_unit_node", "Weekly hydropower units"),
    ("solar_unit_node", "Solar units"),
    ("wind_unit_node", "Wind units"),
    ("import_unit_node", "Import units"),
)


class InputValidator:
    """Validates a populated SystemInput instance and reports all consistency errors."""

    @classmethod
    def validate(cls, inputs: SystemInput) -> None:
        """Run all validation checks, raising ValueError if any fail."""
        errors = cls.collect_errors(inputs)
        if len(errors) == 1:
            raise ValueError(errors[0])
        if errors:
            bullet_list = "\n".join(f"- {err}" for err in errors)
            raise ValueError(
                f"PowNet: Input validation failed with {len(errors)} errors:\n{bullet_list}"
            )

    @classmethod
    def collect_errors(cls, inputs: SystemInput) -> list[str]:
        """Return a list of all validation error messages without raising."""
        errors: list[str] = []
        cls._check_config(inputs, errors)
        cls._check_node_connectivity(inputs, errors)
        cls._check_timeseries_lengths(inputs, errors)
        cls._check_non_negative_capacities(inputs, errors)
        cls._check_thermal_derated_capacity(inputs, errors)
        cls._check_spin_reserve(inputs, errors)
        cls._check_unit_counts_and_topology(inputs, errors)
        cls._check_name_uniqueness(inputs, errors)
        cls._check_ess_attachments(inputs, errors)
        return errors

    @staticmethod
    def _check_config(inputs: SystemInput, errors: list[str]) -> None:
        try:
            inputs.config.validate()
        except ValueError as exc:
            errors.append(str(exc))

    @staticmethod
    def _check_node_connectivity(inputs: SystemInput, errors: list[str]) -> None:
        if not set(inputs.demand_nodes).issubset(inputs.nodes):
            errors.append(
                f"PowNet: Demand nodes must be connected to the grid: "
                f"{set(inputs.demand_nodes) - inputs.nodes}"
            )

        for attr, label in NODE_UNIT_GROUPS:
            unit_nodes = set(getattr(inputs, attr).values())
            if not unit_nodes.issubset(inputs.nodes):
                errors.append(
                    f"PowNet: {label} must be connected to the grid: "
                    f"{unit_nodes - inputs.nodes}"
                )

    @staticmethod
    def _check_timeseries_lengths(inputs: SystemInput, errors: list[str]) -> None:
        if len(inputs.demand) != inputs.num_sim_hours:
            errors.append(
                f"PowNet: Demand timeseries must be of length "
                f"{inputs.num_sim_hours} but got {len(inputs.demand)}."
            )

        for attr in HOURLY_CAPACITY_ATTRS:
            temp_df = getattr(inputs, attr)
            if (not temp_df.empty) and (len(temp_df) != inputs.num_sim_hours):
                errors.append(
                    f"PowNet: {attr} must be of length {inputs.num_sim_hours} "
                    f"but got {len(temp_df)}."
                )

        if len(inputs.daily_hydro_capacity) not in (0, inputs.num_sim_days):
            errors.append(
                f"PowNet: Daily hydropower timeseries must be of length "
                f"{inputs.num_sim_days}."
            )

        if len(inputs.weekly_hydro_capacity) not in (0, inputs.num_sim_days):
            errors.append(
                f"PowNet: Weekly hydropower timeseries must be of length "
                f"{inputs.num_sim_days}."
            )

    @staticmethod
    def _check_non_negative_capacities(inputs: SystemInput, errors: list[str]) -> None:
        for attr in HOURLY_CAPACITY_ATTRS:
            temp = getattr(inputs, attr)
            if isinstance(temp, EdgeTimeSeries):
                if temp.has_negative():
                    errors.append(f"PowNet: {attr} must be non-negative.")
            elif (not temp.empty) and (temp < 0).any().any():
                errors.append(f"PowNet: {attr} must be non-negative.")

    @staticmethod
    def _check_thermal_derated_capacity(inputs: SystemInput, errors: list[str]) -> None:
        if inputs.thermal_derated_capacity.empty:
            return
        min_cap_series = pd.Series(inputs.thermal_min_capacity)
        if not (inputs.thermal_derated_capacity >= min_cap_series).all().all():
            units_below_min_capacity = (
                inputs.thermal_derated_capacity[
                    inputs.thermal_derated_capacity < min_cap_series
                ]
                .stack()
                .index.tolist()
            )
            errors.append(
                "PowNet: The derated capacity of thermal units must be above "
                f"the minimum capacity:\n{units_below_min_capacity}"
            )

    @staticmethod
    def _check_spin_reserve(inputs: SystemInput, errors: list[str]) -> None:
        if inputs.spin_reserve_mw is not None:
            if (inputs.spin_reserve_mw > inputs.total_demand).any():
                errors.append(
                    "PowNet: Spin reserve cannot be larger than demand at any time."
                )

    @staticmethod
    def _check_unit_counts_and_topology(inputs: SystemInput, errors: list[str]) -> None:
        number_of_non_fossil_generators = len(
            inputs.hydro_unit_node
            | inputs.daily_hydro_unit_node
            | inputs.weekly_hydro_unit_node
            | inputs.solar_unit_node
            | inputs.wind_unit_node
            | inputs.import_unit_node
        )

        if len(inputs.nondispatch_contracts) != number_of_non_fossil_generators:
            errors.append(
                "PowNet: The number of non-dispatchable contracts must equal "
                f"the number of non-fossil generators. "
                f"{len(inputs.nondispatch_contracts)} != {number_of_non_fossil_generators}"
            )

        number_of_generators = (
            len(inputs.thermal_unit_node) + number_of_non_fossil_generators
        )
        if len(inputs.fuelmap) != number_of_generators:
            errors.append(
                "PowNet: The number of units in the fuelmap must be equal to "
                f"the number of generators. {len(inputs.fuelmap)} != {number_of_generators}"
            )

        if len(inputs.node_generator) != len(inputs.nodes):
            errors.append(
                "PowNet: The number of nodes in the node_generator dictionary "
                f"must be equal to the number of nodes. "
                f"{len(inputs.node_generator)} != {len(inputs.nodes)}"
            )

        total_node_gens = sum(len(v) for v in inputs.node_generator.values())
        if total_node_gens != number_of_generators:
            errors.append(
                "PowNet: The number of generators in the node_generator dictionary "
                f"must be equal to the number of generators. "
                f"{total_node_gens} != {number_of_generators}"
            )

        if len(inputs.node_edge) != len(inputs.nodes):
            errors.append(
                "PowNet: The number of nodes in the node_edge dictionary "
                f"must be equal to the number of nodes. "
                f"{len(inputs.node_edge)} != {len(inputs.nodes)}"
            )

        total_node_edges = sum(len(v) for v in inputs.node_edge.values())
        if total_node_edges != 2 * len(inputs.edges):
            errors.append(
                "PowNet: The number of edges in the node_edge dictionary "
                f"must be equal to the number of edges. "
                f"{total_node_edges} != {2 * len(inputs.edges)}"
            )

    @staticmethod
    def _check_name_uniqueness(inputs: SystemInput, errors: list[str]) -> None:
        if inputs.all_generators.intersection(inputs.demand_nodes):
            errors.append(
                "PowNet: Generator names cannot be the same as the name of demand nodes."
            )
        if set(inputs.ess_unit_attach.keys()).intersection(inputs.all_generators):
            errors.append(
                "PowNet: Energy storage names cannot be the same as the name of generators."
            )

    @staticmethod
    def _check_ess_attachments(inputs: SystemInput, errors: list[str]) -> None:
        assigned_ess_count = sum(
            len(units)
            for group in (
                inputs.ess_hydro_units,
                inputs.ess_daily_hydro_units,
                inputs.ess_weekly_hydro_units,
                inputs.ess_solar_units,
                inputs.ess_wind_units,
                inputs.ess_thermal_units,
                inputs.ess_substation_units,
            )
            for units in group.values()
        )
        if assigned_ess_count != len(inputs.ess_unit_attach):
            errors.append(
                "PowNet: Energy storage systems must be connected to either a node or a generator."
            )
