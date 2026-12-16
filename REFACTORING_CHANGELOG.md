# SystemInput Refactoring Change Log

This document records the major design choices made while refactoring `SystemInput` (`src/pownet/input.py`) to improve efficiency (CSV I/O, memory, CPU) and maintainability.

---

## Phase 1: Bug Fixes & Loading Efficiency (Zero Public API Changes)

### 1.1 Fix Latent Bugs and Edge Cases in `SystemInput`
- **`max_demand_node` calculation**: Changed `self.demand.idxmax().idxmax()` (which selected the node whose peak occurred latest in the year) to `self.demand.max().idxmax()` (which selects the node with the highest peak demand).
- **Multiple ESS units per attachment target**: Fixed `check_data()` to count total assigned ESS units (`sum(len(units) ...)`) rather than unique attachment targets (`.keys()`), allowing multiple ESS units to attach to the same generator or substation without false validation errors.
- **Contract dict preservation on missing CSVs**: Prevented `_load_contract_costs()` from overwriting `fuel_contracts`, `nondispatch_contracts`, and `ess_contracts` with empty `pd.DataFrame` instances when optional CSV files are absent, keeping `get_unit_contracts()` safe.
- **Consistent 1-based timeseries indexing for `hydro_min_capacity.csv`**: Switched from raw `pd.read_csv()` to `_load_timeseries_from_csv(..., header_levels=0)` so indexing matches 1-based `week` lookups in `add_c_hydro_limit_weekly`.
- **Weekly hydropower parity**: Included `weekly_hydro_capacity.max()` in `hydro_max_capacity` and added `"weekly_hydro"` to `update_capacity()`'s allowed unit types (with dynamic `{unit_type}` error messages).
- **Validation & cleanliness**: Added `thermal_unit_node` to the node-connectivity check in `check_data()`; compared `thermal_derated_capacity` against an explicit `pd.Series(self.thermal_min_capacity)` only when non-empty; removed unused `ess_unit_node`; fixed `all_generators` default (`set()`) and `_get_column_pairs_as_dict` return annotation; changed `print_summary()` logging level from `WARNING` to `INFO`.
- **Test coverage**: Added unit tests in `src/test_pownet/test_input.py` to lock down `SystemInput` behavior before structural refactoring.

### 1.2 Optimize CSV I/O and Data Processing Loops
- **Single-read CSV caching**: Added a short-lived `_csv_cache` scoped to `load_data()` (cleared in a `finally` block) so `thermal_unit.csv`, `nondispatch_unit.csv`, and `energy_storage.csv` are each read from disk once instead of 2–3 times.
- **Skip unused date columns upfront**: Filtered `DATE_COLS` via `usecols` in `pd.read_csv()` for single-header timeseries CSVs rather than parsing and dropping them afterward.
- **Vectorized `contract_costs` construction**: Replaced nested Python dict comprehension over `contract_costs_df` with `contract_costs_df.unstack().to_dict()`.
- **Linear-time topology indexing**: Rewrote `_store_generators_by_node()` and `_store_edges_by_node()` from $O(|V|\cdot|G|)$ / $O(|V|\cdot|E|)$ nested loops to single-pass $O(|V|+|G|)$ / $O(|V|+|E|)$ dictionary population.
- **Reuse precomputed aggregates**: Reused `self.total_demand` in `spin_requirement`, `check_data()`, and `print_summary()` instead of recomputing `self.demand.sum(axis=1)`, and computed `max_line_capacity` directly from `transmission["line_capacity"].max()`.

---

## Phase 2: Separate Concerns — Config, Validator, and Loader

