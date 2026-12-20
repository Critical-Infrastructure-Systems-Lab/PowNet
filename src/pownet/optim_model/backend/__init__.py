"""Solver backend abstraction for PowNet optimization models."""

from .base import INF, SolverBackend, VarType, flatten_index_keys, format_indexed_name
from .factory import create_backend, ensure_backend
from .gurobi_backend import GurobiBackend

__all__ = [
    "INF",
    "SolverBackend",
    "VarType",
    "GurobiBackend",
    "create_backend",
    "ensure_backend",
    "flatten_index_keys",
    "format_indexed_name",
]
