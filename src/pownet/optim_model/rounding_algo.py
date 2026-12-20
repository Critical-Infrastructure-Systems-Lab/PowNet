"""rounding_algo.py: Functions to perform iterative rounding."""

import logging
from typing import Any

import numpy as np

from .backend import SolverBackend

logger = logging.getLogger(__name__)


def _get_var_val(var: Any, model: SolverBackend | None = None) -> float:
    if model is not None and isinstance(model, SolverBackend):
        return model.get_var_value(var)
    return float(var.X)


def get_variables(model: Any, target_varnames: list[str] | None = None) -> dict:
    """Extract target binary variables (by name prefix) from a model or SolverBackend."""
    if target_varnames is None:
        target_varnames = ["status"]
    if isinstance(model, SolverBackend):
        return model.get_vars_by_prefix(target_varnames)
    filtered_vars = {}
    for v in model.getVars():
        if v.varName.split("[")[0] in target_varnames:
            filtered_vars[v.varName] = v
    return filtered_vars


def find_fraction_vars(
    binary_vars: dict,
    atol: float = 1e-5,
    model: SolverBackend | None = None,
) -> dict:
    """Return a dict of variables whose values are fractional."""
    fractional_vars = {}
    for varname, var in binary_vars.items():
        x_value = _get_var_val(var, model)
        if not (np.isclose(x_value, 0, atol=atol) or np.isclose(x_value, 1, atol=atol)):
            fractional_vars[varname] = var
    return fractional_vars


def round_up(variable: Any, model: SolverBackend | None = None) -> None:
    if model is not None and isinstance(model, SolverBackend):
        model.set_var_bounds(variable, 1.0, 1.0)
    else:
        variable.lb = 1
        variable.ub = 1


def round_down(variable: Any, model: SolverBackend | None = None) -> None:
    if model is not None and isinstance(model, SolverBackend):
        model.set_var_bounds(variable, 0.0, 0.0)
    else:
        variable.lb = 0
        variable.ub = 0


def slow_rounding(
    fraction_vars: dict,
    threshold: float = 0,
    model: SolverBackend | None = None,
) -> None:
    """Iteratively round variables with the largest value at each iteration."""
    max_value = max(_get_var_val(v, model) for v in fraction_vars.values())
    for var in fraction_vars.values():
        if _get_var_val(var, model) == max_value:
            if max_value >= threshold:
                if model is not None:
                    round_up(var, model=model)
                else:
                    round_up(var)
            else:
                if model is not None:
                    round_down(var, model=model)
                else:
                    round_down(var)


def fast_rounding(
    fraction_vars: dict,
    threshold: float = 0,
    model: SolverBackend | None = None,
) -> None:
    for bin_var in fraction_vars.values():
        if _get_var_val(bin_var, model) >= threshold:
            if model is not None:
                round_up(bin_var, model=model)
            else:
                round_up(bin_var)
        else:
            if model is not None:
                round_down(bin_var, model=model)
            else:
                round_down(bin_var)


def check_binary_values(
    var_dict: dict,
    model: SolverBackend | None = None,
) -> bool:
    """Check if all variables in ``var_dict`` have binary values (0 or 1)."""
    for var_name, var in var_dict.items():
        var_value = _get_var_val(var, model)
        if not (var_value == 0 or var_value == 1):
            logger.info(f"Variable {var_name} has non-binary value: {var_value}")
            return False
    return True


def optimize_with_rounding(
    model: Any,
    rounding_strategy: str,
    threshold: float,
    max_rounding_iter: int,
    mipgap: float,
    timelimit: int,
    num_threads: int,
    log_to_console: bool,
) -> tuple[Any, float | None, int | None]:
    """Optimize a model using iterative LP-relaxation rounding with MIP fallback."""
    if isinstance(model, SolverBackend):
        rounding_model = model.relax()
        binary_vars = get_variables(rounding_model)
        rounding_optimization_time = 0.0

        for current_iter in range(max_rounding_iter):
            rounding_model.optimize(
                log_to_console=False,
                mipgap=mipgap,
                timelimit=timelimit,
                num_threads=num_threads,
            )
            rounding_optimization_time += rounding_model.get_runtime()

            if rounding_model.is_infeasible():
                logger.warning("\nPowNet: Rounding is infeasible. Use the MIP method.")
                rounding_model.dispose()
                model.optimize(
                    log_to_console=log_to_console,
                    mipgap=mipgap,
                    timelimit=timelimit,
                    num_threads=num_threads,
                )
                return model, None, None
            if not rounding_model.is_optimal():
                status = rounding_model.get_status()
                rounding_model.dispose()
                raise ValueError(f"Unrecognized model status: {status}")

            fraction_vars = find_fraction_vars(binary_vars, model=rounding_model)
            if len(fraction_vars) == 0:
                return rounding_model, rounding_optimization_time, current_iter

            if rounding_strategy == "slow":
                slow_rounding(
                    fraction_vars=fraction_vars,
                    threshold=threshold,
                    model=rounding_model,
                )
            else:
                fast_rounding(
                    fraction_vars=fraction_vars,
                    threshold=threshold,
                    model=rounding_model,
                )
            rounding_model.update()

        logger.warning(
            "\nPowNet: The rounding heuristic has terminated before finding an integer solution."
        )
        rounding_model.dispose()
        model.optimize(
            log_to_console=log_to_console,
            mipgap=mipgap,
            timelimit=timelimit,
            num_threads=num_threads,
        )
        return model, None, None

    # Legacy direct Gurobi/mock model path
    model.Params.LogToConsole = log_to_console
    model.Params.MIPGap = mipgap
    model.Params.TimeLimit = timelimit
    model.Params.Threads = num_threads

    rounding_model = model.relax()
    rounding_model.Params.LogToConsole = False
    binary_vars = get_variables(rounding_model)

    rounding_optimization_time = 0
    for current_iter in range(max_rounding_iter):
        rounding_model.optimize()
        rounding_optimization_time += rounding_model.runtime

        if rounding_model.status == 3:
            logger.warning("\nPowNet: Rounding is infeasible. Use the MIP method.")
            model.optimize()
            return model, None, None
        elif rounding_model.status != 2:
            raise ValueError(f"Unrecognized model status: {rounding_model.status}")

        fraction_vars = find_fraction_vars(binary_vars)
        if len(fraction_vars) == 0:
            return rounding_model, rounding_optimization_time, current_iter

        if rounding_strategy == "slow":
            slow_rounding(fraction_vars=fraction_vars, threshold=threshold)
        else:
            fast_rounding(fraction_vars=fraction_vars, threshold=threshold)

        rounding_model.update()

    logger.warning(
        "\nPowNet: The rounding heuristic has terminated before finding an integer solution."
    )
    model.optimize()
    return model, None, None
