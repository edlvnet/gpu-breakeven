"""gpu-breakeven: on-prem/colo GPU capacity vs rented GPU-hours, with citations.

The model answers one question: at what utilisation does owning 24 H100s cost
the same per GPU-hour as renting one?  Every input it reads comes from
assumptions.toml and carries a source, a URL and the date it was checked.

Public entry points are in :mod:`gpu_breakeven.cli`; run ``python3 -m
gpu_breakeven --help``.
"""

__version__ = "1.0.0"
__all__ = ["__version__"]
