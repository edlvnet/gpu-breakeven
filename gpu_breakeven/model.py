"""The arithmetic: two scopes over one footprint.

Facility-floor scope  -- power and space only.  This is what the published
                         "30 kW question" article computes: what the room costs
                         before a single GPU is amortised.
Full-TCO scope        -- facility floor + hardware depreciation + staff.

Both scopes price the *same* footprint, which is the point of the comparison:
the footprint does not change between 24.4% and 90.8%, only the definition of
cost does.
"""

from __future__ import annotations

import dataclasses
from dataclasses import dataclass
from enum import Enum
from typing import Any


class Scope(str, Enum):
    FACILITY = "facility"
    FULL = "full"

    @property
    def label(self) -> str:
        return {
            Scope.FACILITY: "facility floor",
            Scope.FULL: "full TCO",
        }[self]


@dataclass(frozen=True)
class Footprint:
    """Physical shape of the deployment. Immutable; use :meth:`replace`."""

    systems: int = 3
    gpus_per_system: int = 8
    kw_per_system: float = 10.2
    pue: float = 1.5
    hours_per_month: float = 730.0

    def __post_init__(self) -> None:
        for name in ("systems", "gpus_per_system"):
            if getattr(self, name) <= 0:
                raise ValueError(f"{name} must be positive, got {getattr(self, name)!r}")
        for name in ("kw_per_system", "pue", "hours_per_month"):
            if getattr(self, name) <= 0:
                raise ValueError(f"{name} must be positive, got {getattr(self, name)!r}")

    @property
    def gpus(self) -> int:
        return self.systems * self.gpus_per_system

    @property
    def it_load_kw(self) -> float:
        """Nameplate IT load, before the power-usage multiplier."""
        return self.systems * self.kw_per_system

    @property
    def facility_load_kw(self) -> float:
        """Load at the meter: IT load multiplied by PUE."""
        return self.it_load_kw * self.pue

    @property
    def kwh_month(self) -> float:
        return self.facility_load_kw * self.hours_per_month

    @property
    def gpu_hours_month(self) -> float:
        """Total GPU-hours available in the month (before utilisation)."""
        return self.gpus * self.hours_per_month

    def replace(self, **changes: Any) -> "Footprint":
        return dataclasses.replace(self, **changes)


@dataclass(frozen=True)
class FacilityTerms:
    """What the room costs to run."""

    power_price: float = 0.1427
    rent_per_kw_month: float = 200.0
    redundancy: float = 1.0

    def __post_init__(self) -> None:
        if self.power_price <= 0:
            raise ValueError(f"power_price must be positive, got {self.power_price!r}")
        if self.rent_per_kw_month < 0:
            raise ValueError(f"rent_per_kw_month must not be negative, got {self.rent_per_kw_month!r}")
        if self.redundancy <= 0:
            raise ValueError(f"redundancy must be positive, got {self.redundancy!r}")

    @property
    def provisioned_kw(self) -> float:
        """kW billed by the colo: IT load times the redundancy multiplier."""
        return self.redundancy

    def replace(self, **changes: Any) -> "FacilityTerms":
        return dataclasses.replace(self, **changes)


@dataclass(frozen=True)
class OwnershipTerms:
    """What owning the hardware costs."""

    gpu_capex_per_gpu: float = 35_700.0
    refresh_months: float = 48.0
    network_storage_capex_per_gpu: float = 0.0
    staff_ftes: float = 1.0
    annual_wage: float = 99_130.0
    benefits_share: float = 0.30

    def __post_init__(self) -> None:
        if self.gpu_capex_per_gpu < 0:
            raise ValueError("gpu_capex_per_gpu must not be negative")
        if self.refresh_months <= 0:
            raise ValueError(f"refresh_months must be positive, got {self.refresh_months!r}")
        if self.network_storage_capex_per_gpu < 0:
            raise ValueError("network_storage_capex_per_gpu must not be negative")
        if self.staff_ftes < 0:
            raise ValueError("staff_ftes must not be negative")
        if self.annual_wage < 0:
            raise ValueError("annual_wage must not be negative")
        if not 0 <= self.benefits_share < 1:
            raise ValueError(f"benefits_share must be in [0, 1), got {self.benefits_share!r}")

    @property
    def staff_total_comp_annual(self) -> float:
        """Benefits are a share of *total* compensation, so divide, don't multiply.

        wage / (1 - share) is the loaded cost.  Multiplying the wage by
        (1 + share) instead understates the loaded cost and is the single most
        common error in this arithmetic.
        """
        return self.staff_ftes * self.annual_wage / (1.0 - self.benefits_share)

    @property
    def staff_monthly(self) -> float:
        return self.staff_total_comp_annual / 12.0

    def replace(self, **changes: Any) -> "OwnershipTerms":
        return dataclasses.replace(self, **changes)


