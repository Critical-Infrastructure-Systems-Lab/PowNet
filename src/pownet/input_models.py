"""input_models.py: Typed configuration and domain data models for SystemInput."""

from dataclasses import dataclass
import os


VALID_DC_OPF_MODES = ("kirchhoff", "voltage_angle")


@dataclass
class SimulationConfig:
    """Scalar configuration and modeling parameters for a PowNet simulation."""

    input_folder: str
    model_name: str
    year: int
    sim_horizon: int
    num_sim_days: int = 365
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

        if self.sim_horizon < 24 or self.sim_horizon % 24 != 0:
            raise ValueError(
                "PowNet: Simulation horizon must be a multiple of 24 and greater than 24."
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
