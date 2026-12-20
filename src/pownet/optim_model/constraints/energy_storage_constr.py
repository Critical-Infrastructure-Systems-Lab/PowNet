"""energy_storage_constr.py: Constraints for energy storage units."""

from typing import Any

from ..backend import SolverBackend, ensure_backend


def _set_rhs(constr: Any, rhs: float, model: SolverBackend | None) -> None:
    if model is not None and isinstance(model, SolverBackend):
        model.set_constr_rhs(constr, rhs)
    else:
        constr.RHS = rhs


def add_c_link_ess_charge(
    model: Any,
    pcharge: dict,
    ucharge: dict,
    timesteps: range,
    units: list,
    max_charge: dict[str, float],
) -> dict:
    """Link the charging indicator to the continuous charging variable."""
    backend = ensure_backend(model)
    return backend.add_constrs(
        {
            (unit, t): pcharge[unit, t] <= ucharge[unit, t] * max_charge[unit]
            for unit in units
            for t in timesteps
        },
        name="link_ess_charge",
    )


def add_c_link_ess_discharge(
    model: Any,
    pdischarge: dict,
    udischarge: dict,
    timesteps: range,
    units: list,
    max_discharge: dict[str, float],
) -> dict:
    """Link the discharging indicator to the continuous discharging variable."""
    backend = ensure_backend(model)
    return backend.add_constrs(
        {
            (unit, t): pdischarge[unit, t] <= udischarge[unit, t] * max_discharge[unit]
            for unit in units
            for t in timesteps
        },
        name="link_ess_discharge",
    )


def add_c_link_ess_state(
    model: Any,
    ucharge: dict,
    udischarge: dict,
    timesteps: range,
    units: list,
) -> dict:
    """Link charging and discharging indicators so only one can be active at a time."""
    backend = ensure_backend(model)
    return backend.add_constrs(
        {
            (unit, t): ucharge[unit, t] + udischarge[unit, t] <= 1
            for unit in units
            for t in timesteps
        },
        name="link_ess_state",
    )


def add_c_unit_ess_balance_init(
    model: Any,
    pcharge: dict,
    pdischarge: dict,
    charge_state: dict,
    units: list,
    charge_state_init: dict[str, float],
    charge_efficiency: dict[str, float],
    discharge_efficiency: dict[str, float],
    self_discharge_rate: dict[str, float],
) -> dict:
    """Initial balance for energy storage units at the first time step."""
    backend = ensure_backend(model)
    t = 1
    return backend.add_constrs(
        {
            unit: charge_state[unit, t]
            == (1 - self_discharge_rate[unit]) * charge_state_init[unit]
            + charge_efficiency[unit] * pcharge[unit, t]
            - pdischarge[unit, t] / discharge_efficiency[unit]
            for unit in units
        },
        name="unit_ess_balance_init",
    )


def update_c_unit_ess_balance_init(
    constrs: dict,
    units: list,
    charge_state_init: dict[str, float],
    self_discharge_rate: dict[str, float],
    model: SolverBackend | None = None,
) -> None:
    """Update RHS of initial energy storage balance constraints in place."""
    for unit in units:
        _set_rhs(
            constrs[unit],
            (1 - self_discharge_rate[unit]) * charge_state_init[unit],
            model,
        )


def add_c_unit_ess_balance(
    model: Any,
    pcharge: dict,
    pdischarge: dict,
    charge_state: dict,
    units: list,
    sim_horizon: int,
    charge_efficiency: dict[str, float],
    discharge_efficiency: dict[str, float],
    self_discharge_rate: dict[str, float],
) -> dict:
    """Balance for energy storage units at the second time step and onwards."""
    backend = ensure_backend(model)
    return backend.add_constrs(
        {
            (unit, t): charge_state[unit, t]
            == (1 - self_discharge_rate[unit]) * charge_state[unit, t - 1]
            + charge_efficiency[unit] * pcharge[unit, t]
            - pdischarge[unit, t] / discharge_efficiency[unit]
            for unit in units
            for t in range(2, sim_horizon + 1)
        },
        name="unit_ess_balance",
    )
