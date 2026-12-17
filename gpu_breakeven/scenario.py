"""Turning cited assumptions into a runnable scenario.

The CLI never reads a number directly; it builds a :class:`Scenario` from
``assumptions.toml`` (optionally overridden on the command line) and every
override that changes a cited default is echoed in the output, so a reader can
see which numbers are ours and which are theirs.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Any

from .assumptions import Assumptions
from .model import FacilityTerms, Footprint, Model, OwnershipTerms, Scope

#: Power profiles are named after the EIA series they quote, because the whole
#: point of the industrial run is that the series -- not the hardware -- moves
#: the answer.
POWER_PROFILES: dict[str, dict[str, str]] = {
    "commercial": {
        "key": "facility.power_price_commercial",
        "series": "EIA Electric Power Monthly Table 5.6.A, U.S. Total, commercial average, September 2026",
        "short": "commercial average",
    },
    "industrial": {
        "key": "facility.power_price_industrial",
        "series": "EIA Electric Power Monthly Table 5.6.A, U.S. Total, industrial average, September 2026",
        "short": "industrial average",
    },
}


@dataclass(frozen=True)
class Scenario:
    """A model plus the provenance of the choices that built it."""

    model: Model
    assumptions: Assumptions
    power_profile: str = "commercial"
    price: float = 2.55
    overrides: tuple[str, ...] = field(default_factory=tuple)

    # -- the two scopes ------------------------------------------------------
    def stack(self, scope: Scope | str = Scope.FULL):
        return self.model.stack(scope)

    def utilisation(self, scope: Scope | str = Scope.FULL, price: float | None = None) -> float:
        return self.model.break_even_utilisation(price if price is not None else self.price, scope)

    def per_gpu_hour(self, utilisation: float, scope: Scope | str = Scope.FULL) -> float:
        return self.model.cost_per_gpu_hour(utilisation, scope)

    # -- provenance ----------------------------------------------------------
    @property
    def power_price(self) -> float:
        return self.model.facility.power_price

    @property
    def power_series(self) -> str:
        return POWER_PROFILES[self.power_profile]["series"]

    @property
    def power_short(self) -> str:
        return POWER_PROFILES[self.power_profile]["short"]

    def entry(self, key: str):
        return self.assumptions.entry(key)

    def with_model(self, model: Model) -> "Scenario":
        return replace(self, model=model)

    def with_price(self, price: float) -> "Scenario":
        return replace(self, price=price)

    def note(self, text: str) -> "Scenario":
        return replace(self, overrides=self.overrides + (text,))


def _power_price(assumptions: Assumptions, power: str | float | None) -> tuple[str, float]:
    """Resolve ``--power``: a named EIA profile or an explicit $/kWh."""
    if power is None:
        profile = "commercial"
        return profile, assumptions.number(POWER_PROFILES[profile]["key"])
    if isinstance(power, (int, float)):
        if power <= 0:
            raise ValueError(f"power price must be positive, got {power!r}")
        return "commercial", float(power)
    token = str(power).strip().lower()
    if token in POWER_PROFILES:
        return token, assumptions.number(POWER_PROFILES[token]["key"])
    try:
        value = float(token)
    except ValueError:
        raise ValueError(
            f"unknown power profile {power!r}; use commercial, industrial or a $/kWh number"
        ) from None
    if value <= 0:
        raise ValueError(f"power price must be positive, got {value!r}")
    return "commercial", value


def build(
    assumptions: Assumptions,
    *,
    systems: int | None = None,
    rent: float | None = None,
    power: str | float | None = None,
    redundancy: float | None = None,
    capex: float | None = None,
    refresh_months: float | None = None,
    ftes: float | None = None,
    price: float | None = None,
) -> Scenario:
    """Build the default scenario, applying any command-line overrides."""
    a = assumptions
    overrides: list[str] = []

    default_systems = int(a.number("facility.systems"))
    if systems is None:
        systems = default_systems
    elif systems != default_systems:
        overrides.append(f"systems={systems} (default {default_systems})")

    profile, power_price = _power_price(a, power)
    if power is not None:
        overrides.append(f"power={profile} at {power_price:.4f} USD/kWh")

    rent_default = a.number("facility.colo_rent_per_kw_month")
    if rent is None:
        rent = rent_default
    elif rent != rent_default:
        overrides.append(f"rent={rent:g} (default {rent_default:g})")

    redundancy_default = a.number("facility.redundancy_multiplier")
    if redundancy is None:
        redundancy = redundancy_default
    elif redundancy != redundancy_default:
        overrides.append(f"redundancy={redundancy:g} (default {redundancy_default:g})")

    capex_default = a.number("hardware.gpu_capex_per_gpu")
    if capex is None:
        capex = capex_default
    elif capex != capex_default:
        overrides.append(f"capex={capex:g} (default {capex_default:g})")

    refresh_default = a.number("hardware.refresh_months")
    if refresh_months is None:
        refresh_months = refresh_default
    elif refresh_months != refresh_default:
        overrides.append(f"refresh_months={refresh_months:g} (default {refresh_default:g})")

    ftes_default = a.number("staff.ftes")
    if ftes is None:
        ftes = ftes_default
    elif ftes != ftes_default:
        overrides.append(f"ftes={ftes:g} (default {ftes_default:g})")

    price_default = a.number("market.h100_on_demand.akash_floor")
    if price is None:
        price = price_default
    elif price != price_default:
        overrides.append(f"price={price:g} (default {price_default:g})")

    footprint = Footprint(
        systems=int(systems),
        gpus_per_system=int(a.number("facility.gpus_per_system")),
        kw_per_system=a.number("facility.kw_per_system"),
        pue=a.number("facility.pue"),
        hours_per_month=a.number("facility.hours_per_month"),
    )
    facility = FacilityTerms(
        power_price=power_price,
        rent_per_kw_month=float(rent),
        redundancy=float(redundancy),
    )
    ownership = OwnershipTerms(
        gpu_capex_per_gpu=float(capex),
        refresh_months=float(refresh_months),
        network_storage_capex_per_gpu=a.number("hardware.network_storage_capex_per_gpu"),
        staff_ftes=float(ftes),
        annual_wage=a.number("staff.annual_wage_median_151244"),
        benefits_share=a.number("staff.benefits_share_of_total_comp"),
    )
    model = Model(footprint=footprint, facility=facility, ownership=ownership)
    return Scenario(
        model=model,
        assumptions=a,
        power_profile=profile,
        price=float(price),
        overrides=tuple(overrides),
    )


#: The published rental ladder, cheapest first. Prices are the cited per-GPU-hour
#: defaults; the label is what a reader sees.
LADDER: tuple[tuple[str, str], ...] = (
    ("RunPod community (PCIe)", "market.h100_on_demand.runpod_community"),
    ("Akash H100 floor", "market.h100_on_demand.akash_floor"),
    ("Akash H100 median", "market.h100_on_demand.akash_median"),
    ("Lambda single-GPU SXM", "market.h100_on_demand.lambda_single_gpu"),
    ("AWS p5", "market.h100_on_demand.aws_p5"),
    ("Azure NC40ads H100 v5", "market.h100_on_demand.azure_nc40ads_h100_v5"),
    ("GCP A3", "market.h100_on_demand.gcp_a3"),
)


def ladder(assumptions: Assumptions) -> list[tuple[str, float]]:
    return sorted(
        ((label, assumptions.number(key)) for label, key in LADDER), key=lambda pair: pair[1]
    )
