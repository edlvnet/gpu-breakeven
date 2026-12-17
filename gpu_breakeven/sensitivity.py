"""Which input moves the answer most.

For each driver we recompute U* at -20% and +20% of that input and report the
elasticity of U* with respect to it.  The estimator is the mean of the two
one-sided log elasticities::

    e = 1/2 * [ ln(U(x)/U(x0)) / ln(1+h)  +  ln(U(x0)/U(x0/h)) / ln(1-h) ]

The mean rather than the symmetric percentage difference, because U* is not
linear in any of these inputs and the two sides disagree by up to 0.04 for the
drivers with the largest curvature (hours per month).  Both one-sided values
are printed so the disagreement is visible instead of hidden.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Callable

from .model import Model, Scope
from .scenario import Scenario

STEP = 0.20


@dataclass(frozen=True)
class Driver:
    key: str
    label: str
    entry_key: str
    apply: Callable[[Model, float], Model]
    decision: bool = True
    note: str = ""

    @property
    def is_calendar(self) -> bool:
        return not self.decision


def _footprint(name: str) -> Callable[[Model, float], Model]:
    return lambda model, f: model.with_footprint(**{name: getattr(model.footprint, name) * f})


def _facility(name: str) -> Callable[[Model, float], Model]:
    return lambda model, f: model.with_facility(**{name: getattr(model.facility, name) * f})


def _ownership(name: str) -> Callable[[Model, float], Model]:
    return lambda model, f: model.with_ownership(**{name: getattr(model.ownership, name) * f})


DRIVERS: tuple[Driver, ...] = (
    Driver(
        key="hours_per_month",
        label="Hours per month",
        entry_key="facility.hours_per_month",
        apply=_footprint("hours_per_month"),
        decision=False,
        note="calendar convention, not a negotiable input",
    ),
    Driver(
        key="refresh_months",
        label="Refresh horizon",
        entry_key="hardware.refresh_months",
        apply=lambda model, f: model.with_ownership(refresh_months=model.ownership.refresh_months * f),
    ),
    Driver(
        key="gpu_capex",
        label="GPU capex",
        entry_key="hardware.gpu_capex_per_gpu",
        apply=_ownership("gpu_capex_per_gpu"),
    ),
    Driver(
        key="staff_wage",
        label="Staff wage",
        entry_key="staff.annual_wage_median_151244",
        apply=_ownership("annual_wage"),
    ),
    Driver(
        key="colo_rent",
        label="Colo rent",
        entry_key="facility.colo_rent_per_kw_month",
        apply=_facility("rent_per_kw_month"),
    ),
    Driver(
        key="redundancy",
        label="Redundancy (provisioned kW)",
        entry_key="facility.redundancy_multiplier",
        apply=_facility("redundancy"),
    ),
    Driver(
        key="electricity_price",
        label="Electricity price",
        entry_key="facility.power_price_commercial",
        apply=_facility("power_price"),
    ),
    Driver(
        key="pue",
        label="PUE",
        entry_key="facility.pue",
        apply=_footprint("pue"),
    ),
    Driver(
        key="network_storage",
        label="Network + storage capex",
        entry_key="hardware.network_storage_capex_per_gpu",
        apply=_ownership("network_storage_capex_per_gpu"),
        note="ships at 0 (unpriced); cannot be moved by a percentage",
    ),
)


@dataclass(frozen=True)
class Row:
    driver: Driver
    down: float
    base: float
    up: float
    elasticity: float | None

    @property
    def swing(self) -> float:
        return abs(self.down - self.up)

    @property
    def pinned(self) -> bool:
        return self.elasticity is None


def _elasticity(down: float, base: float, up: float, step: float) -> float | None:
    if min(down, base, up) <= 0:
        return None
    one_sided_down = math.log(down / base) / math.log(1.0 - step)
    one_sided_up = math.log(up / base) / math.log(1.0 + step)
    return (one_sided_down + one_sided_up) / 2.0


def table(
    scenario: Scenario,
    price: float | None = None,
    scope: Scope | str = Scope.FULL,
    step: float = STEP,
    value_of: str = "utilisation",
) -> list[Row]:
    """One row per driver, sorted by absolute elasticity (pinned drivers last)."""
    price = scenario.price if price is None else price
    scope = Scope(scope)

    def measure(model: Model) -> float:
        if value_of == "utilisation":
            return model.break_even_utilisation(price, scope)
        if value_of == "gpu_hour":
            return model.cost_per_gpu_hour(utilisation=0.30, scope=scope)
        raise ValueError(f"unknown value_of {value_of!r}")

    base_value = measure(scenario.model)
    rows: list[Row] = []
    for driver in DRIVERS:
        # A driver whose base value is zero cannot be moved by a percentage --
        # record it as pinned instead of printing a fabricated +0.00.
        if driver.apply(scenario.model, 1.0 - step) == scenario.model:
            rows.append(
                Row(driver=driver, down=base_value, base=base_value, up=base_value, elasticity=None)
            )
            continue
        down = measure(driver.apply(scenario.model, 1.0 - step))
        up = measure(driver.apply(scenario.model, 1.0 + step))
        rows.append(
            Row(
                driver=driver,
                down=down,
                base=base_value,
                up=up,
                elasticity=_elasticity(down, base_value, up, step),
            )
        )

    def sort_key(row: Row) -> tuple[int, float]:
        if row.elasticity is None:
            return (1, 0.0)
        return (0, -abs(row.elasticity))

    return sorted(rows, key=sort_key)


def most_sensitive(rows: list[Row]) -> Row | None:
    for row in rows:
        if not row.pinned:
            return row
    return None


def most_sensitive_decision(rows: list[Row]) -> Row | None:
    for row in rows:
        if not row.pinned and row.driver.decision:
            return row
    return None


def pinned(rows: list[Row]) -> list[Row]:
    return [row for row in rows if row.pinned]
