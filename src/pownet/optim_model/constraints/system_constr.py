"""system_constr.py: Constraints for the power system."""

from typing import Any

import pandas as pd

from pownet.data_utils import get_capacity_value
from ..backend import SolverBackend, ensure_backend


def _set_rhs(constr: Any, rhs: float, model: SolverBackend | None) -> None:
    if model is not None and isinstance(model, SolverBackend):
        model.set_constr_rhs(constr, rhs)
    else:
        constr.RHS = rhs


def add_c_reserve_req_1(
    model: Any,
    spin: dict,
    charge_state: dict,
    spin_shortfall: dict,
    timesteps: range,
    step_k: int,
    thermal_units: list,
    storage_units: list,
    spin_requirement: pd.Series,
    hours_per_step: int = 24,
) -> dict:
    """Equation 68 of Kneuven et al (2019): system-wide spinning reserve requirement (spin var)."""
    backend = ensure_backend(model)
    return backend.add_constrs(
        {
            t: backend.qsum(spin[unit, t] for unit in thermal_units)
            + backend.qsum(charge_state[unit, t] for unit in storage_units)
            + spin_shortfall[t]
            >= spin_requirement.loc[t + (step_k - 1) * hours_per_step]
            for t in timesteps
        },
        name="reserveReq1",
    )


def update_c_reserve_req_1(
    constrs: dict,
    timesteps: range,
    step_k: int,
    spin_requirement: pd.Series,
    hours_per_step: int = 24,
    model: SolverBackend | None = None,
) -> None:
    """Update RHS of spinning reserve requirement (formulation 1) in place."""
    for t in timesteps:
        _set_rhs(
            constrs[t],
            spin_requirement.loc[t + (step_k - 1) * hours_per_step],
            model,
        )


def add_c_reserve_req_2(
    model: Any,
    pbar: dict,
    u: dict,
    charge_state: dict,
    spin_shortfall: dict,
    timesteps: range,
    step_k: int,
    thermal_units: list,
    thermal_min_capacity: dict,
    storage_units: list,
    total_demand: pd.Series,
    spin_requirement: pd.Series,
    hours_per_step: int = 24,
) -> dict:
    """Equation 67 of Kneuven et al (2019): system-wide spinning reserve requirement (pbar)."""
    backend = ensure_backend(model)
    return backend.add_constrs(
        {
            t: backend.qsum(
                pbar[unit, t] + thermal_min_capacity[unit] * u[unit, t]
                for unit in thermal_units
            )
            + backend.qsum(charge_state[unit, t] for unit in storage_units)
            + spin_shortfall[t]
            >= total_demand.loc[t + (step_k - 1) * hours_per_step]
            + spin_requirement[t + (step_k - 1) * hours_per_step]
            for t in timesteps
        },
        name="reserveReq2",
    )


def update_c_reserve_req_2(
    constrs: dict,
    timesteps: range,
    step_k: int,
    total_demand: pd.Series,
    spin_requirement: pd.Series,
    hours_per_step: int = 24,
    model: SolverBackend | None = None,
) -> None:
    """Update RHS of spinning reserve requirement (formulation 2) in place."""
    for t in timesteps:
        idx = t + (step_k - 1) * hours_per_step
        _set_rhs(constrs[t], total_demand.loc[idx] + spin_requirement[idx], model)


def add_c_link_shortfall(
    model: Any,
    load_shortfall: dict,
    p_pmismatch: dict,
    n_pmismatch: dict,
    timesteps: range,
) -> dict:
    """Equation 66 of Kneuven et al (2019): link load shortfall to mismatch variables."""
    backend = ensure_backend(model)
    return backend.add_constrs(
        {
            t: load_shortfall[t] == p_pmismatch[t] - n_pmismatch[t]
            for t in timesteps
        }
    )


