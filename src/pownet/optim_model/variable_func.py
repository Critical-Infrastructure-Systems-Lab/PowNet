"""variable_func.py: Contains functions for adding and updating variables on a SolverBackend."""

from typing import Any

import pandas as pd

from pownet.data_utils import get_capacity_value
from pownet.optim_model.backend import SolverBackend, VarType, ensure_backend


def add_var_with_variable_ub(
    model: Any,
    varname: str,
    timesteps: range,
    step_k: int,
    units: list,
    capacity_df: pd.DataFrame,
    hours_per_step: int = 24,
) -> dict:
    """Add a variable with a time-dependent upper bound in a rolling or block horizon."""
    backend = ensure_backend(model)
    return backend.add_vars(
        units,
        timesteps,
        lb=0.0,
        ub={
            (unit, t): get_capacity_value(
                t, unit, step_k, capacity_df, hours_per_step=hours_per_step
            )
            for t in timesteps
            for unit in units
        },
        vtype=VarType.CONTINUOUS,
        name=varname,
    )


def update_var_with_variable_ub(
    variables: dict,
    step_k: int,
    capacity_df: pd.DataFrame,
    hours_per_step: int = 24,
    model: SolverBackend | None = None,
) -> None:
    """Update the time-dependent upper bound of the variable."""
    use_backend = model is not None and isinstance(model, SolverBackend)
    for (unit, t), v in variables.items():
        capacity_value = get_capacity_value(
            t, unit, step_k, capacity_df, hours_per_step=hours_per_step
        )
        if use_backend:
            model.set_var_ub(v, capacity_value)
        else:
            v.ub = capacity_value


def update_flow_vars(
    flow_variables: dict,
    step_k: int,
    capacity_df: pd.DataFrame,
    line_capacity_factor: float,
    hours_per_step: int = 24,
    model: SolverBackend | None = None,
) -> None:
    """Update the upper bounds of flow variables based on the line capacity DataFrame."""
    use_backend = model is not None and isinstance(model, SolverBackend)
    for (node1, node2, t), flow_variable in flow_variables.items():
        edge = (node1, node2)
        line_capacity = capacity_df.loc[t + (step_k - 1) * hours_per_step, edge]
        new_ub = line_capacity * line_capacity_factor
        if use_backend:
            model.set_var_ub(flow_variable, new_ub)
        else:
            flow_variable.ub = new_ub