### 2.1 Extract `SimulationConfig` Dataclass
- **New module `src/pownet/input_models.py`**: Introduced `SimulationConfig` dataclass encapsulating all 17 scalar modeling parameters (`input_folder`, `model_name`, `year`, `sim_horizon`, `num_sim_days`, `dc_opf`, reserve/loss/capacity factors, and penalty factors) plus computed properties (`model_dir`, `num_sim_hours`).
- **Centralized scalar validation**: Consolidated `dc_opf`, `sim_horizon`, and `[0, 1]` factor bounds into `SimulationConfig.validate()`, invoked from `__post_init__()` and `SystemInput.check_data()` (removing duplicate checks).
- **Backward compatibility**: Kept `SystemInput.__init__` signature unchanged, added `SystemInput.from_config(config)`, and exposed `@property` shims on `SystemInput` delegating to `self.config`.

### 2.2 Consolidate `InputValidator` Module
- **New module `src/pownet/input_validator.py`**: Extracted all consistency checks from `SystemInput.check_data()` (~200 lines) into `InputValidator` with dedicated per-concern methods (`_check_config`, `_check_node_connectivity`, `_check_timeseries_lengths`, `_check_non_negative_capacities`, `_check_thermal_derated_capacity`, `_check_spin_reserve`, `_check_unit_counts_and_topology`, `_check_name_uniqueness`, `_check_ess_attachments`).
- **Aggregated error reporting**: Added `InputValidator.collect_errors(inputs)` so `InputValidator.validate(inputs)` reports all validation failures in a single `ValueError` (while preserving exact single-error messages when only one check fails).
- **Thin delegation**: `SystemInput.check_data()` now delegates directly to `InputValidator.validate(self)`.

### 2.3 Extract `CsvInputLoader` and Declarative Non-Dispatchable Registry
- **New module `src/pownet/input_loader.py`**: Extracted all CSV/JSON reading and parsing logic (~600 lines) from `SystemInput` into `CsvInputLoader`, keeping `SystemInput.load_data()`, `load_thermal_unit_params()`, and `load_ess_params()` as thin delegates.
- **Declarative `NONDISPATCH_SPECS` registry**: Replaced repetitive per-unit-type loading blocks for `hydro`, `daily_hydro`, `weekly_hydro`, `solar`, `wind`, and `import` with a single `NONDISPATCH_SPECS` table used across capacity loading, `must_take` extraction, contracted capacity grouping, topology indexing, and `update_capacity()`.
- **Clean loader-scoped caching**: Moved `_csv_cache` into `CsvInputLoader` so `SystemInput` holds no I/O state.

---

## Phase 3: Domain Dataclasses with Backward-Compatible Shims

### 3.1 Compose Domain Sub-Models inside `SystemInput`
- **Structured domain dataclasses in `src/pownet/input_models.py`**: Added `ThermalData`, `StorageData`, `DemandData`, `NondispatchGroup`, `NetworkData`, and `ContractData`.
- **Composed `SystemInput` facade**: Replaced ~80 flat instance attributes on `SystemInput` with 7 typed sub-models (`config`, `thermal`, `storage`, `demand_data`, `nondispatch`, `network`, `contracts`).
- **Zero-breakage migration**: Exposed backward-compatible `property` shims via `_proxy` / `_nd_proxy` so all existing builders, constraints, and tests continue to work identically while new code and unit tests can target individual sub-models directly.

---

## Phase 4: Static vs. Dynamic Transmission Representation

### 4.1 Replace Duplicated 8,760-Row Transmission DataFrames with `EdgeTimeSeries`
- **`EdgeTimeSeries` in `src/pownet/input_models.py`**: Replaced eager 8,760-row duplication of static `susceptance` and `line_capacity` (`_create_timeseries_of_edges`) with `EdgeTimeSeries`, which stores static edge data in O(|E|) memory (a single dictionary) while supporting time-varying DataFrames via `EdgeTimeSeries.from_dataframe(df)`.
- **Backward-compatible & fast lookups**: Implemented `.loc[timestep, edge]`, `.columns`, `.empty`, `len()`, `has_negative()`, and `.to_dataframe()` on `EdgeTimeSeries`, plus `NetworkData.get_line_capacity()` / `get_susceptance()`, so existing builders and constraints (`system.py`, `system_constr.py`, `variable_func.py`) work unchanged with O(1) lookups and O(|E|) validation.