def add_c_flow_balance(
    model: Any,
    pthermal: dict,
    phydro: dict,
    psolar: dict,
    pwind: dict,
    pimp: dict,
    pcharge: dict,
    pdis: dict,
    pos_pmismatch: dict,
    neg_pmismatch: dict,
    flow_fwd: dict,
    flow_bwd: dict,
    timesteps: range,
    step_k: int,
    thermal_units: list,
    hydro_units: list,
    solar_units: list,
    wind_units: list,
    import_units: list,
    nodes: list,
    node_edge: dict,
    node_generator: dict,
    ess_charge_units: dict,
    ess_discharge_units: dict,
    demand_nodes: list,
    demand: pd.DataFrame,
    gen_loss_factor: float,
    line_loss_factor: float,
    hours_per_step: int = 24,
) -> dict:
    """Add nodal power flow balance (KCL) constraints to the optimization model."""
    backend = ensure_backend(model)

    def get_unit_generation(unit: str, t: int):
        if unit in thermal_units:
            return pthermal[unit, t]
        if unit in hydro_units:
            return phydro[unit, t]
        if unit in solar_units:
            return psolar[unit, t]
        if unit in wind_units:
            return pwind[unit, t]
        if unit in import_units:
            return pimp[unit, t]
        raise ValueError(
            f"PowNet: Unit {unit} not found in any of the generation types but is connected to the node."
        )

    constraints = backend.new_dict()
    gen_efficiency = 1 - gen_loss_factor
    line_efficiency = 1 - line_loss_factor

    for t in timesteps:
        for node in nodes:
            gen_terms = [get_unit_generation(unit_g, t) for unit_g in node_generator[node]]
            generation = backend.qsum(gen_terms) if gen_terms else 0

            charge_terms = (
                [pcharge[s, t] for s in ess_charge_units[node]]
                if node in ess_charge_units
                else []
            )
            storage_charge = backend.qsum(charge_terms) if charge_terms else 0

            discharge_terms = (
                [pdis[s, t] for s in ess_discharge_units[node]]
                if node in ess_discharge_units
                else []
            )
            storage_discharge = backend.qsum(discharge_terms) if discharge_terms else 0

            demand_n_t = 0
            if node in demand_nodes:
                demand_n_t = demand.loc[t + (step_k - 1) * hours_per_step, node]

            line_terms = []
            if node in node_edge:
                for x, y in node_edge[node]:
                    if x == node:
                        line_terms.append(-flow_fwd[x, y, t])
                        line_terms.append(flow_bwd[node, y, t] * line_efficiency)
                    elif y == node:
                        line_terms.append(flow_fwd[x, node, t] * line_efficiency)
                        line_terms.append(-flow_bwd[x, node, t])
            net_line_flow_into_node = backend.qsum(line_terms) if line_terms else 0

            mismatch = pos_pmismatch[node, t] - neg_pmismatch[node, t]

            cname = f"flowBal[{node},{t}]"
            constraints[cname] = backend.add_constr(
                generation * gen_efficiency
                + net_line_flow_into_node
                + mismatch
                + storage_discharge
                - storage_charge
                == demand_n_t,
                name=cname,
            )
    return constraints


def update_c_flow_balance(
    constrs: dict,
    timesteps: range,
    step_k: int,
    demand_nodes: list,
    demand: pd.DataFrame,
    hours_per_step: int = 24,
    model: SolverBackend | None = None,
) -> None:
    """Update RHS (nodal demand) of power flow balance constraints in place."""
    for t in timesteps:
        idx = t + (step_k - 1) * hours_per_step
        for node in demand_nodes:
            _set_rhs(constrs[f"flowBal[{node},{t}]"], demand.loc[idx, node], model)


def add_c_ref_node(
    model: Any,
    theta: dict,
    timesteps: range,
    max_demand_node: str,
) -> dict:
    """Equation 64d of Kneuven et al (2019): set voltage angle at reference node to zero."""
    backend = ensure_backend(model)
    return backend.add_constrs(
        {t: theta[max_demand_node, t] == 0 for t in timesteps},
        name="refNode",
    )


