"""thermal_unit_constr.py: Constraints for thermal units."""

from typing import Any

import pandas as pd

from ..backend import SolverBackend, ensure_backend


def _set_rhs(constr: Any, rhs: float, model: SolverBackend | None) -> None:
    if model is not None and isinstance(model, SolverBackend):
        model.set_constr_rhs(constr, rhs)
    else:
        constr.RHS = rhs


def add_c_link_uvw_init(
    model: Any,
    u: dict,
    v: dict,
    w: dict,
    thermal_units: list,
    initial_u: dict,
) -> dict:
    """Equation 2 of Kneuven et al (2019): logical status/startup/shutdown link at t=1."""
    backend = ensure_backend(model)
    return backend.add_constrs(
        {
            unit: u[unit, 1] - v[unit, 1] + w[unit, 1] == initial_u[unit]
            for unit in thermal_units
        },
        name="link_uvw_init",
    )


def update_c_link_uvw_init(
    constrs: dict,
    thermal_units: list,
    initial_u: dict,
    model: SolverBackend | None = None,
) -> None:
    """Update RHS of initial commitment-linking constraints in place."""
    for unit in thermal_units:
        _set_rhs(constrs[unit], initial_u[unit], model)


def add_c_link_uvw(
    model: Any,
    u: dict,
    v: dict,
    w: dict,
    sim_horizon: int,
    thermal_units: list,
) -> dict:
    """Equation 2 of Kneuven et al (2019): logical status/startup/shutdown link for t > 1."""
    backend = ensure_backend(model)
    return backend.add_constrs(
        {
            (unit, t): u[unit, t] - u[unit, t - 1] == v[unit, t] - w[unit, t]
            for unit in thermal_units
            for t in range(2, sim_horizon + 1)
        },
        name="link_uvw",
    )


def add_c_link_pthermal(
    model: Any,
    pthermal: dict,
    p: dict,
    u: dict,
    timesteps: range,
    thermal_units: list,
    thermal_min_capacity: dict,
) -> dict:
    """Equation 12 of Kneuven et al (2019): link total dispatch and power above min capacity."""
    backend = ensure_backend(model)
    return backend.add_constrs(
        {
            (unit, t): pthermal[unit, t]
            == p[unit, t] + thermal_min_capacity[unit] * u[unit, t]
            for unit in thermal_units
            for t in timesteps
        },
        name="link_pthermal",
    )


def add_c_link_spin(
    model: Any,
    p: dict,
    pbar: dict,
    spin: dict,
    timesteps: range,
    thermal_units: list,
) -> dict:
    """Equation 14 of Kneuven et al (2019): pbar = p + spin."""
    backend = ensure_backend(model)
    return backend.add_constrs(
        {
            (unit, t): pbar[unit, t] == p[unit, t] + spin[unit, t]
            for unit in thermal_units
            for t in timesteps
        },
        name="link_spin",
    )


def add_c_link_ppbar(
    model: Any,
    p: dict,
    pbar: dict,
    timesteps: range,
    thermal_units: list,
) -> dict:
    """Equation 17 of Kneuven et al (2019): p <= pbar when spin variable is omitted."""
    backend = ensure_backend(model)
    return backend.add_constrs(
        {
            (unit, t): pbar[unit, t] >= p[unit, t]
            for unit in thermal_units
            for t in timesteps
        },
        name="link_ppbar",
    )


def add_c_link_pu_lower(
    model: Any,
    pthermal: dict,
    u: dict,
    timesteps: range,
    thermal_units: list,
    thermal_min_capacity: dict,
) -> dict:
    """Equation 18 of Kneuven et al (2019): lower bound on dispatched power."""
    backend = ensure_backend(model)
    return backend.add_constrs(
        {
            (unit, t): thermal_min_capacity[unit] * u[unit, t] <= pthermal[unit, t]
            for unit in thermal_units
            for t in timesteps
        },
        name="pthermal_lb",
    )


def add_c_link_pu_upper(
    model: Any,
    pbar: dict,
    u: dict,
    timesteps: range,
    step_k: int,
    thermal_units: list,
    thermal_min_capacity: dict,
    thermal_derated_capacity: pd.DataFrame,
    hours_per_step: int = 24,
) -> dict:
    """Equation 18 of Kneuven et al (2019): upper bound on dispatched power."""
    backend = ensure_backend(model)
    return backend.add_constrs(
        {
            (unit, t): pbar[unit, t] + thermal_min_capacity[unit] * u[unit, t]
            <= thermal_derated_capacity.loc[t + (step_k - 1) * hours_per_step, unit]
            * u[unit, t]
            for unit in thermal_units
            for t in timesteps
        },
        name="pthermal_ub",
    )


