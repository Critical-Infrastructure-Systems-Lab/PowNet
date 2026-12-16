"""input.py: SystemInput class loads and checks the input data. It is used by other PowNet objects to access the input data."""

from datetime import datetime
import logging
import textwrap

import gurobipy as gp
import pandas as pd

from .input_loader import CsvInputLoader, NONDISPATCH_SPECS
from .input_models import SimulationConfig
from .input_validator import InputValidator

logger = logging.getLogger(__name__)


class SystemInput:
    def __init__(
        self,
        input_folder: str,
        model_name: str,
        year: int,
        sim_horizon: int,
        num_sim_days: int = 365,
        use_spin_var: bool = True,
        dc_opf: str = "kirchhoff",
        use_nondispatch_status_var: bool = False,
        spin_reserve_factor: float = 0.15,
        spin_reserve_mw: float = None,
        gen_loss_factor: float = 0.01,
        line_loss_factor: float = 0.0001,
        line_capacity_factor: float = 0.9,
        load_shortfall_penalty_factor: float = 1000,
        load_curtail_penalty_factor: float = 1000,
        spin_shortfall_penalty_factor: float = 900,
        ess_discharge_shortfall_penalty_factor: float = 900,
    ) -> None:
        """This class reads the input data for the power system model.

        Args:
            input_folder (str): Path to the folder containing the input data.
            model_name (str): Name of the model.
            year (int): Year of the simulation.
            sim_horizon (int): Simulation horizon in hours.
            num_sim_days (int): Number of days in the simulation. Default is 365.
            use_spin_var (bool): Whether to use spin reserve variable. Default is True.
            use_nondispatch_status_var (bool): Whether to use nondispatch status variable. Default is False.
            dc_opf (str): DC OPF formulation. Can be "kirchhoff" or "voltage_angle". Default is "kirchhoff".
            spin_reserve_factor (float): Spin reserve factor. Default is 0.15.
            spin_reserve_mw (float): Spin reserve in MW. Default is None.
            gen_loss_factor (float): Generator loss factor. Default is 0.01.
            line_loss_factor (float): Line loss factor. Default is 0.0001.
            line_capacity_factor (float): Line capacity factor. Default is 0.9.
            load_shortfall_penalty_factor (float): Load shortfall penalty factor. Default is 1000.
            load_curtail_penalty_factor (float): Load curtail penalty factor. Default is 1000.
            spin_shortfall_penalty_factor (float): Spin shortfall penalty factor. Default is 900.
            ess_discharge_shortfall_penalty_factor (float): ESS discharge shortfall penalty factor. Default is 900.
        """

        self.config: SimulationConfig = SimulationConfig(
            input_folder=input_folder,
            model_name=model_name,
            year=year,
            sim_horizon=sim_horizon,
            num_sim_days=num_sim_days,
            use_spin_var=use_spin_var,
            dc_opf=dc_opf,
            use_nondispatch_status_var=use_nondispatch_status_var,
            spin_reserve_factor=spin_reserve_factor,
            spin_reserve_mw=spin_reserve_mw,
            gen_loss_factor=gen_loss_factor,
            line_loss_factor=line_loss_factor,
            line_capacity_factor=line_capacity_factor,
            load_shortfall_penalty_factor=load_shortfall_penalty_factor,
            load_curtail_penalty_factor=load_curtail_penalty_factor,
            spin_shortfall_penalty_factor=spin_shortfall_penalty_factor,
            ess_discharge_shortfall_penalty_factor=ess_discharge_shortfall_penalty_factor,
        )

        # The timestamp is used to create a unique folder for the model
        self.timestamp: str = datetime.now().strftime("%Y%m%d_%H%M")
        self.model_id: str = f"{self.timestamp}_{self.model_name}_{self.sim_horizon}"

        #################
        # Complex attributes that will be defined in load_data
        #################

        # Thermal units
        self.thermal_unit_node: dict[str, str] = {}

        self.thermal_fixed_cost: dict[str, float] = {}
        self.thermal_opex: dict[str, float] = {}
        self.thermal_startup_cost: dict[str, float] = {}
        self.thermal_heat_rate: dict[str, float] = {}

        self.thermal_rated_capacity: dict[str, float] = {}
        self.thermal_derated_capacity: pd.DataFrame = pd.DataFrame()
        self.thermal_min_capacity: dict[str, float] = {}

        self.TD: dict[str, int] = {}
        self.TU: dict[str, int] = {}
        self.SD: dict[str, float] = {}
        self.SU: dict[str, float] = {}
        self.RD: dict[str, float] = {}
        self.RU: dict[str, float] = {}

        # Energy storage
        self.ess_unit_attach: dict[str, str] = {}
        self.ess_attach_unit: dict[str, list[str]] = {}

        self.ess_hydro_units: dict[str, list[str]] = {}
        self.ess_daily_hydro_units: dict[str, list[str]] = {}
        self.ess_weekly_hydro_units: dict[str, list[str]] = {}
        self.ess_solar_units: dict[str, list[str]] = {}
        self.ess_wind_units: dict[str, list[str]] = {}
        self.ess_thermal_units: dict[str, list[str]] = {}
        self.ess_substation_units: dict[str, list[str]] = {}

        self.ess_max_charge: dict[str, float] = {}
        self.ess_max_discharge: dict[str, float] = {}
        self.ess_max_capacity: dict[str, float] = {}
        self.ess_min_capacity: dict[str, float] = {}
        self.ess_charge_efficiency: dict[str, float] = {}
        self.ess_discharge_efficiency: dict[str, float] = {}
        self.ess_self_discharge_rate: dict[str, float] = {}
        self.ess_derated_capacity: pd.DataFrame = pd.DataFrame()

        # Demand
        self.demand: pd.DataFrame = pd.DataFrame()
        self.total_demand: pd.Series = pd.Series()
        self.demand_nodes: list[str] = []
        self.max_demand_node: str = ""

        # Hydropower (hourly and daily timeseries)
        self.hydro_contracted_capacity: dict[str, float] = {}
        self.hydro_capacity: pd.DataFrame = pd.DataFrame()
        self.hydro_min_capacity: pd.DataFrame = pd.DataFrame()
        self.hydro_max_capacity: dict[str, float] = {}
        self.hydro_unit_node: dict[str, str] = {}
        self.daily_hydro_capacity: pd.DataFrame = pd.DataFrame()
        self.daily_hydro_unit_node: dict[str, str] = {}
        self.weekly_hydro_capacity: pd.DataFrame = pd.DataFrame()
        self.weekly_hydro_unit_node: dict[str, str] = {}

        self.solar_contracted_capacity: dict[str, float] = {}
        self.solar_capacity: pd.DataFrame = pd.DataFrame()
        self.solar_max_capacity: dict[str, float] = {}
        self.solar_unit_node: dict[str, str] = {}

        self.wind_contracted_capacity: dict[str, float] = {}
        self.wind_capacity: pd.DataFrame = pd.DataFrame()
        self.wind_max_capacity: dict[str, float] = {}
        self.wind_unit_node: dict[str, str] = {}

        self.import_contracted_capacity: dict[str, float] = {}
        self.import_capacity: pd.DataFrame = pd.DataFrame()
        self.import_max_capacity: dict[str, float] = {}
        self.import_unit_node: dict[str, str] = {}

        self.edges: gp.tuplelist = gp.tuplelist()
        self.line_capacity: pd.DataFrame = pd.DataFrame()
        self.rated_line_capacities: dict[tuple[str, str], int] = {}
        self.line_locations: pd.DataFrame = pd.DataFrame()
        self.susceptance: pd.DataFrame = pd.DataFrame()
        self.cycle_map: dict = {}

        self.max_line_capacity: int = 0
        self.spin_requirement: pd.Series = pd.Series()

        self.fuelmap: dict[str, str] = {}  # Maps each unit to its fuel type

        # Maps a unit to its contracted price
        self.fuel_contracts: dict[str, str] = {}
        self.nondispatch_contracts: dict[str, str] = {}
        self.ess_contracts: dict[str, str] = {}
        # Contract costs are dicts of (contract, timestep) -> cost_per_mw
        self.contract_costs: dict[tuple[str, int], float] = {}

        # List of units
        self.thermal_units: list[str] = []
        self.thermal_must_take_units: list[str] = []

        self.hydro_units: list[str] = []
        self.solar_units: list[str] = []
        self.wind_units: list[str] = []
        self.import_units: list[str] = []
        self.all_generators: set[str] = set()

        self.storage_units: list = []

        self.hydro_must_take_units: list[str] = []
        self.daily_hydro_must_take_units: list[str] = []
        self.weekly_hydro_must_take_units: list[str] = []
        self.solar_must_take_units: list[str] = []
        self.wind_must_take_units: list[str] = []
        self.import_must_take_units: list[str] = []

        # Generators by node
        self.node_generator: dict[str, list[str]] = {}

        # Edges by node
        self.nodes: set[str] = set(["b1"])  # Will get overwritten by the actual nodes
        self.node_edge: dict[str, list[str]] = {}

    @classmethod
    def from_config(cls, config: SimulationConfig) -> "SystemInput":
        """Construct a SystemInput directly from a SimulationConfig instance."""
        return cls(
            input_folder=config.input_folder,
            model_name=config.model_name,
            year=config.year,
            sim_horizon=config.sim_horizon,
            num_sim_days=config.num_sim_days,
            use_spin_var=config.use_spin_var,
            dc_opf=config.dc_opf,
            use_nondispatch_status_var=config.use_nondispatch_status_var,
            spin_reserve_factor=config.spin_reserve_factor,
            spin_reserve_mw=config.spin_reserve_mw,
            gen_loss_factor=config.gen_loss_factor,
            line_loss_factor=config.line_loss_factor,
            line_capacity_factor=config.line_capacity_factor,
            load_shortfall_penalty_factor=config.load_shortfall_penalty_factor,
            load_curtail_penalty_factor=config.load_curtail_penalty_factor,
            spin_shortfall_penalty_factor=config.spin_shortfall_penalty_factor,
            ess_discharge_shortfall_penalty_factor=config.ess_discharge_shortfall_penalty_factor,
        )

    # --- Backward-compatible config attribute shims ---

    @property
    def model_name(self) -> str:
        return self.config.model_name

    @model_name.setter
    def model_name(self, value: str) -> None:
        self.config.model_name = value

    @property
    def model_dir(self) -> str:
        return self.config.model_dir

    @property
    def year(self) -> int:
        return self.config.year

    @year.setter
    def year(self, value: int) -> None:
        self.config.year = value

    @property
    def sim_horizon(self) -> int:
        return self.config.sim_horizon

    @sim_horizon.setter
    def sim_horizon(self, value: int) -> None:
        self.config.sim_horizon = value

    @property
    def num_sim_days(self) -> int:
        return self.config.num_sim_days

    @num_sim_days.setter
    def num_sim_days(self, value: int) -> None:
        self.config.num_sim_days = value

    @property
    def num_sim_hours(self) -> int:
        return self.config.num_sim_hours

    @property
    def use_spin_var(self) -> bool:
        return self.config.use_spin_var

    @use_spin_var.setter
    def use_spin_var(self, value: bool) -> None:
        self.config.use_spin_var = value

    @property
    def use_nondispatch_status_var(self) -> bool:
        return self.config.use_nondispatch_status_var

    @use_nondispatch_status_var.setter
    def use_nondispatch_status_var(self, value: bool) -> None:
        self.config.use_nondispatch_status_var = value

    @property
    def dc_opf(self) -> str:
        return self.config.dc_opf

    @dc_opf.setter
    def dc_opf(self, value: str) -> None:
        self.config.dc_opf = value

    @property
    def spin_reserve_factor(self) -> float:
        return self.config.spin_reserve_factor

    @spin_reserve_factor.setter
    def spin_reserve_factor(self, value: float) -> None:
        self.config.spin_reserve_factor = value

    @property
    def spin_reserve_mw(self) -> float | None:
        return self.config.spin_reserve_mw

    @spin_reserve_mw.setter
    def spin_reserve_mw(self, value: float | None) -> None:
        self.config.spin_reserve_mw = value

    @property
    def gen_loss_factor(self) -> float:
        return self.config.gen_loss_factor

    @gen_loss_factor.setter
    def gen_loss_factor(self, value: float) -> None:
        self.config.gen_loss_factor = value

    @property
    def line_loss_factor(self) -> float:
        return self.config.line_loss_factor

    @line_loss_factor.setter
    def line_loss_factor(self, value: float) -> None:
        self.config.line_loss_factor = value

    @property
    def line_capacity_factor(self) -> float:
        return self.config.line_capacity_factor

    @line_capacity_factor.setter
    def line_capacity_factor(self, value: float) -> None:
        self.config.line_capacity_factor = value

    @property
    def load_shortfall_penalty_factor(self) -> float:
        return self.config.load_shortfall_penalty_factor

    @load_shortfall_penalty_factor.setter
    def load_shortfall_penalty_factor(self, value: float) -> None:
        self.config.load_shortfall_penalty_factor = value

    @property
    def load_curtail_penalty_factor(self) -> float:
        return self.config.load_curtail_penalty_factor

    @load_curtail_penalty_factor.setter
    def load_curtail_penalty_factor(self, value: float) -> None:
        self.config.load_curtail_penalty_factor = value

    @property
    def spin_shortfall_penalty_factor(self) -> float:
        return self.config.spin_shortfall_penalty_factor

    @spin_shortfall_penalty_factor.setter
    def spin_shortfall_penalty_factor(self, value: float) -> None:
        self.config.spin_shortfall_penalty_factor = value

    @property
    def ess_discharge_shortfall_penalty_factor(self) -> float:
        return self.config.ess_discharge_shortfall_penalty_factor

    @ess_discharge_shortfall_penalty_factor.setter
    def ess_discharge_shortfall_penalty_factor(self, value: float) -> None:
        self.config.ess_discharge_shortfall_penalty_factor = value

    def load_thermal_unit_params(self):
        """Load the techno-economic parameters of thermal units from thermal_unit.csv."""
        CsvInputLoader(self.model_dir).load_thermal(self)

    def load_ess_params(self):
        """Load the techno-economic parameters of energy storage systems from energy_storage.csv."""
        CsvInputLoader(self.model_dir).load_ess(self)

    def load_data(self):
        """Load the input data for the power system model.
        Timeseries are loaded as dataframes with the index starting at 1.
        """
        CsvInputLoader(self.model_dir).load_into(self)

    def check_data(self):
        """
        Perform checks on the input data to ensure consistency and correctness.
        """
        InputValidator.validate(self)

    def print_summary(self):
        input_summary = textwrap.dedent(
            f"""
        \n\nPowNet Input Data Summary:
        {'Timestamp':<25} = {self.timestamp}
        {'Model name':<25} = {self.model_name}
        {'Year':<25} = {self.year}
        ---- System characteristics ----
        {'No. of nodes':<25} = {len(self.nodes)}
        {'No. of edges':<25} = {len(self.edges)}
        {'No. of thermal units':<25} = {len(self.thermal_unit_node)}
        {'No. of demand nodes':<25} = {len(self.demand_nodes)}
        {'Peak demand':<25} = {round(self.total_demand.max())} MW

        ---- Renewable capacities ----
        {'Hydropower units':<25} = {len(self.hydro_unit_node)}
        {'Daily hydropower units':<25} = {len(self.daily_hydro_unit_node)}
        {'Weekly hydropower units':<25} = {len(self.weekly_hydro_unit_node)}
        {'Solar units':<25} = {len(self.solar_unit_node)}
        {'Wind units':<25} = {len(self.wind_unit_node)}
        {'Import units':<25} = {len(self.import_unit_node)}

        ---- Energy storage ----
        {'No. of hydropower with ESS':<25} = {len(self.ess_hydro_units)}
        {'No. of daily hydropower with ESS':<25} = {len(self.ess_daily_hydro_units)}
        {'No. of weekly hydropower with ESS':<25} = {len(self.ess_weekly_hydro_units)}
        {'No. of Solar with ESS':<25} = {len(self.ess_solar_units)}
        {'No. of Wind with ESS':<25} = {len(self.ess_wind_units)}
        {'No. of Thermal units with ESS':<25} = {len(self.ess_thermal_units)}
        {'No. of Grid ESS':<25} = {len(self.ess_substation_units)}

        ---- Modeling parameters ----
        {'Simulation horizon':<25} = {self.sim_horizon} hours
        {'Number of simulation days':<25} = {self.num_sim_days}
        {'Use spin variable':<25} = {self.use_spin_var}
        {'Power flow':<25} = {self.dc_opf}
        {'Spin reserve factor:':<25} = {self.spin_reserve_factor if self.spin_reserve_mw is None else 'Use an absolute value in MW.'}
        {'Spin reserve amount (MW):':<25} = {self.spin_reserve_mw if self.spin_reserve_mw is not None else 'Using a factor.'}
        {'Generation loss factor':<25} = {self.gen_loss_factor}
        {'Line loss factor':<25} = {self.line_loss_factor}
        {'Line capacity factor':<25} = {self.line_capacity_factor}
        {'Load shortfall penalty':<25} = {self.load_shortfall_penalty_factor}
        {'Reserve shortfall penalty':<25} = {self.spin_shortfall_penalty_factor}\n

        """
        )
        logger.info(input_summary)

    def load_and_check_data(self):
        """Load and check the input data."""
        self.load_data()
        self.check_data()
        self.print_summary()

    def update_capacity(self, capacity_df: pd.DataFrame, unit_type: str) -> None:
        """Update a capacity timeseries of a given unit type (hydro, solar, wind, and import).

        Args:
            capacity_df: The new capacity timeseries.
            unit_type: The type of the unit (hydro, solar, wind, import).

        Raises:
            ValueError: If the given unit type is not supported.
            ValueError: If the length of the timeseries does not match the existing capacity timeseries.
            ValueError: If the timeseries does not contain all units of the given type.
        """

        allowed_unit_types = {spec.unit_type for spec in NONDISPATCH_SPECS}
        if unit_type not in allowed_unit_types:
            raise ValueError(f"Given unit type: {unit_type} not supported.")

        current_capacity = getattr(self, f"{unit_type}_capacity")

        if len(capacity_df) != len(current_capacity):
            raise ValueError(
                f"PowNet: The length of the {unit_type} timeseries must remain the same."
            )

        # Check that index matches
        if not capacity_df.index.equals(current_capacity.index):
            raise ValueError(
                f"PowNet: The index of the {unit_type} timeseries must remain the same."
            )

        # Check that all units are present
        if set(capacity_df.columns) != set(current_capacity.columns):
            raise ValueError(
                "PowNet: Unit names in the capacity timeseries must remain the same."
            )
        # Save a copy to prevent unintended changes
        setattr(self, f"{unit_type}_capacity", capacity_df.copy())

    def get_unit_contracts(self) -> dict[str, str]:
        all_contracts = self.fuel_contracts.copy()
        all_contracts.update(self.nondispatch_contracts)
        all_contracts.update(self.ess_contracts)
        return all_contracts
