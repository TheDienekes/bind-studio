"""HOSAS mapping tool.

Joins a Joystick Gremlin profile (physical input -> vJoy input) with an Elite
Dangerous binds file (vJoy input -> game function) so the full chain is
visible, checkable, and generatable from one place.
"""

__version__ = "1.0.0"

from .model import (  # noqa: F401
    ELITE_AXIS_KEY,
    MAX_VJOY_AXES,
    EliteBinding,
    EliteBinds,
    GremlinMapping,
    GremlinProfile,
    Issue,
    PhysicalInput,
    VJoyTarget,
)
