"""system.py: Power system builder."""

import math

import gurobipy as gp

from .basebuilder import ComponentBuilder
from .registry import VariableRegistry
from ..input import SystemInput
from ..optim_model import (
    get_thermal_opex_coeff,
    update_flow_vars,
    add_var_with_variable_ub,
    update_var_with_variable_ub,
    get_marginal_cost_coeff,
    set_var_obj_coeffs,
    set_uniform_obj_coeff,
)
from ..optim_model.constraints import (
    system_constr,
)


class SystemBuilder(ComponentBuilder):
    """Builder class for the power system, dealing with system-wide variables and constraints.

    Variables
    ===========================

    Node-specific variables:
    ---------------------------
    - `pos_pmismatch`: Positive power mismatch at a node. Unit: MW.
    - `neg_pmismatch`: Negative power mismatch at a node. Unit: MW.
    - `theta`: Voltage angle at a node. Unit: Radians.

    Flow variables:
    ---------------------------
    - `flow`: Power flow on transmission lines. Unit: MW/hr.

    System variables:
    ---------------------------
    - `spin_shortfall`: Spinning reserve shortfall (system-wide). Unit: MW.

    Fixed objective terms
    ===========================
    - load shortfall penalty
    - load curtailment penalty
    - spinning shortfall reserve penalty

    Variable objective terms
    ===========================
    - Must-take curtailment penalty

    Constraints
    ===========================
    - Spinning reserve constraints
    - Power flow balance constraints
    - DC-OPF constraints
    - Definition of curtailment variables

    """

    def __init__(
        self,
        model: gp.Model,
        inputs: SystemInput,
        registry: VariableRegistry | None = None,
    ):
        super().__init__(model, inputs, registry)

        # --- Variables ---
        self.pos_pmismatch = gp.tupledict()
        self.neg_pmismatch = gp.tupledict()

        self.spin_shortfall = gp.tupledict()

        self.flow_fwd = gp.tupledict()
        self.flow_bwd = gp.tupledict()
        self.theta = gp.tupledict()

        # Curtailment variables
        self.pthermal_curtail = gp.tupledict()
        self.phydro_curtail = gp.tupledict()
        self.psolar_curtail = gp.tupledict()
        self.pwind_curtail = gp.tupledict()
        self.pimp_curtail = gp.tupledict()

        # --- Constraints ---
        # Spinning reserve constraints
        self.c_link_spin = gp.tupledict()
        self.c_link_ppbar = gp.tupledict()
        self.c_reserve_req = gp.tupledict()

        # Power flow constraints
        self.c_flow_balance = gp.tupledict()

        # DC-OPF constraints
        self.c_ref_node = gp.tupledict()
        self.c_angle_diff = gp.tupledict()
        self.c_kirchhoff = gp.tupledict()

        # Curtailment constraints
        self.c_thermal_curtail = gp.tupledict()
        self.c_hydro_curtail_ess = gp.tupledict()
        self.c_solar_curtail_ess = gp.tupledict()
        self.c_wind_curtail_ess = gp.tupledict()
        self.c_import_curtail_ess = gp.tupledict()

        self.c_daily_hydro_curtail_ess = gp.tupledict()
        self.c_weekly_hydro_curtail_ess = gp.tupledict()

    def add_variables(self, step_k: int) -> None:

        ##############################################
        # Variables with fixed upper bounds
        ##############################################

        # --- Power Mismatch (pmismatch) ---
        self.pos_pmismatch = self.model.addVars(
            self.inputs.nodes,
            self.timesteps,
            lb=0,
            vtype=gp.GRB.CONTINUOUS,
            name="pos_pmismatch",
        )

        self.neg_pmismatch = self.model.addVars(
            self.inputs.nodes,
            self.timesteps,
            lb=0,
            vtype=gp.GRB.CONTINUOUS,
            name="neg_pmismatch",
        )

        # --- System-wide spinning reserve shortfall
        self.spin_shortfall = self.model.addVars(
            self.timesteps,
            name="spin_shortfall",
        )

        # --- Curtailment variables of non-dispatchables ---

        var_with_fixed_ub_tuples = [
            (
                "phydro_curtail",
                self.inputs.hydro_units,
                self.inputs.hydro_max_capacity,
            ),
            (
                "psolar_curtail",
                self.inputs.solar_units,
                self.inputs.solar_max_capacity,
            ),
            (
                "pwind_curtail",
                self.inputs.wind_units,
                self.inputs.wind_max_capacity,
            ),
            (
                "pimp_curtail",
                self.inputs.import_units,
                self.inputs.import_max_capacity,
            ),
        ]
        for varname, unit_type, ub in var_with_fixed_ub_tuples:
            setattr(
                self,
                varname,
                self.model.addVars(
                    unit_type,
                    self.timesteps,
                    lb=0,
                    ub=ub,
                    vtype=gp.GRB.CONTINUOUS,
                    name=varname,
                ),
            )

        # --- Voltage Angle (theta) ---
        # Represents the voltage angle at each bus (node) for each time period.
        # Unit: Radians.
        # The voltage angle difference between two buses drives power flow in DC-OPF.
        # One bus is typically chosen as the reference bus with its angle fixed (e.g., to 0),
        # and other angles are relative to this reference.

        # NOTE on Bounds:
        # Theoretical bounds are [-pi, pi]. In DC-OPF, angle differences are assumed to be small.
        # Some studies use tighter bounds like [-pi/2, pi/2] or even stricter ones to
        # reflect this assumption or to aid solver performance. The [-pi, pi] range is a
        # valid, albeit potentially loose, starting point if not otherwise constrained.

        # Implement only when the voltage angle formulation is chosen.
        if self.inputs.dc_opf == "voltage_angle":
            self.theta = self.model.addVars(
                self.inputs.nodes,
                self.timesteps,
                lb=-math.pi,
                ub=math.pi,
                vtype=gp.GRB.CONTINUOUS,
                name="theta",
            )

        #############################################
        # Variables with time-dependent upper bounds
        #############################################
        # --- Power Flow (flow) ---
        # Represents the active power flow on each transmission line (edge) for each time period.
        # Unit: MW (Megawatts).
        # The bounds are determined by the line's thermal capacity, potentially adjusted by a capacity factor.

        hours_per_step = self.hours_per_step
        self.flow_fwd = self.model.addVars(
            self.inputs.edges,
            self.timesteps,
            lb=0,
            ub={
                (source, sink, t): self.inputs.line_capacity_factor
                * self.inputs.line_capacity.loc[
                    t + (step_k - 1) * hours_per_step, (source, sink)
                ]
                for t in self.timesteps
                for source, sink in self.inputs.edges
            },
            vtype=gp.GRB.CONTINUOUS,
            name="flow_fwd",
        )

        # The backward flow shares the same indexing, so
        # be careful when formulating the power flow balance constraints.
        self.flow_bwd = self.model.addVars(
            self.inputs.edges,
            self.timesteps,
            lb=0,
            ub={
                (source, sink, t): self.inputs.line_capacity_factor
                * self.inputs.line_capacity.loc[
                    t + (step_k - 1) * hours_per_step, (source, sink)
                ]
                for t in self.timesteps
                for source, sink in self.inputs.edges
            },
            vtype=gp.GRB.CONTINUOUS,
            name="flow_bwd",
        )

        # Curtailment variables
        var_with_variable_ub_tuples = [
            (
                "pthermal_curtail",
                self.inputs.thermal_must_take_units,
                self.inputs.thermal_derated_capacity,
            )
        ]
        for varname, unit_type, capacity_df in var_with_variable_ub_tuples:
            setattr(
                self,
                varname,
                add_var_with_variable_ub(
                    model=self.model,
                    varname=varname,
                    timesteps=self.timesteps,
                    step_k=step_k,
                    units=unit_type,
                    capacity_df=capacity_df,
                    hours_per_step=self.hours_per_step,
                ),
            )

    def set_fixed_objective_coeffs(self) -> None:
        """Set fixed penalty coefficients for load shortfall, load curtailment, and spinning shortfall."""
        set_uniform_obj_coeff(
            self.pos_pmismatch, self.inputs.load_shortfall_penalty_factor
        )
        set_uniform_obj_coeff(
            self.neg_pmismatch, self.inputs.load_curtail_penalty_factor
        )
        set_uniform_obj_coeff(
            self.spin_shortfall, self.inputs.spin_shortfall_penalty_factor
        )

    def update_variable_objective_coeffs(
        self, step_k: int, curtail_cost_factor: float = 1.0
    ) -> None:
        """Update time-dependent curtailment penalty coefficients for must-take units."""
        # Thermal unit curtailment penalty
        thermal_coeffs = get_thermal_opex_coeff(
            step_k=step_k,
            timesteps=self.timesteps,
            thermal_units=self.inputs.thermal_must_take_units,
            thermal_opex=self.inputs.thermal_opex,
            fuel_contracts=self.inputs.fuel_contracts,
            contract_costs=self.inputs.contract_costs,
            thermal_heat_rate=self.inputs.thermal_heat_rate,
            hours_per_step=self.hours_per_step,
        )
        set_var_obj_coeffs(
            self.pthermal_curtail, thermal_coeffs, scale=curtail_cost_factor
        )

        # Hourly, daily, and weekly hydro curtailment penalties all live on self.phydro_curtail
        hydro_must_take_groups = (
            self.inputs.hydro_must_take_units,
            self.inputs.daily_hydro_must_take_units,
            self.inputs.weekly_hydro_must_take_units,
        )
        for units in hydro_must_take_groups:
            hydro_coeffs = get_marginal_cost_coeff(
                step_k=step_k,
                timesteps=self.timesteps,
                units=units,
                nondispatch_contracts=self.inputs.nondispatch_contracts,
                contract_costs=self.inputs.contract_costs,
                hours_per_step=self.hours_per_step,
            )
            set_var_obj_coeffs(
                self.phydro_curtail, hydro_coeffs, scale=curtail_cost_factor
            )

        # Solar, wind, and import curtailment penalties
        nondispatch_tuples = [
            (
                self.psolar_curtail,
                self.inputs.solar_must_take_units,
                self.inputs.nondispatch_contracts,
            ),
            (
                self.pwind_curtail,
                self.inputs.wind_must_take_units,
                self.inputs.nondispatch_contracts,
            ),
            (
                self.pimp_curtail,
                self.inputs.import_must_take_units,
                self.inputs.nondispatch_contracts,
            ),
        ]
        for var_dict, units, contracts in nondispatch_tuples:
            nondispatch_penalty_cost_coeffs = get_marginal_cost_coeff(
                step_k=step_k,
                timesteps=self.timesteps,
                units=units,
                nondispatch_contracts=contracts,
                contract_costs=self.inputs.contract_costs,
                hours_per_step=self.hours_per_step,
            )
            set_var_obj_coeffs(
                var_dict, nondispatch_penalty_cost_coeffs, scale=curtail_cost_factor
            )

    def _add_nondispatchable_unit_curtailment(
        self,
        phydro: gp.tupledict,
        psolar: gp.tupledict,
        pwind: gp.tupledict,
        pimp: gp.tupledict,
        pcharge: gp.tupledict,
        step_k: int,
    ) -> None:
        """Set curtailment constraints for non-dispatchable units (solar, wind, import) with ESS.

        Args:
            phydro (gp.tupledict): Hydro power dispatch variable.
            psolar (gp.tupledict): Solar power dispatch variable.
            pwind (gp.tupledict): Wind power dispatch variable.
            pimp (gp.tupledict): Import power dispatch variable.
            pcharge (gp.tupledict): Power charge variable.
            step_k (int): Current simulation step.

        Returns:
            None
        """
        unit_types_with_ess = {
            "hydro": {
                "pdispatch": phydro,
                "pcurtail": self.phydro_curtail,
                "pcharge": pcharge,
                "units": self.inputs.hydro_must_take_units,
                "capacity_df": self.inputs.hydro_capacity,
                "ess_attached": self.inputs.ess_hydro_units,
            },
            "solar": {
                "pdispatch": psolar,
                "pcurtail": self.psolar_curtail,
                "pcharge": pcharge,
                "units": self.inputs.solar_must_take_units,
                "capacity_df": self.inputs.solar_capacity,
                "ess_attached": self.inputs.ess_solar_units,
            },
            "wind": {
                "pdispatch": pwind,
                "pcurtail": self.pwind_curtail,
                "pcharge": pcharge,
                "units": self.inputs.wind_must_take_units,
                "capacity_df": self.inputs.wind_capacity,
                "ess_attached": self.inputs.ess_wind_units,
            },
            "import": {
                "pdispatch": pimp,
                "pcurtail": self.pimp_curtail,
                "pcharge": pcharge,
                "units": self.inputs.import_must_take_units,
                "capacity_df": self.inputs.import_capacity,
                "ess_attached": {},  # No ESS attached to import sources
            },
        }

        for unit_type, params in unit_types_with_ess.items():
            setattr(
                self,
                f"c_{unit_type}_curtail_ess",
                system_constr.add_c_unit_curtail_ess(
                    model=self.model,
                    pdispatch=params["pdispatch"],
                    pcurtail=params["pcurtail"],
                    pcharge=params["pcharge"],
                    unit_type=unit_type,
                    timesteps=self.timesteps,
                    step_k=step_k,
                    units=params["units"],
                    capacity_df=params["capacity_df"],
                    ess_attached=params["ess_attached"],
                    hours_per_step=self.hours_per_step,
                ),
            )

    def add_constraints(self, step_k: int, init_conds: dict) -> None:
        spin_vars = self.registry.spin
        vpowerbar_vars = self.registry.vpowerbar
        thermal_status_vars = self.registry.status

        pthermal = self.registry.pthermal
        phydro = self.registry.phydro
        psolar = self.registry.psolar
        pwind = self.registry.pwind
        pimp = self.registry.pimp

        pcharge = self.registry.pcharge
        pdischarge = self.registry.pdischarge
        charge_state = self.registry.charge_state

        # --- Spinning reserve constraints ---
        if self.inputs.use_spin_var:
            self.c_reserve_req = system_constr.add_c_reserve_req_1(
                model=self.model,
                spin=spin_vars,
                charge_state=charge_state,
                spin_shortfall=self.spin_shortfall,
                timesteps=self.timesteps,
                step_k=step_k,
                thermal_units=self.inputs.thermal_units,
                storage_units=self.inputs.storage_units,
                spin_requirement=self.inputs.spin_requirement,
                hours_per_step=self.hours_per_step,
            )
        else:
            self.c_reserve_req = system_constr.add_c_reserve_req_2(
                model=self.model,
                pbar=vpowerbar_vars,
                u=thermal_status_vars,
                charge_state=charge_state,
                spin_shortfall=self.spin_shortfall,
                timesteps=self.timesteps,
                step_k=step_k,
                thermal_units=self.inputs.thermal_units,
                thermal_min_capacity=self.inputs.thermal_min_capacity,
                storage_units=self.inputs.storage_units,
                total_demand=self.inputs.total_demand,
                spin_requirement=self.inputs.spin_requirement,
                hours_per_step=self.hours_per_step,
            )

        # --- Power flow balance constraints ---
        self.c_flow_balance = system_constr.add_c_flow_balance(
            model=self.model,
            pthermal=pthermal,
            phydro=phydro,
            psolar=psolar,
            pwind=pwind,
            pimp=pimp,
            pcharge=pcharge,
            pdis=pdischarge,
            pos_pmismatch=self.pos_pmismatch,
            neg_pmismatch=self.neg_pmismatch,
            flow_fwd=self.flow_fwd,
            flow_bwd=self.flow_bwd,
            timesteps=self.timesteps,
            step_k=step_k,
            thermal_units=self.inputs.thermal_units,
            hydro_units=self.inputs.hydro_units,
            solar_units=self.inputs.solar_units,
            wind_units=self.inputs.wind_units,
            import_units=self.inputs.import_units,
            nodes=self.inputs.nodes,
            node_edge=self.inputs.node_edge,
            node_generator=self.inputs.node_generator,
            ess_charge_units=self.inputs.ess_substation_units,
            ess_discharge_units=self.inputs.ess_attach_unit,
            demand=self.inputs.demand,
            demand_nodes=self.inputs.demand_nodes,
            gen_loss_factor=self.inputs.gen_loss_factor,
            line_loss_factor=self.inputs.line_loss_factor,
            hours_per_step=self.hours_per_step,
        )
        self.registry.c_flow_balance = self.c_flow_balance

        # --- DC-OPF constraints ---
        if self.inputs.dc_opf == "voltage_angle":
            self.c_ref_node = system_constr.add_c_ref_node(
                model=self.model,
                theta=self.theta,
                timesteps=self.timesteps,
                max_demand_node=self.inputs.max_demand_node,
            )
            self.c_angle_diff = system_constr.add_c_angle_diff(
                model=self.model,
                flow_fwd=self.flow_fwd,
                flow_bwd=self.flow_bwd,
                theta=self.theta,
                timesteps=self.timesteps,
                step_k=step_k,
                edges=self.inputs.edges,
                susceptance=self.inputs.susceptance,
                hours_per_step=self.hours_per_step,
            )

        elif self.inputs.dc_opf == "kirchhoff":
            self.c_kirchhoff = system_constr.add_c_kirchhoff(
                model=self.model,
                flow_fwd=self.flow_fwd,
                flow_bwd=self.flow_bwd,
                timesteps=self.timesteps,
                step_k=step_k,
                edges=self.inputs.edges,
                cycle_map=self.inputs.cycle_map,
                susceptance=self.inputs.susceptance,
                hours_per_step=self.hours_per_step,
            )
        else:
            raise ValueError(f"Invalid DC-OPF parameter: {self.inputs.dc_opf}.")

        # --- Curtailment constraints ---
        self.c_thermal_curtail = system_constr.add_c_thermal_curtail_ess(
            model=self.model,
            pthermal=pthermal,
            pthermal_curtail=self.pthermal_curtail,
            pcharge=pcharge,
            timesteps=self.timesteps,
            step_k=step_k,
            thermal_derated_capacity=self.inputs.thermal_derated_capacity,
            thermal_must_take_units=self.inputs.thermal_must_take_units,
            ess_attached=self.inputs.ess_thermal_units,
            hours_per_step=self.hours_per_step,
        )

        # Non-dispatchable units (hydro, solar, wind, import)
        self._add_nondispatchable_unit_curtailment(
            phydro=phydro,
            psolar=psolar,
            pwind=pwind,
            pimp=pimp,
            pcharge=pcharge,
            step_k=step_k,
        )

        # Daily hydropower. Hourly is added later
        self.c_daily_hydro_curtail_ess = system_constr.add_c_unit_curtail_ess_daily(
            model=self.model,
            pdispatch=phydro,
            pcurtail=self.phydro_curtail,
            pcharge=pcharge,
            unit_type="hydro",
            sim_horizon=self.inputs.sim_horizon,
            step_k=step_k,
            units=self.inputs.daily_hydro_must_take_units,
            capacity_df=self.inputs.daily_hydro_capacity,
            ess_attached=self.inputs.ess_daily_hydro_units,
            hours_per_step=self.hours_per_step,
        )

    def update_variables(self, step_k: int) -> None:
        """Update the time-dependent upper bounds of the flow variables.

        Args:
            step_k (int): The current simulation step.

        Returns:
            None
        """
        update_flow_vars(
            flow_variables=self.flow_fwd,
            step_k=step_k,
            capacity_df=self.inputs.line_capacity,
            line_capacity_factor=self.inputs.line_capacity_factor,
            hours_per_step=self.hours_per_step,
        )
        update_flow_vars(
            flow_variables=self.flow_bwd,
            step_k=step_k,
            capacity_df=self.inputs.line_capacity,
            line_capacity_factor=self.inputs.line_capacity_factor,
            hours_per_step=self.hours_per_step,
        )

        thermal_unit_vars = [
            self.pthermal_curtail,
        ]
        for var_dict in thermal_unit_vars:
            update_var_with_variable_ub(
                var_dict,
                step_k,
                self.inputs.thermal_derated_capacity,
                hours_per_step=self.hours_per_step,
            )

    def update_constraints(self, step_k: int, init_conds: dict) -> None:
        spin_vars = self.registry.spin
        vpowerbar_vars = self.registry.vpowerbar
        thermal_status_vars = self.registry.status

        pthermal = self.registry.pthermal
        phydro = self.registry.phydro
        psolar = self.registry.psolar
        pwind = self.registry.pwind
        pimp = self.registry.pimp

        pcharge = self.registry.pcharge
        pdischarge = self.registry.pdischarge
        charge_state = self.registry.charge_state

        # --- Spinning reserve constraints ---
        self.model.remove(self.c_reserve_req)
        if self.inputs.use_spin_var:
            self.c_reserve_req = system_constr.add_c_reserve_req_1(
                model=self.model,
                spin=spin_vars,
                charge_state=charge_state,
                spin_shortfall=self.spin_shortfall,
                timesteps=self.timesteps,
                step_k=step_k,
                thermal_units=self.inputs.thermal_units,
                storage_units=self.inputs.storage_units,
                spin_requirement=self.inputs.spin_requirement,
                hours_per_step=self.hours_per_step,
            )
        else:
            self.c_reserve_req = system_constr.add_c_reserve_req_2(
                model=self.model,
                pbar=vpowerbar_vars,
                u=thermal_status_vars,
                charge_state=charge_state,
                spin_shortfall=self.spin_shortfall,
                timesteps=self.timesteps,
                step_k=step_k,
                thermal_units=self.inputs.thermal_units,
                thermal_min_capacity=self.inputs.thermal_min_capacity,
                storage_units=self.inputs.storage_units,
                total_demand=self.inputs.total_demand,
                spin_requirement=self.inputs.spin_requirement,
                hours_per_step=self.hours_per_step,
            )

        # --- Power flow balance constraints ---
        self.model.remove(self.c_flow_balance)
        self.c_flow_balance = system_constr.add_c_flow_balance(
            model=self.model,
            pthermal=pthermal,
            phydro=phydro,
            psolar=psolar,
            pwind=pwind,
            pimp=pimp,
            pcharge=pcharge,
            pdis=pdischarge,
            pos_pmismatch=self.pos_pmismatch,
            neg_pmismatch=self.neg_pmismatch,
            flow_fwd=self.flow_fwd,
            flow_bwd=self.flow_bwd,
            timesteps=self.timesteps,
            step_k=step_k,
            thermal_units=self.inputs.thermal_units,
            hydro_units=self.inputs.hydro_units,
            solar_units=self.inputs.solar_units,
            wind_units=self.inputs.wind_units,
            import_units=self.inputs.import_units,
            nodes=self.inputs.nodes,
            node_edge=self.inputs.node_edge,
            node_generator=self.inputs.node_generator,
            ess_charge_units=self.inputs.ess_substation_units,
            ess_discharge_units=self.inputs.ess_attach_unit,
            demand=self.inputs.demand,
            demand_nodes=self.inputs.demand_nodes,
            gen_loss_factor=self.inputs.gen_loss_factor,
            line_loss_factor=self.inputs.line_loss_factor,
            hours_per_step=self.hours_per_step,
        )
        self.registry.c_flow_balance = self.c_flow_balance

        # --- DC-OPF constraints ---

        if self.inputs.dc_opf == "voltage_angle":
            self.model.remove(self.c_angle_diff)
            self.c_angle_diff = system_constr.add_c_angle_diff(
                model=self.model,
                flow_fwd=self.flow_fwd,
                flow_bwd=self.flow_bwd,
                theta=self.theta,
                timesteps=self.timesteps,
                step_k=step_k,
                edges=self.inputs.edges,
                susceptance=self.inputs.susceptance,
                hours_per_step=self.hours_per_step,
            )

        elif self.inputs.dc_opf == "kirchhoff":
            # A simple network might not have any cycles
            if self.c_kirchhoff:
                self.model.remove(self.c_kirchhoff)
                self.c_kirchhoff = system_constr.add_c_kirchhoff(
                    model=self.model,
                    flow_fwd=self.flow_fwd,
                    flow_bwd=self.flow_bwd,
                    timesteps=self.timesteps,
                    step_k=step_k,
                    edges=self.inputs.edges,
                    cycle_map=self.inputs.cycle_map,
                    susceptance=self.inputs.susceptance,
                    hours_per_step=self.hours_per_step,
                )

        # --- Curtailment constraints ---

        # Thermal units
        self.model.remove(self.c_thermal_curtail)
        self.c_thermal_curtail = system_constr.add_c_thermal_curtail_ess(
            model=self.model,
            pthermal=pthermal,
            pthermal_curtail=self.pthermal_curtail,
            pcharge=pcharge,
            timesteps=self.timesteps,
            step_k=step_k,
            thermal_derated_capacity=self.inputs.thermal_derated_capacity,
            thermal_must_take_units=self.inputs.thermal_must_take_units,
            ess_attached=self.inputs.ess_thermal_units,
            hours_per_step=self.hours_per_step,
        )

        # Non-dispatchable units
        self.model.remove(self.c_hydro_curtail_ess)
        self.model.remove(self.c_solar_curtail_ess)
        self.model.remove(self.c_wind_curtail_ess)
        self.model.remove(self.c_import_curtail_ess)
        self._add_nondispatchable_unit_curtailment(
            phydro=phydro,
            psolar=psolar,
            pwind=pwind,
            pimp=pimp,
            pcharge=pcharge,
            step_k=step_k,
        )

        # Daily hydropower units
        self.model.remove(self.c_daily_hydro_curtail_ess)
        self.c_daily_hydro_curtail_ess = system_constr.add_c_unit_curtail_ess_daily(
            model=self.model,
            pdispatch=phydro,
            pcurtail=self.phydro_curtail,
            pcharge=pcharge,
            unit_type="hydro",
            sim_horizon=self.inputs.sim_horizon,
            step_k=step_k,
            units=self.inputs.daily_hydro_must_take_units,
            capacity_df=self.inputs.daily_hydro_capacity,
            ess_attached=self.inputs.ess_daily_hydro_units,
            hours_per_step=self.hours_per_step,
        )

    def get_variables(self) -> dict[str, gp.tupledict]:
        """Get the variables of the system builder.

        Returns:
            dict[str, gp.tupledict]: A dictionary containing the variables of the system builder.
        """
        return {
            "pos_pmismatch": self.pos_pmismatch,
            "neg_pmismatch": self.neg_pmismatch,
            "spin_shortfall": self.spin_shortfall,
            "flow_fwd": self.flow_fwd,
            "flow_bwd": self.flow_bwd,
            "theta": self.theta,
        }