def add_c_angle_diff(
    model: Any,
    flow_fwd: dict,
    flow_bwd: dict,
    theta: dict,
    timesteps: range,
    step_k: int,
    edges: list,
    susceptance: pd.DataFrame,
    hours_per_step: int = 24,
) -> dict:
    """Equation 64a of Kneuven et al (2019): DC-OPF angle difference constraint."""
    backend = ensure_backend(model)
    return backend.add_constrs(
        {
            (a, b, t): flow_fwd[a, b, t] - flow_bwd[a, b, t]
            == susceptance.loc[t + (step_k - 1) * hours_per_step, (a, b)]
            * (theta[a, t] - theta[b, t])
            for (a, b) in edges
            for t in timesteps
        },
        name="angleDiff",
    )


def add_c_kirchhoff(
    model: Any,
    flow_fwd: dict,
    flow_bwd: dict,
    timesteps: range,
    step_k: int,
    edges: list,
    cycle_map: dict,
    susceptance: pd.DataFrame,
    hours_per_step: int = 24,
) -> dict:
    """Equation 23b in Horsch et al (2018): Kirchhoff Voltage Law (cycle-based DC-OPF)."""
    backend = ensure_backend(model)
    kvl_constraints = backend.new_dict()

    for cycle_id, cycle_nodes in cycle_map.items():
        if not cycle_nodes or len(cycle_nodes) < 3:
            continue

        current_cycle_directed_edges = [
            (cycle_nodes[i], cycle_nodes[(i + 1) % len(cycle_nodes)])
            for i in range(len(cycle_nodes))
        ]

        edges_for_kvl_sum_in_this_cycle = []
        for u, v in current_cycle_directed_edges:
            if (u, v) in edges:
                edges_for_kvl_sum_in_this_cycle.append(((u, v), 1))
            elif (v, u) in edges:
                edges_for_kvl_sum_in_this_cycle.append(((v, u), -1))
            else:
                raise ValueError(
                    f"Edge segment ({u},{v}) in cycle {cycle_id} not found in defined edges."
                )

        for t in timesteps:
            time_index_for_susceptance = t + (step_k - 1) * hours_per_step
            kvl_terms = []

            for original_edge_ab, sign in edges_for_kvl_sum_in_this_cycle:
                a, b = original_edge_ab
                if (a, b) not in susceptance.columns:
                    raise ValueError(
                        f"Warning: Edge ({a},{b}) not in susceptance data for cycle {cycle_id}, time {t}"
                    )
                b_ab = susceptance.loc[time_index_for_susceptance, (a, b)]
                if b_ab == 0:
                    raise ValueError(
                        f"Susceptance for edge ({a},{b}) is zero at time {t}."
                    )
                reactance_x_ab = 1.0 / b_ab
                kvl_terms.append(
                    sign * reactance_x_ab * (flow_fwd[a, b, t] - flow_bwd[a, b, t])
                )

            cname = f"kirchhoff[{cycle_id},{t}]"
            kvl_constraints[cname] = backend.add_constr(
                backend.qsum(kvl_terms) == 0,
                name=cname,
            )
    return kvl_constraints


def add_c_thermal_curtail_ess(
    model: Any,
    pthermal: dict,
    pthermal_curtail: dict,
    pcharge: dict,
    timesteps: range,
    step_k: int,
    thermal_must_take_units: list,
    thermal_derated_capacity: pd.DataFrame,
    ess_attached: dict,
    hours_per_step: int = 24,
) -> dict:
    """Add curtailment constraints for must-take thermal units considering ESS charging."""
    backend = ensure_backend(model)
    constraints = backend.new_dict()
    for unit in thermal_must_take_units:
        has_storage = unit in ess_attached
        for t in timesteps:
            charge_terms = (
                [pcharge[s, t] for s in ess_attached[unit]] if has_storage else []
            )
            pcharge_unit_t = backend.qsum(charge_terms) if charge_terms else 0

            cname = f"thermal_curtail[{unit},{t}]"
            constraints[cname] = backend.add_constr(
                pthermal[unit, t] + pthermal_curtail[unit, t] + pcharge_unit_t
                == thermal_derated_capacity.loc[
                    t + (step_k - 1) * hours_per_step, unit
                ],
                name=cname,
            )
    return constraints


