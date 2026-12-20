"""base.py: Abstract SolverBackend interface and shared indexing helpers."""

from abc import ABC, abstractmethod
from enum import Enum
from itertools import product
from typing import Any, Iterable


INF = float("inf")


class VarType(str, Enum):
    """Solver-agnostic variable integrality types."""

    CONTINUOUS = "continuous"
    BINARY = "binary"
    INTEGER = "integer"


def flatten_index_keys(*indices: Iterable[Any]) -> list[Any]:
    """Build flattened index keys matching Gurobi's ``addVars(*indices)`` convention.

    Examples:
        - ``(range(1, 3),)`` -> ``[1, 2]``
        - ``(["G1"], range(1, 3))`` -> ``[("G1", 1), ("G1", 2)]``
        - ``([("A", "B")], range(1, 3))`` -> ``[("A", "B", 1), ("A", "B", 2)]``
    """
    index_lists = [list(idx) for idx in indices]
    if not index_lists:
        return []
    if len(index_lists) == 1:
        return index_lists[0]

    keys: list[Any] = []
    for combo in product(*index_lists):
        flat: list[Any] = []
        for elem in combo:
            if isinstance(elem, tuple):
                flat.extend(elem)
            else:
                flat.append(elem)
        keys.append(tuple(flat))
    return keys


def format_indexed_name(prefix: str, key: Any) -> str:
    """Format an indexed variable/constraint name as ``prefix[k1,k2]``."""
    if not prefix:
        return ""
    if isinstance(key, tuple):
        joined = ",".join(str(k) for k in key)
        return f"{prefix}[{joined}]"
    return f"{prefix}[{key}]"


class SolverBackend(ABC):
    """Thin solver-agnostic interface wrapping a native optimization model in memory."""

    @property
    @abstractmethod
    def solver_name(self) -> str:
        """Name of the underlying solver (e.g., ``'gurobi'`` or ``'highs'``)."""

    @property
    @abstractmethod
    def raw_model(self) -> Any:
        """Underlying native solver model object."""

    # --- Variables ---
    @abstractmethod
    def add_var(
        self,
        lb: float = 0.0,
        ub: float = INF,
        obj: float = 0.0,
        vtype: VarType = VarType.CONTINUOUS,
        name: str = "",
    ) -> Any:
        pass

    @abstractmethod
    def add_vars(
        self,
        *indices: Iterable[Any],
        lb: float | dict[Any, float] = 0.0,
        ub: float | dict[Any, float] = INF,
        obj: float | dict[Any, float] = 0.0,
        vtype: VarType = VarType.CONTINUOUS,
        name: str = "",
    ) -> dict[Any, Any]:
        pass

    @abstractmethod
    def set_var_ub(self, var: Any, ub: float) -> None:
        pass

    @abstractmethod
    def set_var_bounds(self, var: Any, lb: float, ub: float) -> None:
        pass

    @abstractmethod
    def set_var_cost(self, var: Any, coeff: float) -> None:
        pass

    def set_var_costs(
        self,
        variables: dict[Any, Any],
        coeffs: dict[Any, float],
        scale: float = 1.0,
    ) -> None:
        """Batch-assign linear objective coefficients on matching keys."""
        for key, coeff in coeffs.items():
            if key in variables:
                self.set_var_cost(variables[key], coeff * scale)

    def set_uniform_cost(self, variables: dict[Any, Any], coeff: float) -> None:
        """Assign the same linear objective coefficient to every variable in ``variables``."""
        for var in variables.values():
            self.set_var_cost(var, coeff)

    @abstractmethod
    def get_var_value(self, var: Any) -> float:
        pass

    @abstractmethod
    def get_vars_by_prefix(self, prefixes: list[str]) -> dict[str, Any]:
        pass

    # --- Expressions & Objective ---
    @abstractmethod
    def qsum(self, terms: Iterable[Any]) -> Any:
        pass

    @abstractmethod
    def set_minimize(self) -> None:
        pass

    @abstractmethod
    def set_objective(self, expr: Any, sense: str = "min") -> None:
        pass

    # --- Constraints ---
    @abstractmethod
    def add_constr(self, expr: Any, name: str = "") -> Any:
        pass

    @abstractmethod
    def add_constrs(
        self,
        constrs: dict[Any, Any],
        name: str = "",
    ) -> dict[Any, Any]:
        pass

    @abstractmethod
    def set_constr_rhs(self, constr: Any, rhs: float) -> None:
        pass

    @abstractmethod
    def remove_constrs(self, constrs: Any) -> None:
        pass

    @abstractmethod
    def change_coeff(self, constr: Any, var: Any, val: float) -> None:
        pass

    @abstractmethod
    def get_constr_names(self) -> list[str]:
        pass

    @abstractmethod
    def get_constrs(self) -> dict[str, Any]:
        """Return a mapping of ``{constraint_name: constraint_handle}``."""
        pass

    # --- Lifecycle, Solving & Results ---
    @abstractmethod
    def update(self) -> None:
        pass

    @abstractmethod
    def optimize(
        self,
        log_to_console: bool = True,
        mipgap: float = 1e-3,
        timelimit: float = 600,
        num_threads: int = 0,
    ) -> None:
        pass

    @abstractmethod
    def is_feasible(self) -> bool:
        pass

    @abstractmethod
    def is_optimal(self) -> bool:
        pass

    @abstractmethod
    def is_infeasible(self) -> bool:
        pass

    @abstractmethod
    def get_status(self) -> Any:
        pass

    @abstractmethod
    def get_objval(self) -> float:
        pass

    @abstractmethod
    def get_runtime(self) -> float:
        pass

    @abstractmethod
    def get_solution(self) -> dict[str, list[Any]]:
        pass

    @abstractmethod
    def get_duals(self, name_filter: str | None = None) -> dict[str, float]:
        pass

    @abstractmethod
    def fixed(self) -> "SolverBackend":
        pass

    @abstractmethod
    def relax(self) -> "SolverBackend":
        pass

    @abstractmethod
    def write_model(self, filepath: str) -> None:
        pass

    @abstractmethod
    def write_iis(self, output_folder: str, instance_name: str) -> None:
        pass

    def new_dict(self) -> dict[Any, Any]:
        """Create a backend-compatible mapping for storing variable or constraint handles."""
        return {}

    def dispose(self) -> None:
        """Release underlying native solver resources if applicable."""
        return
