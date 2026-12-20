"""input_models.py: Typed configuration and domain data models for SystemInput."""

from dataclasses import dataclass, field
import os

import gurobipy as gp
import pandas as pd


VALID_DC_OPF_MODES = ("kirchhoff", "voltage_angle")


@dataclass
class SimulationConfig:
    """Scalar configuration and modeling parameters for a PowNet simulation."""

    input_folder: str
    model_name: str
    year: int
    sim_horizon: int
    num_sim_days: int = 365
    hours_per_step: int = 24
    use_spin_var: bool = True
    dc_opf: str = "kirchhoff"
    use_nondispatch_status_var: bool = False
    spin_reserve_factor: float = 0.15
    spin_reserve_mw: float | None = None
    gen_loss_factor: float = 0.01
    line_loss_factor: float = 0.0001
    line_capacity_factor: float = 0.9
    load_shortfall_penalty_factor: float = 1000
    load_curtail_penalty_factor: float = 1000
    spin_shortfall_penalty_factor: float = 900
    ess_discharge_shortfall_penalty_factor: float = 900

    def __post_init__(self) -> None:
        self.validate()

    @property
    def model_dir(self) -> str:
        return os.path.join(self.input_folder, self.model_name)

    @property
    def num_sim_hours(self) -> int:
        return self.num_sim_days * 24

    def validate(self) -> None:
        """Validate scalar configuration parameters."""
        if self.dc_opf not in VALID_DC_OPF_MODES:
            raise ValueError(
                "PowNet: Line flow must be either 'kirchhoff' or 'voltage_angle'."
            )

        if self.hours_per_step < 24 or self.hours_per_step % 24 != 0:
            raise ValueError(
                "PowNet: hours_per_step must be a positive multiple of 24."
            )

        if self.sim_horizon < 24 or self.sim_horizon % 24 != 0:
            raise ValueError(
                "PowNet: Simulation horizon must be a multiple of 24 and greater than 24."
            )

        if self.hours_per_step > self.sim_horizon:
            raise ValueError(
                "PowNet: hours_per_step cannot exceed sim_horizon."
            )

        factor_checks = (
            ("Spin reserve factor", self.spin_reserve_factor),
            ("Generation loss factor", self.gen_loss_factor),
            ("Line loss factor", self.line_loss_factor),
            ("Line capacity factor", self.line_capacity_factor),
        )
        for label, value in factor_checks:
            if not 0 <= value <= 1:
                raise ValueError(f"PowNet: {label} must be between 0 and 1.")


@dataclass
class ThermalData:
    """Techno-economic parameters and capacities for thermal generators."""

    unit_node: dict[str, str] = field(default_factory=dict)
    fixed_cost: dict[str, float] = field(default_factory=dict)
    opex: dict[str, float] = field(default_factory=dict)
    startup_cost: dict[str, float] = field(default_factory=dict)
    heat_rate: dict[str, float] = field(default_factory=dict)

    rated_capacity: dict[str, float] = field(default_factory=dict)
    derated_capacity: pd.DataFrame = field(default_factory=pd.DataFrame)
    min_capacity: dict[str, float] = field(default_factory=dict)

    TD: dict[str, int] = field(default_factory=dict)
    TU: dict[str, int] = field(default_factory=dict)
    SD: dict[str, float] = field(default_factory=dict)
    SU: dict[str, float] = field(default_factory=dict)
    RD: dict[str, float] = field(default_factory=dict)
    RU: dict[str, float] = field(default_factory=dict)

    units: list[str] = field(default_factory=list)
    must_take_units: list[str] = field(default_factory=list)


