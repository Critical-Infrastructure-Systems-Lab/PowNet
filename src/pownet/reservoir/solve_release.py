"""
solve_release.py: Functions to solve the release given other values from a reservoir.
"""

import math

import pandas as pd

from ..optim_model.backend import VarType, create_backend


def solve_release_from_target_storage(
    reservoir_name: str,
    start_day: int,
    end_day: int,
    max_release: float,
    max_storage: float,
    initial_storage: float,
    target_storage: pd.Series,
    minflow: pd.Series,
    total_inflow: pd.Series,
    solver: str = "gurobi",
) -> tuple[pd.Series, pd.Series, pd.Series, float]:
    """Build an optimization problem to find the optimal release from the reservoir.
    The objective is to minimize the storage deviation from the target storage with L1 norm.

    OBJECTIVE FUNCTION:
    min | target_storage - storage | + spill

    Rewrite this as:

    min sum_{day} sbar[day]
    s.t.
    - sbar[day] <= target_storage[day] - storage[day] <= sbar[day]

    CONSTRAINTS:

    """
    model = create_backend(solver=solver, name=f"match_storage_{reservoir_name}")
    try:
        timesteps = range(start_day, end_day + 1)

        # Normalize volumes by max_storage so variables and big-M bounds stay O(1)
        scale = float(max_storage) if float(max_storage) > 0.0 else 1.0
        max_stor = float(max_storage) / scale
        max_rel = float(max_release) / scale
        init_stor = float(initial_storage) / scale

        # Compute tight optimal spill upper bound per day:
        # Since spill is penalized (+1) while release is free (0), at optimality
        # spill[d] > 0 requires storage[d] == max_storage AND release[d] == max_release.
        spill_ub = {}
        for day in timesteps:
            inflow_d = float(total_inflow[day]) / scale
            prev_max = max(init_stor, max_stor) if day == start_day else max_stor
            spill_ub[day] = max(0.0, prev_max + inflow_d - max_rel - max_stor)

        # Create the decision variables (in scaled units)
        release_vars = model.add_vars(
            timesteps,
            lb=0.0,
            ub=max_rel,
            name="release",
        )
        spill_vars = model.add_vars(
            timesteps,
            lb=0.0,
            ub=spill_ub,
            name="spill",
        )
        storage_vars = model.add_vars(
            timesteps,
            lb=0.0,
            ub=max_stor,
            name="storage",
        )
        # The deviation from target storage is represented by sbar
        sbar = model.add_vars(
            timesteps,
            lb=0.0,
            name="sbar",
        )

        # Binary indicator only on days where flood spill is physically possible
        flood_days = [day for day in timesteps if spill_ub[day] > 0.0]
        is_spilling = (
            model.add_vars(
                flood_days,
                vtype=VarType.BINARY,
                name="is_spilling",
            )
            if flood_days
            else {}
        )

        # Create the objective function
        model.set_objective(
            model.qsum(sbar[day] + spill_vars[day] for day in timesteps),
            sense="min",
        )

        # Lower and upper bounds for the storage deviation are defined by sbar
        model.add_constrs(
            {
                day: -1 * sbar[day]
                <= float(target_storage[day]) / scale - storage_vars[day]
                for day in timesteps
            },
            name="c_min_sbar",
        )
        model.add_constrs(
            {
                day: float(target_storage[day]) / scale - storage_vars[day]
                <= sbar[day]
                for day in timesteps
            },
            name="c_max_sbar",
        )
        # Minimum release
        model.add_constrs(
            {day: release_vars[day] >= float(minflow[day]) / scale for day in timesteps},
            name="c_min_release",
        )

        # Complementarity & optimality cuts on potential flood days:
        # spill[d] > 0 => is_spilling[d] = 1 => storage[d] == max_stor & release[d] == max_rel
        for day in flood_days:
            minflow_d = float(minflow[day]) / scale
            model.add_constr(
                spill_vars[day] <= spill_ub[day] * is_spilling[day],
                name=f"c_spill_ub[{day}]",
            )
            model.add_constr(
                storage_vars[day] >= max_stor * is_spilling[day],
                name=f"c_spill_full_storage[{day}]",
            )
            if max_rel > minflow_d:
                model.add_constr(
                    release_vars[day]
                    >= minflow_d + (max_rel - minflow_d) * is_spilling[day],
                    name=f"c_spill_max_release[{day}]",
                )

        # The storage at the start day is the initial storage
        model.add_constr(
            storage_vars[start_day]
            == init_stor
            + float(total_inflow[start_day]) / scale
            - release_vars[start_day]
            - spill_vars[start_day],
            name="c_initial_storage",
        )

        # Storage at other days
        model.add_constrs(
            {
                day: storage_vars[day]
                == storage_vars[day - 1]
                + float(total_inflow[day]) / scale
                - release_vars[day]
                - spill_vars[day]
                for day in range(start_day + 1, end_day + 1)
            },
            name="c_storage",
        )

        model.update()
        model.optimize(log_to_console=False)

        if model.is_infeasible():
            model.write_iis(".", f"release_from_storage_{reservoir_name}")
            raise Exception(f"Match storage is infeasible: {reservoir_name}")

        opt_release = pd.Series(
            [model.get_var_value(release_vars[i]) * scale for i in release_vars],
            name="release",
            index=timesteps,
        )
        opt_spill = pd.Series(
            [model.get_var_value(spill_vars[i]) * scale for i in spill_vars],
            name="spill",
            index=timesteps,
        )
        opt_storage = pd.Series(
            [model.get_var_value(storage_vars[i]) * scale for i in storage_vars],
            name="storage",
            index=timesteps,
        )
        return opt_release, opt_spill, opt_storage, model.get_objval() * scale
    finally:
        model.dispose()


