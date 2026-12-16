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
