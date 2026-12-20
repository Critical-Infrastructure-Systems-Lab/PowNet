"""input.py: SystemInput class loads and checks the input data. It is used by other PowNet objects to access the input data."""

from datetime import datetime
import logging
import textwrap

import pandas as pd

from .input_loader import CsvInputLoader, NONDISPATCH_SPECS
from .input_models import (
    ContractData,
    DemandData,
    NetworkData,
    NondispatchGroup,
    SimulationConfig,
    StorageData,
    ThermalData,
)
from .input_validator import InputValidator

logger = logging.getLogger(__name__)


def _proxy(container: str, attr: str, readonly: bool = False) -> property:
    """Create a backward-compatible property delegating to a sub-model field."""
    fget = lambda self: getattr(getattr(self, container), attr)
    if readonly:
        return property(fget=fget)
    fset = lambda self, value: setattr(getattr(self, container), attr, value)
    return property(fget=fget, fset=fset)


def _nd_proxy(unit_type: str, attr: str) -> property:
    """Create a backward-compatible property delegating to self.nondispatch[unit_type]."""
    return property(
        fget=lambda self: getattr(self.nondispatch[unit_type], attr),
        fset=lambda self, value: setattr(self.nondispatch[unit_type], attr, value),
    )


class SystemInput:
    """Facade composing PowNet's configuration and domain input dataclasses.

    Domain data is grouped into structured sub-models:
    - ``config`` (:class:`SimulationConfig`)
    - ``thermal`` (:class:`ThermalData`)
    - ``storage`` (:class:`StorageData`)
    - ``demand_data`` (:class:`DemandData`)
    - ``nondispatch`` (``dict[str, NondispatchGroup]``)
    - ``network`` (:class:`NetworkData`)
    - ``contracts`` (:class:`ContractData`)

    Legacy flat attributes are preserved as property shims for backward compatibility.
    """

    def __init__(
        self,
        input_folder: str,
        model_name: str,
        year: int,
        sim_horizon: int,
        num_sim_days: int = 365,
        hours_per_step: int = 24,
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
        self.config: SimulationConfig = SimulationConfig(
            input_folder=input_folder,
            model_name=model_name,
            year=year,
            sim_horizon=sim_horizon,
            num_sim_days=num_sim_days,
            hours_per_step=hours_per_step,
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

        # Unique run identifier
        self.timestamp: str = datetime.now().strftime("%Y%m%d_%H%M")
        self.model_id: str = f"{self.timestamp}_{self.model_name}_{self.sim_horizon}"

        # Composed domain data models (populated by CsvInputLoader)
        self.thermal: ThermalData = ThermalData()
        self.storage: StorageData = StorageData()
        self.demand_data: DemandData = DemandData()
        self.nondispatch: dict[str, NondispatchGroup] = {
            spec.unit_type: NondispatchGroup() for spec in NONDISPATCH_SPECS
        }
        self.network: NetworkData = NetworkData()
        self.contracts: ContractData = ContractData()

        self.all_generators: set[str] = set()

    @classmethod
    def from_config(cls, config: SimulationConfig) -> "SystemInput":
        """Construct a SystemInput directly from a SimulationConfig instance."""
        return cls(
            input_folder=config.input_folder,
            model_name=config.model_name,
            year=config.year,
            sim_horizon=config.sim_horizon,
            num_sim_days=config.num_sim_days,
            hours_per_step=config.hours_per_step,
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

    # --- Backward-compatible config shims ---
    model_name = _proxy("config", "model_name")
    model_dir = _proxy("config", "model_dir", readonly=True)
    year = _proxy("config", "year")
    sim_horizon = _proxy("config", "sim_horizon")
    num_sim_days = _proxy("config", "num_sim_days")
    hours_per_step = _proxy("config", "hours_per_step")
    num_sim_hours = _proxy("config", "num_sim_hours", readonly=True)
    use_spin_var = _proxy("config", "use_spin_var")
    use_nondispatch_status_var = _proxy("config", "use_nondispatch_status_var")
    dc_opf = _proxy("config", "dc_opf")
    spin_reserve_factor = _proxy("config", "spin_reserve_factor")
    spin_reserve_mw = _proxy("config", "spin_reserve_mw")
    gen_loss_factor = _proxy("config", "gen_loss_factor")
    line_loss_factor = _proxy("config", "line_loss_factor")
    line_capacity_factor = _proxy("config", "line_capacity_factor")
    load_shortfall_penalty_factor = _proxy("config", "load_shortfall_penalty_factor")
    load_curtail_penalty_factor = _proxy("config", "load_curtail_penalty_factor")
    spin_shortfall_penalty_factor = _proxy("config", "spin_shortfall_penalty_factor")
    ess_discharge_shortfall_penalty_factor = _proxy(
        "config", "ess_discharge_shortfall_penalty_factor"
    )

    # --- Backward-compatible thermal shims ---
    thermal_unit_node = _proxy("thermal", "unit_node")
    thermal_fixed_cost = _proxy("thermal", "fixed_cost")
    thermal_opex = _proxy("thermal", "opex")
    thermal_startup_cost = _proxy("thermal", "startup_cost")
    thermal_heat_rate = _proxy("thermal", "heat_rate")
    thermal_rated_capacity = _proxy("thermal", "rated_capacity")
    thermal_derated_capacity = _proxy("thermal", "derated_capacity")
    thermal_min_capacity = _proxy("thermal", "min_capacity")
    TD = _proxy("thermal", "TD")
    TU = _proxy("thermal", "TU")
    SD = _proxy("thermal", "SD")
    SU = _proxy("thermal", "SU")
    RD = _proxy("thermal", "RD")
    RU = _proxy("thermal", "RU")
    thermal_units = _proxy("thermal", "units")
    thermal_must_take_units = _proxy("thermal", "must_take_units")

    # --- Backward-compatible energy storage shims ---
    ess_unit_attach = _proxy("storage", "unit_attach")
    ess_attach_unit = _proxy("storage", "attach_unit")
    ess_hydro_units = _proxy("storage", "hydro_units")
    ess_daily_hydro_units = _proxy("storage", "daily_hydro_units")
    ess_weekly_hydro_units = _proxy("storage", "weekly_hydro_units")
    ess_solar_units = _proxy("storage", "solar_units")
    ess_wind_units = _proxy("storage", "wind_units")
    ess_thermal_units = _proxy("storage", "thermal_units")
    ess_substation_units = _proxy("storage", "substation_units")
    ess_max_charge = _proxy("storage", "max_charge")
    ess_max_discharge = _proxy("storage", "max_discharge")
    ess_max_capacity = _proxy("storage", "max_capacity")
    ess_min_capacity = _proxy("storage", "min_capacity")
    ess_charge_efficiency = _proxy("storage", "charge_efficiency")
    ess_discharge_efficiency = _proxy("storage", "discharge_efficiency")
    ess_self_discharge_rate = _proxy("storage", "self_discharge_rate")
    ess_derated_capacity = _proxy("storage", "derated_capacity")
    storage_units = _proxy("storage", "units")

    # --- Backward-compatible demand shims ---
    demand = _proxy("demand_data", "demand")
    total_demand = _proxy("demand_data", "total_demand")
    demand_nodes = _proxy("demand_data", "demand_nodes")
    max_demand_node = _proxy("demand_data", "max_demand_node")
    spin_requirement = _proxy("demand_data", "spin_requirement")

    # --- Backward-compatible non-dispatchable shims ---
    hydro_contracted_capacity = _nd_proxy("hydro", "contracted_capacity")
    hydro_capacity = _nd_proxy("hydro", "capacity")
    hydro_min_capacity = _nd_proxy("hydro", "min_capacity")
    hydro_max_capacity = _nd_proxy("hydro", "max_capacity")
    hydro_unit_node = _nd_proxy("hydro", "unit_node")
    hydro_units = _nd_proxy("hydro", "units")
    hydro_must_take_units = _nd_proxy("hydro", "must_take_units")

    daily_hydro_capacity = _nd_proxy("daily_hydro", "capacity")
    daily_hydro_unit_node = _nd_proxy("daily_hydro", "unit_node")
    daily_hydro_must_take_units = _nd_proxy("daily_hydro", "must_take_units")

    weekly_hydro_capacity = _nd_proxy("weekly_hydro", "capacity")
    weekly_hydro_unit_node = _nd_proxy("weekly_hydro", "unit_node")
    weekly_hydro_must_take_units = _nd_proxy("weekly_hydro", "must_take_units")

    solar_contracted_capacity = _nd_proxy("solar", "contracted_capacity")
    solar_capacity = _nd_proxy("solar", "capacity")
    solar_max_capacity = _nd_proxy("solar", "max_capacity")
    solar_unit_node = _nd_proxy("solar", "unit_node")
    solar_units = _nd_proxy("solar", "units")
    solar_must_take_units = _nd_proxy("solar", "must_take_units")

    wind_contracted_capacity = _nd_proxy("wind", "contracted_capacity")
    wind_capacity = _nd_proxy("wind", "capacity")
    wind_max_capacity = _nd_proxy("wind", "max_capacity")
    wind_unit_node = _nd_proxy("wind", "unit_node")
    wind_units = _nd_proxy("wind", "units")
    wind_must_take_units = _nd_proxy("wind", "must_take_units")

    import_contracted_capacity = _nd_proxy("import", "contracted_capacity")
    import_capacity = _nd_proxy("import", "capacity")
    import_max_capacity = _nd_proxy("import", "max_capacity")
    import_unit_node = _nd_proxy("import", "unit_node")
    import_units = _nd_proxy("import", "units")
    import_must_take_units = _nd_proxy("import", "must_take_units")

    # --- Backward-compatible network shims ---
    nodes = _proxy("network", "nodes")
    edges = _proxy("network", "edges")
    line_capacity = _proxy("network", "line_capacity")
    rated_line_capacities = _proxy("network", "rated_line_capacities")
    line_locations = _proxy("network", "line_locations")
    susceptance = _proxy("network", "susceptance")
    cycle_map = _proxy("network", "cycle_map")
    max_line_capacity = _proxy("network", "max_line_capacity")
    node_generator = _proxy("network", "node_generator")
    node_edge = _proxy("network", "node_edge")

    # --- Backward-compatible contract shims ---
    fuelmap = _proxy("contracts", "fuelmap")
    fuel_contracts = _proxy("contracts", "fuel_contracts")
    nondispatch_contracts = _proxy("contracts", "nondispatch_contracts")
    ess_contracts = _proxy("contracts", "ess_contracts")
    contract_costs = _proxy("contracts", "contract_costs")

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
        """Perform checks on the input data to ensure consistency and correctness."""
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
        """Update a capacity timeseries of a given unit type."""
        if unit_type not in self.nondispatch:
            raise ValueError(f"Given unit type: {unit_type} not supported.")

        group = self.nondispatch[unit_type]
        current_capacity = group.capacity

        if len(capacity_df) != len(current_capacity):
            raise ValueError(
                f"PowNet: The length of the {unit_type} timeseries must remain the same."
            )

        if not capacity_df.index.equals(current_capacity.index):
            raise ValueError(
                f"PowNet: The index of the {unit_type} timeseries must remain the same."
            )

        if set(capacity_df.columns) != set(current_capacity.columns):
            raise ValueError(
                "PowNet: Unit names in the capacity timeseries must remain the same."
            )

        group.capacity = capacity_df.copy()

    def get_unit_contracts(self) -> dict[str, str]:
        return self.contracts.all_unit_contracts()
