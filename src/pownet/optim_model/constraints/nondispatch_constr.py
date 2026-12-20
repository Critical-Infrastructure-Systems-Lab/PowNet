"""nondispatch_constr.py: Constraints for non-dispatchable units."""

from typing import Any

import pandas as pd

from ..backend import SolverBackend, ensure_backend


def _set_rhs(constr: Any, rhs: float, model: SolverBackend | None) -> None:
    if model is not None and isinstance(model, SolverBackend):
        model.set_constr_rhs(constr, rhs)
    else:
        constr.RHS = rhs


def add_c_hourly_unit_ub(
    model: Any,
    pdispatch: dict,
    unit_type: str,
    timesteps: range,
    units: list,
    contracted_capacity_dict: dict[str, float],
) -> dict:
    """Add constraints limiting hourly availability by contracted capacity."""
    backend = ensure_backend(model)
    return backend.add_constrs(
        {
            (unit, t): pdispatch[unit, t] <= contracted_capacity_dict[unit]
            for unit in units
            for t in timesteps
        },
        name=f"hourly_{unit_type}_ub",
    )


def add_c_link_unit_pu(
    model: Any,
    pdispatch: dict,
    u: dict,
    unit_type: str,
    timesteps: range,
    units: list,
    contracted_capacity_dict: dict[str, float],
) -> dict:
    """Link dispatch variable and unit status variable by contracted capacity."""
    backend = ensure_backend(model)
    return backend.add_constrs(
        {
            (unit, t): pdispatch[unit, t] <= u[unit, t] * contracted_capacity_dict[unit]
            for unit in units
            for t in timesteps
        },
        name=f"link_{unit_type}_pu",
    )


def add_c_hydro_limit_daily(
    model: Any,
    phydro: dict,
    step_k: int,
    sim_horizon: int,
    hydro_units: list,
    hydro_capacity: pd.DataFrame,
    hours_per_step: int = 24,
) -> dict:
    """Limit hydropower by daily energy capacity over each 24-hour period."""
    if sim_horizon % 24 != 0:
        raise ValueError(
            "The simulation horizon must be divisible by 24 when using daily hydropower capacity."
        )
    backend = ensure_backend(model)
    constraints = backend.new_dict()
    max_day = sim_horizon // 24
    start_day = 1 + (step_k - 1) * (hours_per_step // 24)
    for day in range(start_day, start_day + max_day):
        for hydro_unit in hydro_units:
            current_day = day - start_day + 1
            cname = f"hydro_limit_daily[{hydro_unit},{current_day}]"
            constraints[cname] = backend.add_constr(
                backend.qsum(
                    phydro[hydro_unit, t]
                    for t in range(1 + (current_day - 1) * 24, current_day * 24 + 1)
                )
                <= hydro_capacity.loc[day, hydro_unit],
                name=cname,
            )
    return constraints


def update_c_hydro_limit_daily(
    constrs: dict,
    step_k: int,
    sim_horizon: int,
    hydro_units: list,
    hydro_capacity: pd.DataFrame,
    hours_per_step: int = 24,
    model: SolverBackend | None = None,
) -> None:
    """Update RHS of daily hydropower limit constraints in place from a DataFrame."""
    max_day = sim_horizon // 24
    start_day = 1 + (step_k - 1) * (hours_per_step // 24)
    for day in range(start_day, start_day + max_day):
        current_day = day - start_day + 1
        for hydro_unit in hydro_units:
            _set_rhs(
                constrs[f"hydro_limit_daily[{hydro_unit},{current_day}]"],
                hydro_capacity.loc[day, hydro_unit],
                model,
            )


def add_c_hydro_limit_daily_dict(
    model: Any,
    phydro: dict,
    step_k: int,
    sim_horizon: int,
    hydro_units: list,
    hydro_capacity_dict: dict[tuple[str, int], float],
    hours_per_step: int = 24,
) -> dict:
    """Limit hydropower by daily energy capacity supplied as a dictionary."""
    if len(hydro_units) == 0:
        return {}
    if sim_horizon % 24 != 0:
        raise ValueError(
            "The simulation horizon must be divisible by 24 when using daily hydropower capacity."
        )
    backend = ensure_backend(model)
    constraints = backend.new_dict()
    max_day = sim_horizon // 24
    start_day = 1 + (step_k - 1) * (hours_per_step // 24)
    for day in range(start_day, start_day + max_day):
        for hydro_unit in hydro_units:
            current_day = day - start_day + 1
            cname = f"hydro_limit_daily[{hydro_unit},{current_day}]"
            constraints[cname] = backend.add_constr(
                backend.qsum(
                    phydro[hydro_unit, t]
                    for t in range(1 + (current_day - 1) * 24, current_day * 24 + 1)
                )
                <= hydro_capacity_dict[hydro_unit, day],
                name=cname,
            )
    return constraints


def update_c_hydro_limit_daily_dict(
    constrs: dict,
    step_k: int,
    sim_horizon: int,
    hydro_units: list,
    hydro_capacity_dict: dict[tuple[str, int], float],
    hours_per_step: int = 24,
    model: SolverBackend | None = None,
) -> None:
    """Update RHS of daily hydropower limit constraints in place from a dict."""
    if len(hydro_units) == 0:
        return
    max_day = sim_horizon // 24
    start_day = 1 + (step_k - 1) * (hours_per_step // 24)
    for day in range(start_day, start_day + max_day):
        current_day = day - start_day + 1
        for hydro_unit in hydro_units:
            _set_rhs(
                constrs[f"hydro_limit_daily[{hydro_unit},{current_day}]"],
                hydro_capacity_dict[hydro_unit, day],
                model,
            )


def add_c_hydro_limit_weekly(
    model: Any,
    phydro: dict,
    step_k: int,
    sim_horizon: int,
    hydro_units: list,
    hydro_capacity: pd.DataFrame,
    hydro_capacity_min: pd.DataFrame,
    hours_per_step: int = 168,
) -> dict:
    """Define weekly lower and upper energy limits for hydro generation."""
    if len(hydro_units) == 0:
        return {}
    if sim_horizon % 168 != 0:
        raise ValueError(
            "The simulation horizon must be divisible by 168 when using weekly hydropower capacity."
        )
    if hours_per_step % 168 != 0:
        raise ValueError(
            "hours_per_step must be divisible by 168 when using weekly hydropower capacity."
        )
    backend = ensure_backend(model)
    constraints = backend.new_dict()
    max_week = sim_horizon // 168
    start_week = 1 + (step_k - 1) * (hours_per_step // 168)
    for week in range(start_week, start_week + max_week):
        for hydro_unit in hydro_units:
            cname = f"hydro_limit_weekly_ub[{hydro_unit},{week}]"
            cname_min = f"hydro_limit_weekly_lb[{hydro_unit},{week}]"
            current_week = week - start_week + 1

            constraints[cname] = backend.add_constr(
                backend.qsum(
                    phydro[hydro_unit, t]
                    for t in range(1 + (current_week - 1) * 168, current_week * 168 + 1)
                )
                <= hydro_capacity.loc[week, hydro_unit],
                name=cname,
            )

            constraints[cname_min] = backend.add_constr(
                backend.qsum(
                    phydro[hydro_unit, t]
                    for t in range(1 + (current_week - 1) * 168, current_week * 168 + 1)
                )
                >= hydro_capacity_min.loc[week, hydro_unit],
                name=cname_min,
            )
    return constraints