def update_c_thermal_curtail_ess(
    constrs: dict,
    timesteps: range,
    step_k: int,
    thermal_must_take_units: list,
    thermal_derated_capacity: pd.DataFrame,
    hours_per_step: int = 24,
    model: SolverBackend | None = None,
) -> None:
    """Update RHS of must-take thermal curtailment constraints in place."""
    for unit in thermal_must_take_units:
        for t in timesteps:
            _set_rhs(
                constrs[f"thermal_curtail[{unit},{t}]"],
                thermal_derated_capacity.loc[
                    t + (step_k - 1) * hours_per_step, unit
                ],
                model,
            )


def add_c_unit_curtail_ess(
    model: Any,
    pdispatch: dict,
    pcurtail: dict,
    pcharge: dict,
    unit_type: str,
    timesteps: range,
    step_k: int,
    units: list,
    capacity_df: pd.DataFrame,
    ess_attached: dict[str, list[str]],
    hours_per_step: int = 24,
) -> dict:
    """Add generic curtailment constraints for a unit type considering ESS charging."""
    backend = ensure_backend(model)
    constraints = backend.new_dict()
    for unit in units:
        has_storage = unit in ess_attached
        for t in timesteps:
            charge_terms = (
                [pcharge[s, t] for s in ess_attached[unit]] if has_storage else []
            )
            pcharge_unit_t = backend.qsum(charge_terms) if charge_terms else 0

            cname = f"{unit_type}_curtail_ess[{unit},{t}]"
            constraints[cname] = backend.add_constr(
                pdispatch[unit, t] + pcurtail[unit, t] + pcharge_unit_t
                == get_capacity_value(
                    t, unit, step_k, capacity_df, hours_per_step=hours_per_step
                ),
                name=cname,
            )
    return constraints


def update_c_unit_curtail_ess(
    constrs: dict,
    unit_type: str,
    timesteps: range,
    step_k: int,
    units: list,
    capacity_df: pd.DataFrame,
    hours_per_step: int = 24,
    model: SolverBackend | None = None,
) -> None:
    """Update RHS of non-dispatchable curtailment constraints in place."""
    for unit in units:
        for t in timesteps:
            _set_rhs(
                constrs[f"{unit_type}_curtail_ess[{unit},{t}]"],
                get_capacity_value(
                    t, unit, step_k, capacity_df, hours_per_step=hours_per_step
                ),
                model,
            )


def add_c_unit_curtail_ess_daily(
    model: Any,
    pdispatch: dict,
    pcurtail: dict,
    pcharge: dict,
    unit_type: str,
    sim_horizon: int,
    step_k: int,
    units: list,
    capacity_df: pd.DataFrame,
    ess_attached: dict[str, list[str]],
    hours_per_step: int = 24,
) -> dict:
    """Add daily energy balance curtailment constraints for units with daily capacity."""
    backend = ensure_backend(model)
    constraints = backend.new_dict()
    max_day = sim_horizon // 24
    start_day = 1 + (step_k - 1) * (hours_per_step // 24)
    for unit in units:
        has_storage = unit in ess_attached
        for day in range(start_day, start_day + max_day):
            current_day = day - start_day + 1
            timesteps_in_day = range(1 + (current_day - 1) * 24, current_day * 24 + 1)

            charge_terms = []
            if has_storage:
                for storage_unit in ess_attached[unit]:
                    for t in timesteps_in_day:
                        charge_terms.append(pcharge[storage_unit, t])
            pcharge_unit_day = backend.qsum(charge_terms) if charge_terms else 0

            cname = f"{unit_type}_curtail_ess[{unit},{day}]"
            constraints[cname] = backend.add_constr(
                backend.qsum(
                    pdispatch[unit, t] + pcurtail[unit, t] for t in timesteps_in_day
                )
                + pcharge_unit_day
                == capacity_df.loc[day, unit],
                name=cname,
            )
    return constraints