def solve_release_from_dispatch(
    reservoir_name: str,
    daily_dispatch: float,
    turbine_factor: float,
    max_head: float,
    max_level: float,
    min_level: float,
    level_t0: float,
    storage_max: float,
    storage_t0: float,
    inflow: float,
    min_release: float,
    max_release: float,
    max_generation: float,
) -> tuple[float, float, float, float, float, float, float]:
    """Solve for the optimal daily release matching a target daily hydropower dispatch.

    Problem formulation (single scalar decision variable ``r = release``):
        min  |daily_dispatch - 24 * min(unb_hourly_hydropower(r), max_generation)|
        s.t.
          r in [min_release, min(max_release, storage_t0 + inflow)]
          spill(r)   = max(0, storage_t0 + inflow - storage_max - r)
          storage(r) = min(storage_max, storage_t0 + inflow - r)
          level(r)   = storage(r) / storage_max * (max_level - min_level) + min_level
          head(r)    = max_head - (max_level - (level_t0 + level(r)) / 2)
          unb_hourly_hydropower(r) = c_power * head(r) * r
              where c_power = turbine_factor * 998 * 9.81 / (24 * 3600) / 1e6

    Exact closed-form 1D solution:
        Because every state variable is a deterministic function of ``r``, the
        bilinear product ``head(r) * r`` reduces to two smooth regimes split at the
        spill threshold ``r_spill = storage_t0 + inflow - storage_max``:

        1. Spilling (``r <= r_spill``):
           ``storage(r) = storage_max`` and ``level(r) = max_level`` are constant, so
           ``head(r) = H_const = max_head - (max_level - level_t0) / 2`` and
           ``unb_hourly_hydropower(r) = c_power * H_const * r`` is purely linear in ``r``.
           Target intersections are ``r = P_star / (c_power * H_const)``.

        2. Non-spilling (``r >= r_spill``):
           ``spill(r) = 0``, so storage, level, and head decrease linearly in ``r``:
           ``head(r) = h0 - h1 * r`` with ``h1 = (max_level - min_level) / (2 * storage_max)``.
           ``unb_hourly_hydropower(r) = c_power * (h0 * r - h1 * r^2)`` is a concave
           quadratic with vertex ``r_peak = h0 / (2 * h1)`` and target roots given
           directly by the quadratic formula.

        Over the compact interval ``[r_lo, r_hi]``, the global minimum of the
        continuous piecewise-linear/quadratic objective must occur at either:
          - an exact root where ``unb_hourly_hydropower(r) == daily_dispatch / 24``,
          - a turbine-cap point where ``unb_hourly_hydropower(r) == max_generation``,
          - the parabola vertex ``r_peak = h0 / (2 * h1)``, or
          - a boundary/kink point (``r_lo``, ``r_hi``, ``r_spill``, or ``head(r) == 0``).

        Evaluating these candidates in ascending order of ``r`` guarantees the exact
        global optimum to machine precision and breaks ties in favor of the smallest
        water release (avoiding unnecessary discharge when turbine-capped).
    """
    density = 998.0  # kg/m3
    gravity = 9.81  # m/s2
    num_seconds_in_day = 24.0 * 3600.0
    c_power = turbine_factor * density * gravity / num_seconds_in_day / 1e6

    # Feasible release interval satisfying min/max release and non-negative storage
    r_lo = float(min_release)
    r_hi = float(min(max_release, storage_t0 + inflow))
    if r_lo > r_hi + 1e-9:
        raise ValueError(f"Matching dispatch is infeasible: {reservoir_name}")
    r_hi = max(r_lo, r_hi)

    def _evaluate(r: float) -> tuple[float, float, float, float, float, float, float, float]:
        spill = max(0.0, storage_t0 + inflow - storage_max - r)
        storage = storage_t0 + inflow - r - spill
        level = storage / storage_max * (max_level - min_level) + min_level
        head = max_head - (max_level - 0.5 * (level_t0 + level))
        unb_hourly = c_power * head * r
        hourly = min(unb_hourly, max_generation)
        daily = hourly * 24.0
        mismatch = abs(daily_dispatch - daily)
        return (r, spill, storage, level, hourly, daily, mismatch, head)

    r_spill = storage_t0 + inflow - storage_max
    target_hourly = daily_dispatch / 24.0
    candidates = [r_lo, r_hi]
    if r_lo < r_spill < r_hi:
        candidates.append(r_spill)

    # Segment 1 (spilling): r <= r_spill -> storage = storage_max, head is constant
    s1_hi = min(r_hi, r_spill)
    if r_lo <= s1_hi:
        h_const = max_head - 0.5 * (max_level - level_t0)
        if c_power * h_const > 0.0:
            for tgt in (target_hourly, max_generation):
                r_cand = tgt / (c_power * h_const)
                if r_lo <= r_cand <= s1_hi:
                    candidates.append(r_cand)

    # Segment 2 (non-spilling): r >= r_spill -> head(r) = h0 - h1 * r (concave quadratic)
    s2_lo = max(r_lo, r_spill)
    if s2_lo <= r_hi:
        slope_lvl = (max_level - min_level) / storage_max
        h0 = (
            max_head
            - max_level
            + 0.5 * (level_t0 + min_level + slope_lvl * (storage_t0 + inflow))
        )
        h1 = 0.5 * slope_lvl
        if h1 > 0.0:
            for r_special in (h0 / h1, h0 / (2.0 * h1)):
                if s2_lo <= r_special <= r_hi:
                    candidates.append(r_special)
            if c_power > 0.0:
                for tgt in (target_hourly, max_generation):
                    disc = h0 * h0 - 4.0 * h1 * (tgt / c_power)
                    if disc >= 0.0:
                        sqrt_disc = math.sqrt(disc)
                        for r_cand in (
                            (h0 - sqrt_disc) / (2.0 * h1),
                            (h0 + sqrt_disc) / (2.0 * h1),
                        ):
                            if s2_lo <= r_cand <= r_hi:
                                candidates.append(r_cand)
        elif c_power * h0 > 0.0:
            for tgt in (target_hourly, max_generation):
                r_cand = tgt / (c_power * h0)
                if s2_lo <= r_cand <= r_hi:
                    candidates.append(r_cand)

    # Sort ascending so ties in mismatch prefer the smaller water release
    best = None
    for r in sorted(candidates):
        res = _evaluate(r)
        head = res[7]
        if head < -1e-9 or head > max_head + 1e-9:
            continue
        if best is None or res[6] < best[6] - 1e-12:
            best = res

    if best is None:
        raise ValueError(f"Matching dispatch is infeasible: {reservoir_name}")

    return best[:7]
