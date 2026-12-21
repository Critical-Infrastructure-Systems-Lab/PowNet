"""Solver backend abstraction for PowNet optimization models."""

from .base import INF, SolverBackend, VarType, flatten_index_keys, format_indexed_name
from .factory import SUPPORTED_SOLVERS, create_backend, ensure_backend
from .gurobi_backend import GurobiBackend
from .highs_backend import HighsBackend

__all__ = [
    "INF",
    "SUPPORTED_SOLVERS",
    "SolverBackend",
    "VarType",
    "GurobiBackend",
    "HighsBackend",
    "create_backend",
    "ensure_backend",
    "flatten_index_keys",
    "format_indexed_name",
]
