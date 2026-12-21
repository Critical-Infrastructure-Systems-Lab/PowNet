"""gurobi_backend.py: SolverBackend implementation backed by gurobipy."""

import math
import os
from typing import Any, Iterable

from .base import INF, SolverBackend, VarType, flatten_index_keys, format_indexed_name


def _import_gurobipy():
    try:
        import gurobipy as gp
    except ImportError as exc:
        raise ImportError(
            "gurobipy is required for solver='gurobi'. "
            "Install it with `pip install pownet[gurobi]` or choose solver='highs'."
        ) from exc
    return gp


class GurobiBackend(SolverBackend):
    """Thin SolverBackend wrapping a native ``gurobipy.Model``."""

    def __init__(self, name: str = "", raw_model: Any = None) -> None:
        self._gp = _import_gurobipy()
        self._grb = self._gp.GRB
        if raw_model is not None:
            self._model = raw_model
        else:
            self._model = self._gp.Model(name)

    @property
    def solver_name(self) -> str:
        return "gurobi"

    @property
    def raw_model(self) -> Any:
        return self._model

    def _map_vtype(self, vtype: VarType) -> str:
        if vtype == VarType.CONTINUOUS:
            return self._grb.CONTINUOUS
        if vtype == VarType.BINARY:
            return self._grb.BINARY
        if vtype == VarType.INTEGER:
            return self._grb.INTEGER
        raise ValueError(f"Unsupported VarType: {vtype}")

    def _map_bound(self, val: float) -> float:
        if math.isinf(val):
            return self._grb.INFINITY if val > 0 else -self._grb.INFINITY
        return val

    # --- Variables ---
    def add_var(
        self,
        lb: float = 0.0,
        ub: float = INF,
        obj: float = 0.0,
        vtype: VarType = VarType.CONTINUOUS,
        name: str = "",
    ) -> Any:
        return self._model.addVar(
            lb=self._map_bound(lb),
            ub=self._map_bound(ub),
            obj=obj,
            vtype=self._map_vtype(vtype),
            name=name,
        )

    def add_vars(
        self,
        *indices: Iterable[Any],
        lb: float | dict[Any, float] = 0.0,
        ub: float | dict[Any, float] = INF,
        obj: float | dict[Any, float] = 0.0,
        vtype: VarType = VarType.CONTINUOUS,
        name: str = "",
    ) -> dict[Any, Any]:
        keys = flatten_index_keys(*indices)
        if not keys:
            return {}
        g_vtype = self._map_vtype(vtype)
        lb_is_dict = isinstance(lb, dict)
        ub_is_dict = isinstance(ub, dict)
        obj_is_dict = isinstance(obj, dict)
        default_lb = 0.0 if lb_is_dict else self._map_bound(lb)
        default_ub = self._grb.INFINITY if ub_is_dict else self._map_bound(ub)
        default_obj = 0.0 if obj_is_dict else obj

        variables = self._gp.tupledict()
        for key in keys:
            v_lb = self._map_bound(lb.get(key, 0.0)) if lb_is_dict else default_lb
            v_ub = self._map_bound(ub.get(key, INF)) if ub_is_dict else default_ub
            v_obj = obj.get(key, 0.0) if obj_is_dict else default_obj
            variables[key] = self._model.addVar(
                lb=v_lb,
                ub=v_ub,
                obj=v_obj,
                vtype=g_vtype,
                name=format_indexed_name(name, key),
            )
        return variables

    def set_var_ub(self, var: Any, ub: float) -> None:
        var.ub = self._map_bound(ub)

    def set_var_bounds(self, var: Any, lb: float, ub: float) -> None:
        var.lb = self._map_bound(lb)
        var.ub = self._map_bound(ub)

    def set_var_cost(self, var: Any, coeff: float) -> None:
        var.Obj = coeff

    def get_var_value(self, var: Any) -> float:
        return float(var.X)

    def get_vars_by_prefix(self, prefixes: list[str]) -> dict[str, Any]:
        prefix_set = set(prefixes)
        return {
            v.varName: v
            for v in self._model.getVars()
            if v.varName.split("[")[0] in prefix_set
        }

    # --- Expressions & Objective ---
    def qsum(self, terms: Iterable[Any]) -> Any:
        return self._gp.quicksum(terms)

    def set_minimize(self) -> None:
        self._model.ModelSense = self._grb.MINIMIZE

    def set_objective(self, expr: Any, sense: str = "min") -> None:
        g_sense = self._grb.MINIMIZE if sense == "min" else self._grb.MAXIMIZE
        self._model.setObjective(expr, sense=g_sense)

    # --- Constraints ---
    def add_constr(self, expr: Any, name: str = "") -> Any:
        return self._model.addConstr(expr, name=name)

    def add_constrs(
        self,
        constrs: dict[Any, Any],
        name: str = "",
    ) -> dict[Any, Any]:
        added = self._gp.tupledict()
        for key, expr in constrs.items():
            cname = format_indexed_name(name, key) if name else ""
            added[key] = self._model.addConstr(expr, name=cname)
        return added

    def set_constr_rhs(self, constr: Any, rhs: float) -> None:
        constr.RHS = rhs

    def remove_constrs(self, constrs: Any) -> None:
        if not constrs:
            return
        if isinstance(constrs, dict):
            self._model.remove(list(constrs.values()))
        else:
            self._model.remove(constrs)

    def change_coeff(self, constr: Any, var: Any, val: float) -> None:
        self._model.chgCoeff(constr, var, val)

    def get_constr_names(self) -> list[str]:
        return [c.ConstrName for c in self._model.getConstrs()]

    def get_constrs(self) -> dict[str, Any]:
        return {c.ConstrName: c for c in self._model.getConstrs()}

    # --- Lifecycle, Solving & Results ---
    def update(self) -> None:
        self._model.update()

    def optimize(
        self,
        log_to_console: bool = True,
        mipgap: float = 1e-3,
        timelimit: float = 600,
        num_threads: int = 0,
    ) -> None:
        self._model.Params.LogToConsole = int(bool(log_to_console))
        self._model.Params.MIPGap = mipgap
        self._model.Params.TimeLimit = timelimit
        self._model.Params.Threads = num_threads
        self._model.optimize()

    def is_feasible(self) -> bool:
        not_allowed = (
            self._grb.Status.INFEASIBLE,
            self._grb.Status.INF_OR_UNBD,
            self._grb.Status.UNBOUNDED,
        )
        return self._model.status not in not_allowed

    def is_optimal(self) -> bool:
        return self._model.status == self._grb.Status.OPTIMAL

    def is_infeasible(self) -> bool:
        return self._model.status == self._grb.Status.INFEASIBLE

    def get_status(self) -> Any:
        return self._model.status

    def get_objval(self) -> float:
        return float(self._model.objVal)

    def get_runtime(self) -> float:
        return float(self._model.Runtime)

    def get_solution(self) -> dict[str, list[Any]]:
        return {
            "varname": self._model.getAttr("varname"),
            "value": self._model.getAttr("X"),
        }

    def get_duals(self, name_filter: str | None = None) -> dict[str, float]:
        constrs = self._model.getConstrs()
        pi = self._model.getAttr("Pi", constrs)
        if name_filter is None:
            return {c.ConstrName: pi[i] for i, c in enumerate(constrs)}
        return {
            c.ConstrName: pi[i]
            for i, c in enumerate(constrs)
            if name_filter in c.ConstrName
        }

    def fixed(self) -> "GurobiBackend":
        return GurobiBackend(raw_model=self._model.fixed())

    def relax(self) -> "GurobiBackend":
        return GurobiBackend(raw_model=self._model.relax())

    def write_model(self, filepath: str) -> None:
        parent = os.path.dirname(filepath)
        if parent and not os.path.exists(parent):
            os.makedirs(parent)
        self._model.write(filepath)

    def write_iis(self, output_folder: str, instance_name: str) -> None:
        if not os.path.exists(output_folder):
            os.makedirs(output_folder)
        self._model.computeIIS()
        ilp_file = os.path.join(output_folder, f"infeasible_{instance_name}.ilp")
        self._model.write(ilp_file)
        self._model.write(ilp_file.replace(".ilp", ".mps"))

    def new_dict(self) -> dict[Any, Any]:
        return self._gp.tupledict()

    def dispose(self) -> None:
        self._model.dispose()