@dataclass
class StorageData:
    """Parameters, capacities, and attachment mappings for energy storage systems."""

    unit_attach: dict[str, str] = field(default_factory=dict)
    attach_unit: dict[str, list[str]] = field(default_factory=dict)

    hydro_units: dict[str, list[str]] = field(default_factory=dict)
    daily_hydro_units: dict[str, list[str]] = field(default_factory=dict)
    weekly_hydro_units: dict[str, list[str]] = field(default_factory=dict)
    solar_units: dict[str, list[str]] = field(default_factory=dict)
    wind_units: dict[str, list[str]] = field(default_factory=dict)
    thermal_units: dict[str, list[str]] = field(default_factory=dict)
    substation_units: dict[str, list[str]] = field(default_factory=dict)

    max_charge: dict[str, float] = field(default_factory=dict)
    max_discharge: dict[str, float] = field(default_factory=dict)
    max_capacity: dict[str, float] = field(default_factory=dict)
    min_capacity: dict[str, float] = field(default_factory=dict)
    charge_efficiency: dict[str, float] = field(default_factory=dict)
    discharge_efficiency: dict[str, float] = field(default_factory=dict)
    self_discharge_rate: dict[str, float] = field(default_factory=dict)
    derated_capacity: pd.DataFrame = field(default_factory=pd.DataFrame)

    units: list[str] = field(default_factory=list)


@dataclass
class DemandData:
    """Demand timeseries and system-wide reserve requirements."""

    demand: pd.DataFrame = field(default_factory=pd.DataFrame)
    total_demand: pd.Series = field(default_factory=pd.Series)
    demand_nodes: list[str] = field(default_factory=list)
    max_demand_node: str = ""
    spin_requirement: pd.Series = field(default_factory=pd.Series)


@dataclass
class NondispatchGroup:
    """Capacity timeseries and metadata for one non-dispatchable generator type."""

    capacity: pd.DataFrame = field(default_factory=pd.DataFrame)
    min_capacity: pd.DataFrame = field(default_factory=pd.DataFrame)
    unit_node: dict[str, str] = field(default_factory=dict)
    max_capacity: dict[str, float] = field(default_factory=dict)
    contracted_capacity: dict[str, float] = field(default_factory=dict)
    must_take_units: list[str] = field(default_factory=list)
    units: list[str] = field(default_factory=list)


@dataclass
class NetworkData:
    """Transmission topology, line parameters, and node adjacency maps."""

    nodes: set[str] = field(default_factory=lambda: {"b1"})
    edges: gp.tuplelist = field(default_factory=gp.tuplelist)
    line_capacity: "EdgeTimeSeries | pd.DataFrame" = field(
        default_factory=lambda: EdgeTimeSeries()
    )
    rated_line_capacities: dict[tuple[str, str], float] = field(default_factory=dict)
    line_locations: pd.DataFrame = field(default_factory=pd.DataFrame)
    susceptance: "EdgeTimeSeries | pd.DataFrame" = field(
        default_factory=lambda: EdgeTimeSeries()
    )
    cycle_map: dict = field(default_factory=dict)
    max_line_capacity: float = 0
    node_generator: dict[str, list[str]] = field(default_factory=dict)
    node_edge: dict[str, list[tuple[str, str]]] = field(default_factory=dict)

    def get_line_capacity(self, edge: tuple[str, str], timestep: int) -> float:
        """Return line capacity for (edge, timestep) whether static or time-varying."""
        if isinstance(self.line_capacity, EdgeTimeSeries):
            return self.line_capacity.get(edge, timestep)
        return self.line_capacity.loc[timestep, edge]

    def get_susceptance(self, edge: tuple[str, str], timestep: int) -> float:
        """Return susceptance for (edge, timestep) whether static or time-varying."""
        if isinstance(self.susceptance, EdgeTimeSeries):
            return self.susceptance.get(edge, timestep)
        return self.susceptance.loc[timestep, edge]


class _EdgeTimeSeriesLoc:
    """DataFrame-compatible `.loc[timestep, edge]` indexer for EdgeTimeSeries."""

    def __init__(self, parent: "EdgeTimeSeries") -> None:
        self._parent = parent

    def __getitem__(self, key: tuple[int, tuple[str, str]]) -> float:
        timestep, edge = key
        return self._parent.get(edge, timestep)