def add_c_min_down_init(
    model: Any,
    u: dict,
    sim_horizon: int,
    thermal_units: list,
    initial_min_off: dict,
) -> dict:
    """Equation 3b of Kneuven et al (2019): minimum downtime of thermal units at t=1."""
    backend = ensure_backend(model)
    constraints = backend.new_dict()
    for unit in thermal_units:
        min_DT = min(initial_min_off[unit], sim_horizon)
        if min_DT <= 0:
            continue
        cname = f"minDownInit[{unit}]"
        constraints[cname] = backend.add_constr(
            backend.qsum(u[unit, t] for t in range(1, min_DT + 1)) == 0,
            name=cname,
        )
    return constraints


def add_c_min_up_init(
    model: Any,
    u: dict,
    sim_horizon: int,
    thermal_units: list,
    initial_min_on: dict,
) -> dict:
    """Equation 3a of Kneuven et al (2019): minimum uptime of thermal units at t=1."""
    backend = ensure_backend(model)
    constraints = backend.new_dict()
    for unit in thermal_units:
        min_UT = min(initial_min_on[unit], sim_horizon)
        if min_UT <= 0:
            continue
        cname = f"minUpInit[{unit}]"
        constraints[cname] = backend.add_constr(
            backend.qsum(u[unit, t] for t in range(1, min_UT + 1)) == min_UT,
            name=cname,
        )
    return constraints


def add_c_min_down(
    model: Any,
    u: dict,
    w: dict,
    sim_horizon: int,
    thermal_units: list,
    TD: dict,
) -> dict:
    """Equation 5 of Kneuven et al (2019): minimum downtime of thermal units for t > 1."""
    backend = ensure_backend(model)
    constraints = backend.new_dict()
    for unit in thermal_units:
        TD_g = TD[unit]
        for t in range(TD_g, sim_horizon + 1):
            cname = f"minDown[{unit},{t}]"
            lhs = backend.qsum([w[unit, i] for i in range(t - TD_g + 1, t + 1)])
            constraints[cname] = backend.add_constr(lhs <= 1 - u[unit, t], name=cname)
    return constraints


def add_c_min_up(
    model: Any,
    u: dict,
    v: dict,
    sim_horizon: int,
    thermal_units: list,
    TU: dict,
) -> dict:
    """Equation 4 of Kneuven et al (2019): minimum uptime of thermal units for t > 1."""
    backend = ensure_backend(model)
    constraints = backend.new_dict()
    for unit in thermal_units:
        TU_g = TU[unit]
        for t in range(TU_g, sim_horizon + 1):
            cname = f"minUp[{unit},{t}]"
            lhs = backend.qsum([v[unit, i] for i in range(t - TU_g + 1, t + 1)])
            constraints[cname] = backend.add_constr(lhs <= u[unit, t], name=cname)
    return constraints


def add_c_peak_down_bound(
    model: Any,
    p: dict,
    u: dict,
    v: dict,
    w: dict,
    sim_horizon: int,
    step_k: int,
    thermal_units: list,
    thermal_min_capacity: dict,
    thermal_derated_capacity: pd.DataFrame,
    SD: dict,
    SU: dict,
    TU: dict,
    hours_per_step: int = 24,
) -> dict:
    """Shutdown capability based on Gentile et al. (2017) for TU=1 units."""
    backend = ensure_backend(model)
    constraints = backend.new_dict()
    for unit_g in thermal_units:
        if TU.get(unit_g) == 1:
            if sim_horizon >= 1:
                t = 1
                p_bar_t = thermal_derated_capacity.loc[
                    t + (step_k - 1) * hours_per_step, unit_g
                ]
                p_underline = thermal_min_capacity[unit_g]

                if sim_horizon >= 2:
                    constraints[unit_g, t, "GentilePeakDown_t1"] = backend.add_constr(
                        p[unit_g, t]
                        <= (p_bar_t - p_underline) * u[unit_g, t]
                        - (p_bar_t - SD[unit_g]) * w[unit_g, t + 1],
                        name=f"GentilePeakDown_t1[{unit_g},{t}]",
                    )

            for t in range(2, sim_horizon):
                p_bar_t = thermal_derated_capacity.loc[
                    t + (step_k - 1) * hours_per_step, unit_g
                ]
                p_underline = thermal_min_capacity[unit_g]

                constraints[unit_g, t, "GentilePeakDown_intermediate"] = (
                    backend.add_constr(
                        p[unit_g, t]
                        <= (p_bar_t - p_underline) * u[unit_g, t]
                        - (p_bar_t - SD[unit_g]) * w[unit_g, t + 1]
                        - max(0, SD[unit_g] - SU[unit_g]) * v[unit_g, t],
                        name=f"GentilePeakDown_intermediate[{unit_g},{t}]",
                    )
                )
    return constraints


