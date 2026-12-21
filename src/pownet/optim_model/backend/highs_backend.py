"""highs_backend.py: Native in-memory SolverBackend implementation backed by highspy."""

import logging
import math
import os
from dataclasses import dataclass
from typing import Any, Iterable

import highspy
import numpy as np

from .base import INF, SolverBackend, VarType, flatten_index_keys, format_indexed_name

logger = logging.getLogger(__name__)


@dataclass
class _HighsConstrRef:
    """Mutable row reference kept in sync across batch ``deleteRows`` compactions."""

    index: int
    sense: str  # "<=", ">=", "==", "range"
    name: str


class HighsBackend(SolverBackend):
    """Native in-memory SolverBackend wrapping ``highspy.Highs`` with zero file I/O."""

    def __init__(self, name: str = "", raw_model: Any = None) -> None:
        self._h: highspy.Highs = raw_model if raw_model is not None else highspy.Highs()
        self._name = name
        # Keep console silent during construction; optimize() sets the requested verbosity
        self._h.setOptionValue("log_to_console", False)

        # Lightweight metadata synced with the HiGHS LP columns and rows
        self._col_lb: list[float] = []
        self._col_ub: list[float] = []
        self._col_vars: list[Any] = []
        self._row_refs: list[_HighsConstrRef] = []
        self._last_col_values: list[float] | None = None

        if raw_model is not None:
            self._sync_from_raw_model()

    def _sync_from_raw_model(self) -> None:
        """Populate internal column/row tracking tables from an existing Highs instance."""
        lp = self._h.getLp()
        num_col = self._h.getNumCol()
        num_row = self._h.getNumRow()

        self._col_lb = [float(x) for x in lp.col_lower_]
        self._col_ub = [float(x) for x in lp.col_upper_]
        self._col_vars = [
            highspy.highs.highs_var(i, self._h)
            for i in range(num_col)
        ]

        self._row_refs = []
        for r in range(num_row):
            lo = float(lp.row_lower_[r])
            hi = float(lp.row_upper_[r])
            rname = self._h.getRowName(r)[1]
            self._row_refs.append(
                _HighsConstrRef(index=r, sense=self._infer_sense(lo, hi), name=rname)
            )
        self._last_col_values = None

    @staticmethod
    def _infer_sense(lo: float, hi: float) -> str:
        lo_inf = math.isinf(lo) and lo < 0
        hi_inf = math.isinf(hi) and hi > 0
        if lo_inf and not hi_inf:
            return "<="
        if hi_inf and not lo_inf:
            return ">="
        if lo == hi:
            return "=="
        return "range"

    @staticmethod
    def _map_bound(val: float) -> float:
        if math.isinf(val):
            return highspy.kHighsInf if val > 0 else -highspy.kHighsInf
        return float(val)

    @staticmethod
    def _map_vtype(vtype: VarType) -> Any:
        if vtype == VarType.CONTINUOUS:
            return highspy.HighsVarType.kContinuous
        if vtype in (VarType.BINARY, VarType.INTEGER):
            return highspy.HighsVarType.kInteger
        raise ValueError(f"Unsupported VarType: {vtype}")

    @property
    def solver_name(self) -> str:
        return "highs"

    @property
    def raw_model(self) -> Any:
        return self._h

    # --- Variables ---
    def add_var(
        self,
        lb: float = 0.0,
        ub: float = INF,
        obj: float = 0.0,
        vtype: VarType = VarType.CONTINUOUS,
        name: str = "",
    ) -> Any:
        # HiGHS has no distinct binary var type (BINARY maps to kInteger), so
        # cap the default infinite upper bound to 1.0 to enforce [0, 1] while
        # still honoring explicit bounds (e.g., fixing a binary var to 0 or 1).
        if vtype == VarType.BINARY:
            eff_lb = 0.0 if lb == 0.0 else float(lb)
            eff_ub = 1.0 if math.isinf(ub) else float(ub)
        else:
            eff_lb = self._map_bound(lb)
            eff_ub = self._map_bound(ub)

        var = self._h.addVariable(
            lb=eff_lb,
            ub=eff_ub,
            obj=float(obj),
            type=self._map_vtype(vtype),
            name=name,
        )
        self._col_lb.append(eff_lb)
        self._col_ub.append(eff_ub)
        self._col_vars.append(var)
        return var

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

        lb_is_dict = isinstance(lb, dict)
        ub_is_dict = isinstance(ub, dict)
        obj_is_dict = isinstance(obj, dict)
        default_ub = 1.0 if (vtype == VarType.BINARY and not ub_is_dict and math.isinf(ub)) else ub

        variables: dict[Any, Any] = {}
        for key in keys:
            v_lb = lb.get(key, 0.0) if lb_is_dict else lb
            v_ub = ub.get(key, INF) if ub_is_dict else default_ub
            v_obj = obj.get(key, 0.0) if obj_is_dict else obj
            variables[key] = self.add_var(
                lb=v_lb,
                ub=v_ub,
                obj=v_obj,
                vtype=vtype,
                name=format_indexed_name(name, key),
            )
        return variables

    def set_var_ub(self, var: Any, ub: float) -> None:
        idx = var.index
        eff_ub = self._map_bound(ub)
        self._col_ub[idx] = eff_ub
        self._h.changeColBounds(idx, self._col_lb[idx], eff_ub)

    def set_var_bounds(self, var: Any, lb: float, ub: float) -> None:
        idx = var.index
        eff_lb = self._map_bound(lb)
        eff_ub = self._map_bound(ub)
        self._col_lb[idx] = eff_lb
        self._col_ub[idx] = eff_ub
        self._h.changeColBounds(idx, eff_lb, eff_ub)

    def set_var_cost(self, var: Any, coeff: float) -> None:
        self._h.changeColCost(var.index, float(coeff))

    def set_var_costs(
        self,
        variables: dict[Any, Any],
        coeffs: dict[Any, float],
        scale: float = 1.0,
    ) -> None:
        indices = []
        values = []
        for key, coeff in coeffs.items():
            if key in variables:
                indices.append(variables[key].index)
                values.append(float(coeff * scale))
        if indices:
            # Batch C++ update (requires sorted unique column indices in HiGHS)
            order = np.argsort(indices)
            idx_arr = np.asarray(indices, dtype=np.int32)[order]
            val_arr = np.asarray(values, dtype=np.float64)[order]
            self._h.changeColsCost(len(idx_arr), idx_arr, val_arr)

    def set_uniform_cost(self, variables: dict[Any, Any], coeff: float) -> None:
        if not variables:
            return
        idx_arr = np.sort(
            np.asarray([v.index for v in variables.values()], dtype=np.int32)
        )
        val_arr = np.full(len(idx_arr), float(coeff), dtype=np.float64)
        self._h.changeColsCost(len(idx_arr), idx_arr, val_arr)

    def get_var_value(self, var: Any) -> float:
        if self._last_col_values is None:
            self._last_col_values = list(self._h.getSolution().col_value)
        return float(self._last_col_values[var.index])

    def get_vars_by_prefix(self, prefixes: list[str]) -> dict[str, Any]:
        prefix_set = set(prefixes)
        return {
            v.name: v
            for v in self._col_vars
            if v.name.split("[")[0] in prefix_set
        }

    # --- Expressions & Objective ---
    def qsum(self, terms: Iterable[Any]) -> Any:
        return self._h.qsum(terms)

    def set_minimize(self) -> None:
        self._h.changeObjectiveSense(highspy.ObjSense.kMinimize)

    def set_objective(self, expr: Any, sense: str = "min") -> None:
        self._h.setObjective(expr)
        h_sense = (
            highspy.ObjSense.kMinimize
            if sense == "min"
            else highspy.ObjSense.kMaximize
        )
        self._h.changeObjectiveSense(h_sense)

    # --- Constraints ---
    def add_constr(self, expr: Any, name: str = "") -> _HighsConstrRef:
        lo, hi = expr.bounds
        sense = self._infer_sense(float(lo), float(hi))
        cons = self._h.addConstr(expr, name=name)
        ref = _HighsConstrRef(index=cons.index, sense=sense, name=name or cons.name)
        self._row_refs.append(ref)
        return ref

    def add_constrs(
        self,
        constrs: dict[Any, Any],
        name: str = "",
    ) -> dict[Any, _HighsConstrRef]:
        added: dict[Any, _HighsConstrRef] = {}
        for key, expr in constrs.items():
            cname = format_indexed_name(name, key) if name else ""
            added[key] = self.add_constr(expr, name=cname)
        return added

    def set_constr_rhs(self, constr: _HighsConstrRef, rhs: float) -> None:
        rhs_f = float(rhs)
        if constr.sense == "<=":
            self._h.changeRowBounds(constr.index, -highspy.kHighsInf, rhs_f)
        elif constr.sense == ">=":
            self._h.changeRowBounds(constr.index, rhs_f, highspy.kHighsInf)
        elif constr.sense == "==":
            self._h.changeRowBounds(constr.index, rhs_f, rhs_f)
        else:
            raise ValueError(
                f"Cannot set single RHS on ranged constraint '{constr.name}'."
            )

    def remove_constrs(self, constrs: Any) -> None:
        if not constrs:
            return
        if isinstance(constrs, dict):
            refs = list(constrs.values())
        elif isinstance(constrs, (list, tuple, set)):
            refs = list(constrs)
        else:
            refs = [constrs]

        indices = sorted({r.index for r in refs if r.index >= 0})
        if not indices:
            return

        idx_arr = np.asarray(indices, dtype=np.int32)
        self._h.deleteRows(len(idx_arr), idx_arr)

        deleted_set = set(indices)
        new_refs: list[_HighsConstrRef] = []
        for old_idx, ref in enumerate(self._row_refs):
            if old_idx in deleted_set:
                ref.index = -1
            else:
                ref.index = len(new_refs)
                new_refs.append(ref)
        self._row_refs = new_refs

    def change_coeff(self, constr: _HighsConstrRef, var: Any, val: float) -> None:
        self._h.changeCoeff(constr.index, var.index, float(val))

    def get_constr_names(self) -> list[str]:
        return [ref.name for ref in self._row_refs]

    def get_constrs(self) -> dict[str, _HighsConstrRef]:
        return {ref.name: ref for ref in self._row_refs}

    # --- Lifecycle, Solving & Results ---
    def update(self) -> None:
        # HiGHS applies model modifications eagerly in memory
        return

    def optimize(
        self,
        log_to_console: bool = True,
        mipgap: float = 1e-3,
        timelimit: float = 600,
        num_threads: int = 0,
    ) -> None:
        self._h.setOptionValue("log_to_console", bool(log_to_console))
        self._h.setOptionValue("mip_rel_gap", float(mipgap))
        self._h.setOptionValue("time_limit", float(timelimit))
        self._h.setOptionValue("threads", int(num_threads))
        # Simplex is faster for pure LP subproblems (e.g., LMP/relaxed solves);
        # use "choose" for MIPs so HiGHS does not warn about solver="simplex".
        integrality = self._h.getLp().integrality_
        has_integrality = any(
            vt != highspy.HighsVarType.kContinuous for vt in integrality
        )
        self._h.setOptionValue("solver", "choose" if has_integrality else "simplex")

        self._last_col_values = None
        self._h.run()
        self._last_col_values = list(self._h.getSolution().col_value)

    def is_feasible(self) -> bool:
        not_allowed = (
            highspy.HighsModelStatus.kInfeasible,
            highspy.HighsModelStatus.kUnbounded,
            highspy.HighsModelStatus.kUnboundedOrInfeasible,
            highspy.HighsModelStatus.kNotset,
            highspy.HighsModelStatus.kModelError,
            highspy.HighsModelStatus.kSolveError,
        )
        return self._h.getModelStatus() not in not_allowed

    def is_optimal(self) -> bool:
        return self._h.getModelStatus() == highspy.HighsModelStatus.kOptimal

    def is_infeasible(self) -> bool:
        return self._h.getModelStatus() == highspy.HighsModelStatus.kInfeasible

    def get_status(self) -> Any:
        return self._h.getModelStatus()

    def get_objval(self) -> float:
        return float(self._h.getInfo().objective_function_value)

    def get_runtime(self) -> float:
        return float(self._h.getRunTime())

    def get_solution(self) -> dict[str, list[Any]]:
        if self._last_col_values is None:
            self._last_col_values = list(self._h.getSolution().col_value)
        return {
            "varname": [v.name for v in self._col_vars],
            "value": list(self._last_col_values),
        }

    def get_duals(self, name_filter: str | None = None) -> dict[str, float]:
        row_duals = self._h.getSolution().row_dual
        if name_filter is None:
            return {ref.name: float(row_duals[ref.index]) for ref in self._row_refs}
        return {
            ref.name: float(row_duals[ref.index])
            for ref in self._row_refs
            if name_filter in ref.name
        }

    def _clone_lp(self) -> highspy.Highs:
        clone = highspy.Highs()
        clone.setOptionValue("log_to_console", False)
        clone.passModel(self._h.getLp())
        return clone

    def fixed(self) -> "HighsBackend":
        """Return a continuous LP clone with all integer/binary variables fixed to solved values."""
        if self._last_col_values is None:
            self._last_col_values = list(self._h.getSolution().col_value)

        lp = self._h.getLp()
        int_cols = [
            i
            for i, vtype in enumerate(lp.integrality_)
            if vtype != highspy.HighsVarType.kContinuous
        ]

        clone = self._clone_lp()
        if int_cols:
            idx_arr = np.asarray(int_cols, dtype=np.int32)
            cont_types = [highspy.HighsVarType.kContinuous] * len(int_cols)
            clone.changeColsIntegrality(len(idx_arr), idx_arr, cont_types)

            fixed_vals = np.asarray(
                [float(round(self._last_col_values[i])) for i in int_cols],
                dtype=np.float64,
            )
            clone.changeColsBounds(len(idx_arr), idx_arr, fixed_vals, fixed_vals)

        return HighsBackend(name=f"{self._name}_fixed", raw_model=clone)

    def relax(self) -> "HighsBackend":
        """Return a continuous LP relaxation clone of the model."""
        lp = self._h.getLp()
        int_cols = [
            i
            for i, vtype in enumerate(lp.integrality_)
            if vtype != highspy.HighsVarType.kContinuous
        ]

        clone = self._clone_lp()
        if int_cols:
            idx_arr = np.asarray(int_cols, dtype=np.int32)
            cont_types = [highspy.HighsVarType.kContinuous] * len(int_cols)
            clone.changeColsIntegrality(len(idx_arr), idx_arr, cont_types)

        return HighsBackend(name=f"{self._name}_relaxed", raw_model=clone)

    def write_model(self, filepath: str) -> None:
        parent = os.path.dirname(filepath)
        if parent and not os.path.exists(parent):
            os.makedirs(parent)
        self._h.writeModel(filepath)

    def write_iis(self, output_folder: str, instance_name: str) -> None:
        if not os.path.exists(output_folder):
            os.makedirs(output_folder)
        mps_file = os.path.join(output_folder, f"infeasible_{instance_name}.mps")
        self._h.writeModel(mps_file)

        # HiGHS supports irreducible IIS extraction for infeasible LPs
        lp = self._h.getLp()
        has_int = any(
            vtype != highspy.HighsVarType.kContinuous for vtype in lp.integrality_
        )
        if not has_int:
            self._h.setOptionValue(
                "iis_strategy", int(highspy.IisStrategy.kIisStrategyIrreducible)
            )
            status, iis = self._h.getIis()
            if status == highspy.HighsStatus.kOk:
                iis_lp = os.path.join(output_folder, f"infeasible_{instance_name}_iis.lp")
                self._h.writeIisModel(iis_lp)
                logger.warning(
                    "HiGHS IIS found (%d rows, %d cols); wrote %s",
                    len(iis.row_index_),
                    len(iis.col_index_),
                    iis_lp,
                )
        else:
            logger.warning(
                "HiGHS IIS extraction is LP-only; wrote infeasible MILP to %s", mps_file
            )