class EdgeTimeSeries:
    """Memory-efficient container for static or time-varying edge parameters.

    For static edge parameters (e.g., from ``pownet_transmission.csv``), stores
    only O(|E|) values in a dictionary instead of duplicating them across all
    ``num_sim_hours`` rows, while preserving DataFrame-compatible ``.loc``,
    ``.columns``, ``.empty``, and ``len()`` access for existing consumers.
    """

    def __init__(
        self,
        static_values: dict[tuple[str, str], float] | None = None,
        num_hours: int = 0,
        dataframe: pd.DataFrame | None = None,
    ) -> None:
        self._static_values: dict[tuple[str, str], float] | None = (
            dict(static_values) if static_values is not None else None
        )
        self._num_hours: int = num_hours
        self._df: pd.DataFrame | None = dataframe
        self.loc = _EdgeTimeSeriesLoc(self)

    @classmethod
    def from_static(
        cls, values: dict[tuple[str, str], float], num_hours: int
    ) -> "EdgeTimeSeries":
        """Create a static O(|E|) edge series valid for timesteps 1..num_hours."""
        return cls(static_values=values, num_hours=num_hours)

    @classmethod
    def from_dataframe(cls, df: pd.DataFrame) -> "EdgeTimeSeries":
        """Wrap an existing time-varying edge DataFrame."""
        return cls(dataframe=df)

    @property
    def is_static(self) -> bool:
        return self._df is None

    @property
    def empty(self) -> bool:
        if self._df is not None:
            return self._df.empty
        return not self._static_values

    @property
    def columns(self):
        if self._df is not None:
            return self._df.columns
        if self._static_values is None:
            return pd.MultiIndex.from_tuples([], names=["source", "sink"])
        return self._static_values.keys()

    def __len__(self) -> int:
        if self._df is not None:
            return len(self._df)
        return self._num_hours if self._static_values else 0

    def get(self, edge: tuple[str, str], timestep: int) -> float:
        """O(1) lookup for static data; `.loc` lookup for time-varying data."""
        if self._df is not None:
            return self._df.loc[timestep, edge]
        if self._static_values is None or edge not in self._static_values:
            raise KeyError(edge)
        if not 1 <= timestep <= self._num_hours:
            raise KeyError(timestep)
        return self._static_values[edge]

    def has_negative(self) -> bool:
        """Check whether any stored value is strictly negative in O(|E|) for static data."""
        if self._df is not None:
            return bool((not self._df.empty) and (self._df < 0).any().any())
        if not self._static_values:
            return False
        return any(v < 0 for v in self._static_values.values())

    def to_dataframe(self) -> pd.DataFrame:
        """Materialize a full hourly MultiIndex DataFrame if explicitly requested."""
        if self._df is not None:
            return self._df.copy()
        if not self._static_values or self._num_hours <= 0:
            return pd.DataFrame()
        edges = list(self._static_values.keys())
        values = [list(self._static_values.values())]
        df = pd.DataFrame(
            values,
            columns=pd.MultiIndex.from_tuples(edges, names=["source", "sink"]),
        )
        df = df.loc[df.index.repeat(self._num_hours)].reset_index(drop=True)
        df.index += 1
        return df


@dataclass
class ContractData:
    """Fuel-type mapping, unit contracts, and hourly contract prices."""

    fuelmap: dict[str, str] = field(default_factory=dict)
    fuel_contracts: dict[str, str] = field(default_factory=dict)
    nondispatch_contracts: dict[str, str] = field(default_factory=dict)
    ess_contracts: dict[str, str] = field(default_factory=dict)
    contract_costs: dict[tuple[str, int], float] = field(default_factory=dict)

    def all_unit_contracts(self) -> dict[str, str]:
        """Return a combined mapping of every unit to its contract name."""
        all_contracts = self.fuel_contracts.copy()
        all_contracts.update(self.nondispatch_contracts)
        all_contracts.update(self.ess_contracts)
        return all_contracts
