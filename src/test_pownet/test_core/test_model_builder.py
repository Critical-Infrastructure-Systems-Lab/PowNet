"""test_model_builder.py: Unit tests for the ModelBuilder class."""

import unittest
from unittest.mock import MagicMock, patch

from pownet import ModelBuilder

PATCH_BASE = "pownet.core.model_builder"


@patch(f"{PATCH_BASE}.SystemBuilder", autospec=True)
@patch(f"{PATCH_BASE}.EnergyStorageUnitBuilder", autospec=True)
@patch(f"{PATCH_BASE}.NonDispatchUnitBuilder", autospec=True)
@patch(f"{PATCH_BASE}.HydroUnitBuilder", autospec=True)
@patch(f"{PATCH_BASE}.ThermalUnitBuilder", autospec=True)
@patch(f"{PATCH_BASE}.PowerSystemModel", autospec=True)
@patch(f"{PATCH_BASE}.create_backend", autospec=True)
@patch(f"{PATCH_BASE}.SystemInput", autospec=True)
class TestModelBuilder(unittest.TestCase):

    def test_initialization(
        self,
        MockSystemInput,
        MockCreateBackend,
        MockPowerSystemModel,
        MockThermalBuilder,
        MockHydroBuilder,
        MockNonDispatchBuilder,
        MockStorageBuilder,
        MockSystemBuilder,
    ):
        mock_inputs = MockSystemInput(
            input_folder="dummy_path",
            model_name="test_model",
            year=2025,
            sim_horizon=24,
        )
        mock_inputs.model_id = "test_model_123"

        model_builder = ModelBuilder(inputs=mock_inputs)

        MockCreateBackend.assert_called_once_with(
            solver="gurobi", name="test_model_123"
        )
        self.assertEqual(model_builder.model, MockCreateBackend.return_value)
        model_builder.model.set_minimize.assert_called_once_with()

        registry = model_builder.registry
        MockThermalBuilder.assert_called_once_with(
            model_builder.model, mock_inputs, registry
        )
        MockHydroBuilder.assert_called_once_with(
            model_builder.model, mock_inputs, registry
        )
        MockNonDispatchBuilder.assert_called_once_with(
            model_builder.model, mock_inputs, registry
        )
        MockStorageBuilder.assert_called_once_with(
            model_builder.model, mock_inputs, registry
        )
        MockSystemBuilder.assert_called_once_with(
            model_builder.model, mock_inputs, registry
        )

        self.assertEqual(
            model_builder.builders,
            [
                MockThermalBuilder.return_value,
                MockHydroBuilder.return_value,
                MockNonDispatchBuilder.return_value,
                MockStorageBuilder.return_value,
                MockSystemBuilder.return_value,
            ],
        )

    def test_build_model(
        self,
        MockSystemInput,
        MockCreateBackend,
        MockPowerSystemModel,
        MockThermalBuilder,
        MockHydroBuilder,
        MockNonDispatchBuilder,
        MockStorageBuilder,
        MockSystemBuilder,
    ):
        mock_inputs = MockSystemInput(
            input_folder="dummy_path",
            model_name="test_model",
            year=2025,
            sim_horizon=24,
        )
        mock_inputs.model_id = "build_test"

        model_builder = ModelBuilder(inputs=mock_inputs)
        mock_backend = MockCreateBackend.return_value

        step_k = 1
        init_conds = {"some_unit": {"status": 1}}
        returned_model = model_builder.build(step_k, init_conds)

        for builder in model_builder.builders:
            builder.add_variables.assert_called_once_with(step_k=step_k)
            builder.set_fixed_objective_coeffs.assert_called_once_with()
            builder.update_variable_objective_coeffs.assert_called_once_with(
                step_k=step_k
            )
            builder.add_constraints.assert_called_once_with(
                step_k=step_k, init_conds=init_conds
            )

        mock_backend.update.assert_called_once_with()
        MockPowerSystemModel.assert_called_once_with(mock_backend)
        self.assertEqual(returned_model, MockPowerSystemModel.return_value)

    def test_update_model(
        self,
        MockSystemInput,
        MockCreateBackend,
        MockPowerSystemModel,
        MockThermalBuilder,
        MockHydroBuilder,
        MockNonDispatchBuilder,
        MockStorageBuilder,
        MockSystemBuilder,
    ):
        mock_inputs = MockSystemInput(
            input_folder="dummy_path",
            model_name="test_model",
            year=2025,
            sim_horizon=24,
        )
        mock_inputs.model_id = "update_test"

        model_builder = ModelBuilder(inputs=mock_inputs)
        mock_backend = MockCreateBackend.return_value

        step_k_update = 2
        init_conds_update = {"some_unit": {"status": 0}}
        returned_model = model_builder.update(step_k_update, init_conds_update)

        for builder in model_builder.builders:
            builder.update_variables.assert_called_once_with(step_k=step_k_update)
            builder.update_variable_objective_coeffs.assert_called_once_with(
                step_k=step_k_update
            )
            builder.update_constraints.assert_called_once_with(
                step_k=step_k_update, init_conds=init_conds_update
            )
            builder.set_fixed_objective_coeffs.assert_not_called()

        mock_backend.update.assert_called_once_with()
        MockPowerSystemModel.assert_called_once_with(mock_backend)
        self.assertEqual(returned_model, MockPowerSystemModel.return_value)

    def test_get_phydro(
        self,
        MockSystemInput,
        MockCreateBackend,
        MockPowerSystemModel,
        MockThermalBuilder,
        MockHydroBuilder,
        MockNonDispatchBuilder,
        MockStorageBuilder,
        MockSystemBuilder,
    ):
        mock_inputs = MockSystemInput(
            input_folder="dummy_path",
            model_name="test_model",
            year=2025,
            sim_horizon=24,
        )
        mock_inputs.model_id = "get_phydro_test_model"

        model_builder = ModelBuilder(inputs=mock_inputs)
        expected_phydro = MagicMock(name="phydro_var_dict")
        MockHydroBuilder.return_value.phydro = expected_phydro

        self.assertEqual(model_builder.get_phydro(), expected_phydro)

    def test_update_daily_hydropower_capacity(
        self,
        MockSystemInput,
        MockCreateBackend,
        MockPowerSystemModel,
        MockThermalBuilder,
        MockHydroBuilder,
        MockNonDispatchBuilder,
        MockStorageBuilder,
        MockSystemBuilder,
    ):
        mock_inputs = MockSystemInput(
            input_folder="dummy_path",
            model_name="test_model",
            year=2023,
            sim_horizon=24,
        )
        mock_inputs.model_id = "update_hydro_cap_model"

        model_builder = ModelBuilder(inputs=mock_inputs)
        mock_backend = MockCreateBackend.return_value
        mock_hydro_inst = MockHydroBuilder.return_value

        step_k = 5
        new_capacity = {("H1", 0): 100.0, ("H2", 0): 50.0}
        returned_model = model_builder.update_daily_hydropower_capacity(
            step_k, new_capacity
        )

        mock_hydro_inst.update_daily_hydropower_capacity.assert_called_once_with(
            step_k, new_capacity
        )
        mock_backend.update.assert_called_once_with()
        MockPowerSystemModel.assert_called_once_with(mock_backend)
        self.assertEqual(returned_model, MockPowerSystemModel.return_value)


if __name__ == "__main__":
    unittest.main(argv=["first-arg-is-ignored"], exit=False)
