"""factory.py: Factory for instantiating solver backends by name."""

from typing import Any

from .base import SolverBackend
from .gurobi_backend import GurobiBackend
from .highs_backend import HighsBackend

SUPPORTED_SOLVERS = ("gurobi", "highs")


def create_backend(solver: str = "gurobi", name: str = "") -> SolverBackend:
    """Create a ``SolverBackend`` instance for the requested solver."""
    solver_key = solver.lower()
    if solver_key == "gurobi":
        return GurobiBackend(name=name)
    if solver_key == "highs":
        return HighsBackend(name=name)
    raise ValueError(
        f"Unsupported solver backend '{solver}'. Supported backends: {SUPPORTED_SOLVERS}"
    )


def ensure_backend(model: Any) -> SolverBackend:
    """Return ``model`` unchanged if already a ``SolverBackend``, else wrap a native solver model."""
    if isinstance(model, SolverBackend):
        return model
    if type(model).__module__.startswith("highspy"):
        return HighsBackend(raw_model=model)
    return GurobiBackend(raw_model=model)
