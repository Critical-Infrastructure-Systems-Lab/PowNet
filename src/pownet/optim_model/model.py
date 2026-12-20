"""model.py: PowerSystemModel wraps a SolverBackend for solving and extracting results."""

import logging
import os
from typing import Any

import highspy
import pandas as pd

from pownet.data_utils import (
    get_node_hour_from_flow_constraint,
    parse_lmp,
    parse_node_variables,
)

from .backend import SolverBackend, VarType, ensure_backend
from .rounding_algo import optimize_with_rounding

logger = logging.getLogger(__name__)


class PowerSystemModel:
    def __init__(self, model: Any):
        self.backend: SolverBackend = ensure_backend(model)
        # Keep self.model pointing to the active native model for backwards compatibility
        self.model: Any = self.backend.raw_model
        self.solver: str = self.backend.solver_name
        self._highs_mps_instance: Any = None

        # Rounding related variables
        self.status_vars: dict | None = None
        self.rounding_optimization_time: float | None = None
        self.rounding_iterations: int | None = None

    def write_mps(self, output_folder: str, filename: str):
        self.backend.write_model(os.path.join(output_folder, f"{filename}.mps"))

    def _optimize_highs_via_mps(
        self, log_to_console: bool, mipgap: float, timelimit: int, num_threads: int
    ):
        """Temporary MPS fallback when solving a GurobiBackend model with HiGHS (removed in Stage 6)."""
        mps_file = "temp_instance_for_HiGHs.mps"
        self.backend.write_model(mps_file)
        h = highspy.Highs()
        h.readModel(mps_file)
        h.setOptionValue("log_to_console", log_to_console)
        h.setOptionValue("mip_rel_gap", mipgap)
        h.setOptionValue("time_limit", timelimit)
        h.setOptionValue("threads", num_threads)
        h.setOptionValue("solver", "simplex")
        h.run()
        os.remove(mps_file)
        self._highs_mps_instance = h
        self.model = h

    def optimize(
        self,
        solver: str | None = None,
        log_to_console: bool = True,
        mipgap: float = 1e-3,
        timelimit: int = 600,
        num_threads: int = 0,
    ):
        target_solver = solver if solver is not None else self.backend.solver_name
        if target_solver not in ("gurobi", "highs"):
            raise ValueError("The solver must be either 'gurobi' or 'highs'")

        self.solver = target_solver
        if target_solver == self.backend.solver_name:
            self._highs_mps_instance = None
            self.model = self.backend.raw_model
            self.backend.optimize(
                log_to_console=log_to_console,
                mipgap=mipgap,
                timelimit=timelimit,
                num_threads=num_threads,
            )
        elif target_solver == "highs":
            self._optimize_highs_via_mps(
                log_to_console=log_to_console,
                mipgap=mipgap,
                timelimit=timelimit,
                num_threads=num_threads,
            )
        else:
            raise ValueError(
                f"Cannot optimize a '{self.backend.solver_name}' model with solver='{target_solver}'."
            )

    def optimize_with_rounding(
        self,
        rounding_strategy: str,
        max_rounding_iter: int,
        threshold: float = 0,
        mipgap: float = 1e-3,
        timelimit: int = 600,
        num_threads: int = 0,
        log_to_console: bool = False,
    ) -> None:
        result_backend, self.rounding_optimization_time, self.rounding_iterations = (
            optimize_with_rounding(
                model=self.backend,
                rounding_strategy=rounding_strategy,
                threshold=threshold,
                max_rounding_iter=max_rounding_iter,
                log_to_console=log_to_console,
                mipgap=mipgap,
                timelimit=timelimit,
                num_threads=num_threads,
            )
        )
        self.backend = ensure_backend(result_backend)
        self.model = self.backend.raw_model

    def check_feasible(self) -> bool:
        if self._highs_mps_instance is not None:
            status = self._highs_mps_instance.getModelStatus()
            return self._highs_mps_instance.modelStatusToString(status) == "Optimal"
        return self.backend.is_feasible()

    def write_ilp_mps(self, output_folder: str, instance_name: str):
        self.backend.write_iis(output_folder, instance_name)

    def get_objval(self) -> float:
        if self._highs_mps_instance is not None:
            return float(self._highs_mps_instance.getInfo().objective_function_value)
        return self.backend.get_objval()

    def get_status(self):
        if self._highs_mps_instance is not None:
            return self._highs_mps_instance.getModelStatus()
        return self.backend.get_status()

    def get_model(self):
        return self.model

    def get_solution(self) -> pd.DataFrame:
        if self._highs_mps_instance is not None:
            h = self._highs_mps_instance
            return pd.DataFrame(
                {
                    "varname": [h.getColName(i)[1] for i in range(h.getNumCol())],
                    "value": h.getSolution().col_value,
                }
            )
        return pd.DataFrame(self.backend.get_solution())

    def get_runtime(self) -> float:
        if self._highs_mps_instance is not None:
            return float(self._highs_mps_instance.getRunTime())
        return self.backend.get_runtime()

    def solve_for_lmp(self) -> dict:
        """Return the locational marginal price (LMP) at each node."""
        if self._highs_mps_instance is not None:
            raise NotImplementedError("This method is not implemented for HiGHs solver")
        model_fixed = self.backend.fixed()
        try:
            model_fixed.optimize(log_to_console=False)
            return model_fixed.get_duals(name_filter="flowBal")
        finally:
            model_fixed.dispose()

    def solve_for_export_capacity(
        self,
        shared_nodes: list,
        sim_horizon: int,
        step_k: int,
        hours_per_step: int = 24,
    ) -> pd.DataFrame:
        """Return the export capacity at the shared nodes."""
        model_fixed = self.backend.fixed()
        try:
            export_vars = model_fixed.add_vars(
                shared_nodes,
                range(1, sim_horizon + 1),
                vtype=VarType.CONTINUOUS,
                obj=-1.0,
                name="export",
            )
            model_fixed.update()

            for cname, constr in model_fixed.get_constrs().items():
                node, t = get_node_hour_from_flow_constraint(cname)
                if (node is not None) and (node in shared_nodes):
                    model_fixed.change_coeff(constr, export_vars[(node, t)], -1.0)

            model_fixed.optimize(log_to_console=False)

            export_capacity = pd.DataFrame(
                {
                    "varname": [
                        f"export[{node},{t}]" for (node, t) in export_vars.keys()
                    ],
                    "value": [
                        model_fixed.get_var_value(v) for v in export_vars.values()
                    ],
                }
            )
        finally:
            model_fixed.dispose()

        export_capacity = parse_node_variables(export_capacity, hours_per_step, step_k)
        return export_capacity.pivot(index="hour", columns="node", values="value")

    def solve_for_export_prices(
        self,
        shared_nodes: list,
        sim_horizon: int,
        step_k: int,
        hours_per_step: int = 24,
    ) -> pd.DataFrame:
        """The export prices are locational marginal prices at the shared nodes."""
        export_prices = parse_lmp(
            lmp=self.solve_for_lmp(),
            hours_per_step=hours_per_step,
            step_k=step_k,
        )
        export_prices = export_prices[export_prices["node"].isin(shared_nodes)]
        return export_prices.pivot(index="hour", columns="node", values="value")

    def print_added_constraints(self):
        added_constrs = sorted(
            {cname.split("[")[0] for cname in self.backend.get_constr_names()}
        )
        log_message = "\nAdded constraints:\n" + "\n".join(added_constrs)
        logger.warning(log_message)
