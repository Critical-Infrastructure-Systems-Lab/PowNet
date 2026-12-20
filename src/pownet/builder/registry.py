"""registry.py: Shared registry of optimization variables and key constraints across component builders."""

from dataclasses import dataclass, field
from typing import Any


@dataclass
class VariableRegistry:
    """Shared container for decision variables and key constraint handles.

    Component builders populate their own fields during ``add_variables`` (and
    ``add_constraints`` / ``update_constraints``), allowing cross-component
    builders such as ``SystemBuilder`` to read them without tight coupling or
    ``**kwargs`` plumbing in ``ModelBuilder``.
    """

    # Thermal unit variables
    pthermal: Any = field(default_factory=dict)
    vpower: Any = field(default_factory=dict)
    vpowerbar: Any = field(default_factory=dict)
    status: Any = field(default_factory=dict)
    startup: Any = field(default_factory=dict)
    shutdown: Any = field(default_factory=dict)
    spin: Any = field(default_factory=dict)

    # Hydro unit variables
    phydro: Any = field(default_factory=dict)

    # Non-dispatchable unit variables
    psolar: Any = field(default_factory=dict)
    pwind: Any = field(default_factory=dict)
    pimp: Any = field(default_factory=dict)

    # Energy storage variables
    pcharge: Any = field(default_factory=dict)
    pdischarge: Any = field(default_factory=dict)
    charge_state: Any = field(default_factory=dict)

    # Key shared constraint handles
    c_flow_balance: Any = field(default_factory=dict)