def add_c_peak_up_bound(
    model: Any,
    p: dict,
    u: dict,
    v: dict,
    w: dict,
    sim_horizon: int,
    step_k: int,
    thermal_units: list,
    thermal_min_capacity: dict,
    thermal_derated_capacity: pd.DataFrame,
    SD: dict,
    SU: dict,
    TU: dict,
    hours_per_step: int = 24,
) -> dict:
    """Startup capability based on Gentile et al. (2017) for TU=1 units."""
    backend = ensure_backend(model)
    constraints = backend.new_dict()
    for unit_g in thermal_units:
        if TU.get(unit_g) == 1:
            for t in range(2, sim_horizon):
                p_bar_t = thermal_derated_capacity.loc[
                    t + (step_k - 1) * hours_per_step, unit_g
                ]
                p_underline = thermal_min_capacity[unit_g]

                constraints[unit_g, t, "GentilePeakUp_intermediate"] = (
                    backend.add_constr(
                        p[unit_g, t]
                        <= (p_bar_t - p_underline) * u[unit_g, t]
                        - (p_bar_t - SU[unit_g]) * v[unit_g, t]
                        - max(0, SU[unit_g] - SD[unit_g]) * w[unit_g, t + 1],
                        name=f"GentilePeakUp_intermediate[{unit_g},{t}]",
                    )
                )

            if sim_horizon >= 1:
                t = sim_horizon
                p_bar_t = thermal_derated_capacity.loc[
                    t + (step_k - 1) * hours_per_step, unit_g
                ]
                p_underline = thermal_min_capacity[unit_g]

                constraints[unit_g, t, "GentilePeakUp_finalT"] = backend.add_constr(
                    p[unit_g, t]
                    <= (p_bar_t - p_underline) * u[unit_g, t]
                    - (p_bar_t - SU[unit_g]) * v[unit_g, t],
                    name=f"GentilePeakUp_finalT[{unit_g},{t}]",
                )
    return constraints


def add_c_ramp_down_init(
    model: Any,
    p: dict,
    w: dict,
    thermal_units: list,
    initial_p: dict,
    initial_u: dict,
    thermal_min_capacity: dict,
    RD: dict,
    SD: dict,
) -> dict:
    """Equation 36 of Kneuven et al (2019): ramp-down constraint at t=1."""
    backend = ensure_backend(model)
    return backend.add_constrs(
        {
            unit: -p[unit, 1]
            - (SD[unit] - thermal_min_capacity[unit] - RD[unit]) * w[unit, 1]
            <= RD[unit] * initial_u[unit] - initial_p[unit]
            for unit in thermal_units
        },
        name="rampDownInit",
    )


def update_c_ramp_down_init(
    constrs: dict,
    thermal_units: list,
    initial_p: dict,
    initial_u: dict,
    RD: dict,
    model: SolverBackend | None = None,
) -> None:
    """Update RHS of initial ramp-down constraints in place."""
    for unit in thermal_units:
        _set_rhs(constrs[unit], RD[unit] * initial_u[unit] - initial_p[unit], model)


def add_c_ramp_down(
    model: Any,
    p: dict,
    u: dict,
    w: dict,
    sim_horizon: int,
    thermal_units: list,
    thermal_min_capacity: dict,
    RD: dict,
    SD: dict,
) -> dict:
    """Equation 36 of Kneuven et al (2019): ramp-down constraint for t > 1."""
    backend = ensure_backend(model)
    return backend.add_constrs(
        {
            (unit, t): p[unit, t - 1] - p[unit, t]
            <= (SD[unit] - thermal_min_capacity[unit] - RD[unit]) * w[unit, t]
            + RD[unit] * u[unit, t - 1]
            for unit in thermal_units
            for t in range(2, sim_horizon + 1)
        },
        name="rampDown",
    )


def add_c_ramp_up_init(
    model: Any,
    pbar: dict,
    u: dict,
    v: dict,
    thermal_units: list,
    initial_p: dict,
    thermal_min_capacity: dict,
    RU: dict,
    SU: dict,
) -> dict:
    """Equation 35 of Kneuven et al (2019): ramp-up constraint at t=1."""
    backend = ensure_backend(model)
    return backend.add_constrs(
        {
            unit: pbar[unit, 1]
            - (SU[unit] - thermal_min_capacity[unit] - RU[unit]) * v[unit, 1]
            - RU[unit] * u[unit, 1]
            <= initial_p[unit]
            for unit in thermal_units
        },
        name="rampUpInit",
    )


def update_c_ramp_up_init(
    constrs: dict,
    thermal_units: list,
    initial_p: dict,
    model: SolverBackend | None = None,
) -> None:
    """Update RHS of initial ramp-up constraints in place."""
    for unit in thermal_units:
        _set_rhs(constrs[unit], initial_p[unit], model)


def add_c_ramp_up(
    model: Any,
    p: dict,
    pbar: dict,
    u: dict,
    v: dict,
    sim_horizon: int,
    thermal_units: list,
    thermal_min_capacity: dict,
    RU: dict,
    SU: dict,
) -> dict:
    """Equation 35 of Kneuven et al (2019): ramp-up constraint for t > 1."""
    backend = ensure_backend(model)
    return backend.add_constrs(
        {
            (unit, t): pbar[unit, t] - p[unit, t - 1]
            <= (SU[unit] - thermal_min_capacity[unit] - RU[unit]) * v[unit, t]
            + RU[unit] * u[unit, t]
            for unit in thermal_units
            for t in range(2, sim_horizon + 1)
        },
        name="rampUp",
    )