@dataclass(frozen=True)
class CostStack:
    """A monthly cost stack in USD, itemised so the shares stay visible."""

    scope: Scope
    electricity: float
    space: float
    depreciation: float
    network_storage: float
    staff: float
    unpriced: tuple[str, ...] = ()

    @property
    def items(self) -> list[tuple[str, float]]:
        return [
            ("electricity", self.electricity),
            ("space", self.space),
            ("depreciation", self.depreciation),
            ("network/storage", self.network_storage),
            ("staff", self.staff),
        ]

    @property
    def total(self) -> float:
        return sum(value for _, value in self.items)

    def item(self, name: str) -> float:
        for item_name, value in self.items:
            if item_name == name:
                return value
        raise KeyError(name)

    def share(self, name: str) -> float:
        total = self.total
        return self.item(name) / total if total else 0.0

    def shares(self) -> dict[str, float]:
        return {name: self.share(name) for name, _ in self.items}


#: Produce the "unpriced" note rather than folding a guess into another line.
NETWORK_STORAGE_UNPRICED = "network + storage"


@dataclass(frozen=True)
class Model:
    """A footprint plus its cost terms. Pure functions, no I/O."""

    footprint: Footprint
    facility: FacilityTerms
    ownership: OwnershipTerms

    # -- cost stacks ---------------------------------------------------------
    def stack(self, scope: Scope | str = Scope.FULL) -> CostStack:
        scope = Scope(scope)
        electricity = self.footprint.kwh_month * self.facility.power_price
        space = (
            self.facility.rent_per_kw_month
            * self.footprint.it_load_kw
            * self.facility.redundancy
        )
        unpriced: tuple[str, ...] = ()
        if self.ownership.network_storage_capex_per_gpu == 0:
            unpriced = (NETWORK_STORAGE_UNPRICED,)

        if scope is Scope.FACILITY:
            return CostStack(
                scope=scope,
                electricity=electricity,
                space=space,
                depreciation=0.0,
                network_storage=0.0,
                staff=0.0,
                unpriced=unpriced,
            )

        depreciation = (
            self.footprint.gpus * self.ownership.gpu_capex_per_gpu / self.ownership.refresh_months
        )
        network_storage = (
            self.footprint.gpus
            * self.ownership.network_storage_capex_per_gpu
            / self.ownership.refresh_months
        )
        return CostStack(
            scope=scope,
            electricity=electricity,
            space=space,
            depreciation=depreciation,
            network_storage=network_storage,
            staff=self.ownership.staff_monthly,
            unpriced=unpriced,
        )

    # -- unit rates ----------------------------------------------------------
    def cost_per_gpu_hour(
        self, utilisation: float, scope: Scope | str = Scope.FULL
    ) -> float:
        """Cost per GPU-hour *sold* at the given utilisation."""
        if not 0 < utilisation <= 1:
            raise ValueError(f"utilisation must be in (0, 1], got {utilisation!r}")
        sold = self.footprint.gpu_hours_month * utilisation
        return self.stack(scope).total / sold

    def break_even_utilisation(
        self, price_per_gpu_hour: float, scope: Scope | str = Scope.FULL
    ) -> float:
        """Utilisation at which owning costs exactly ``price_per_gpu_hour``.

        A value above 1.0 means no utilisation makes owning break even against
        that rental price -- the caller should print "never" rather than a
        percentage above 100%.
        """
        if price_per_gpu_hour <= 0:
            raise ValueError(f"price must be positive, got {price_per_gpu_hour!r}")
        capacity_value = self.footprint.gpu_hours_month * price_per_gpu_hour
        return self.stack(scope).total / capacity_value

    def breaks_even(
        self, price_per_gpu_hour: float, scope: Scope | str = Scope.FULL
    ) -> bool:
        return self.break_even_utilisation(price_per_gpu_hour, scope) <= 1.0

    # -- comparison ----------------------------------------------------------
    @staticmethod
    def throughput_multiple(provider_price: float, baseline_price: float) -> float:
        """How much more throughput a pricier offer must serve to tie per token.

        If one offer costs P times more per hour it must serve P times the
        tokens in that hour to break even on cost per token.
        """
        if baseline_price <= 0:
            raise ValueError("baseline price must be positive")
        return provider_price / baseline_price

    @staticmethod
    def cost_index(provider_price: float, reference_price: float) -> float:
        """Same arithmetic, expressed against a market median instead of a floor."""
        if reference_price <= 0:
            raise ValueError("reference price must be positive")
        return provider_price / reference_price

    # -- composition ---------------------------------------------------------
    def replace(self, **changes: Any) -> "Model":
        return dataclasses.replace(self, **changes)

    def with_footprint(self, **changes: Any) -> "Model":
        return dataclasses.replace(self, footprint=self.footprint.replace(**changes))

    def with_facility(self, **changes: Any) -> "Model":
        return dataclasses.replace(self, facility=self.facility.replace(**changes))

    def with_ownership(self, **changes: Any) -> "Model":
        return dataclasses.replace(self, ownership=self.ownership.replace(**changes))
