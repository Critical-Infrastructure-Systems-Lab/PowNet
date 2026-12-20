"""basebuilder.py: This module defines the abstract base class for component builders in the Pownet framework."""

from abc import ABC, abstractmethod

import gurobipy as gp

from ..input import SystemInput
from .registry import VariableRegistry


class ComponentBuilder(ABC):
    """
    Abstract base class for component builders in the Pownet framework.

    This class defines the interface for building components, which includes methods for
    creating a model, adding variables, constraints, and objectives to the model.
    """

    def __init__(
        self,
        model: gp.Model,
        inputs: SystemInput,
        registry: VariableRegistry | None = None,
    ):
        self.model = model
        self.inputs = inputs
        self.registry: VariableRegistry = (
            registry if registry is not None else VariableRegistry()
        )
        self.sim_horizon = inputs.sim_horizon
        self.hours_per_step = inputs.hours_per_step
        self.timesteps = range(1, self.inputs.sim_horizon + 1)

    @abstractmethod
    def add_variables(self, step_k: int) -> None:
        pass

    @abstractmethod
    def get_fixed_objective_terms(self) -> gp.LinExpr:
        pass

    @abstractmethod
    def get_variable_objective_terms(self, step_k: int) -> gp.LinExpr:
        pass

    @abstractmethod
    def add_constraints(self, step_k: int, init_conds: dict) -> None:
        pass

    @abstractmethod
    def update_variables(self, step_k: int) -> None:
        pass

    @abstractmethod
    def update_constraints(self, step_k: int, init_conds: dict) -> None:
        pass

    @abstractmethod
    def get_variables(self) -> dict[str, gp.tupledict]:
        pass
