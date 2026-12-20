"""factory.py: Factory for instantiating solver backends by name."""

from .base import SolverBackend
from .gurobi_backend import GurobiBackend

SUPPORTED_SOLVERS = ("gurobi",)


def create_backend(solver: str = "gurobi", name: str = "") -> SolverBackend:
    """Create a ``SolverBackend`` instance for the requested solver."""
    solver_key = solver.lower()
    if solver_key == "gurobi":
        return GurobiBackend(name=name)
    raise ValueError(
        f"Unsupported solver backend '{solver}'. Supported backends: {SUPPORTED_SOLVERS}"
    )
