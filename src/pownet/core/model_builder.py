"""builder.py: This module contains the ModelBuilder class, which is responsible
for constructing and updating the optimization model for the power system.
"""

from ..input import SystemInput

from gurobipy import GRB
import gurobipy as gp

from ..optim_model import PowerSystemModel
from ..builder.basebuilder import ComponentBuilder
from ..builder.registry import VariableRegistry
from ..builder.thermal import ThermalUnitBuilder
from ..builder.hydro import HydroUnitBuilder
from ..builder.nondispatch import NonDispatchUnitBuilder
from ..builder.energy_storage import EnergyStorageUnitBuilder
from ..builder.system import SystemBuilder


class ModelBuilder:
    def __init__(self, inputs: SystemInput) -> None:
        self.inputs = inputs
        self.model: gp.Model = gp.Model(self.inputs.model_id)
        self.model.ModelSense = GRB.MINIMIZE
        self.registry: VariableRegistry = VariableRegistry()

        # Instantiate specialized builders sharing the model, inputs, and variable registry
        self.thermal_builder = ThermalUnitBuilder(
            self.model, self.inputs, self.registry
        )
        self.hydro_builder = HydroUnitBuilder(self.model, self.inputs, self.registry)
        self.nondispatch_builder = NonDispatchUnitBuilder(
            self.model, self.inputs, self.registry
        )
        self.storage_builder = EnergyStorageUnitBuilder(
            self.model, self.inputs, self.registry
        )
        self.system_builder = SystemBuilder(self.model, self.inputs, self.registry)

        self.builders: list[ComponentBuilder] = [
            self.thermal_builder,
            self.hydro_builder,
            self.nondispatch_builder,
            self.storage_builder,
            self.system_builder,
        ]

    def build(self, step_k: int, init_conds: dict[str, dict]) -> PowerSystemModel:
        """Build the initial optimization model by delegating to specialized builders."""

        ###########################################
        # Add variables
        ###########################################
        for builder in self.builders:
            builder.add_variables(step_k=step_k)

        ###########################################
        # Set Objective Function Coefficients
        ###########################################
        for builder in self.builders:
            builder.set_fixed_objective_coeffs()
        for builder in self.builders:
            builder.update_variable_objective_coeffs(step_k=step_k)

        ###########################################
        # Add Constraints
        ###########################################
        for builder in self.builders:
            builder.add_constraints(step_k=step_k, init_conds=init_conds)

        self.model.update()
        return PowerSystemModel(self.model)

    def update(self, step_k: int, init_conds: dict[str, dict]) -> PowerSystemModel:
        """Update the existing model for a new step_k by delegating to specialized builders."""

        ###########################################
        # Update variables
        ###########################################
        for builder in self.builders:
            builder.update_variables(step_k=step_k)

        ###########################################
        # Update Objective Function Coefficients
        ###########################################
        for builder in self.builders:
            builder.update_variable_objective_coeffs(step_k=step_k)

        ###########################################
        # Update Constraints
        ###########################################
        for builder in self.builders:
            builder.update_constraints(step_k=step_k, init_conds=init_conds)

        self.model.update()
        return PowerSystemModel(self.model)

    def get_phydro(self) -> gp.tupledict:
        """Get the hydro power variable from the model."""
        return self.hydro_builder.phydro

    def update_daily_hydropower_capacity(
        self, step_k: int, new_capacity: dict[tuple[str, int], float]
    ) -> PowerSystemModel:
        """Update the daily hydro capacity in the model."""
        self.hydro_builder.update_daily_hydropower_capacity(step_k, new_capacity)
        self.model.update()
        return PowerSystemModel(self.model)
