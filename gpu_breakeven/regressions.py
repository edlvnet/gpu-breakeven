"""The acceptance ledger: recompute the numbers we already published.

Two groups:

``reported``      -- the 16 targets from *The 30 kW question* and *Why your
                     inference bill has nothing to do with GPU price*. This is
                     the acceptance test; ``make regress`` prints n/16.
``supplementary`` -- everything the extension adds: the full-TCO stack, the
                     per-GPU-hour ladder, the two scopes and the industrial
                     power run. ``regress --all`` prints these too.

A miss is never fixed by adjusting a default. The delta is printed and the
process exits non-zero.
"""

from __future__ import annotations

import sys
from dataclasses import dataclass
from typing import Callable, TextIO

from .assumptions import Assumptions
from .model import Model, Scope
from .report import render_regressions
from .scenario import Scenario, build


@dataclass(frozen=True)
class Regression:
    key: str
    target: str
    published: float
    model: float
    tolerance: float

    @property
    def delta(self) -> float:
        return self.model - self.published

    @property
    def passed(self) -> bool:
        return abs(self.delta) <= self.tolerance + 1e-12


def _reg(a: Assumptions, key: str, target: str, model_value: float) -> Regression:
    entry = a.entry(key)
    published = float(entry.value)
    tolerance = float(entry.tolerance) if entry.tolerance is not None else 0.005
    return Regression(
        key=key, target=target, published=published, model=float(model_value), tolerance=tolerance
    )


def _facility_at(model: Model, rent: float) -> float:
    return model.with_facility(rent_per_kw_month=rent).stack(Scope.FACILITY).total


def reported(a: Assumptions, scenario: Scenario | None = None) -> list[Regression]:
    """The 16 published targets, in the order the ledger prints them."""
    scenario = scenario or build(a)
    model = scenario.model
    fp = model.footprint
    floor = model.stack(Scope.FACILITY)
    base = a.number("market.h100_on_demand.akash_floor")
    cheap = a.number("market.h100_on_demand.runpod_community")
    low, mid, high = (float(v) for v in a.numbers("facility.colo_rent_rungs"))

    def u_at(price: float, rent: float) -> float:
        return model.with_facility(rent_per_kw_month=rent).break_even_utilisation(price, Scope.FACILITY)

    return [
        _reg(a, "published.mult.aws", "throughput_multiple_aws",
             model.throughput_multiple(a.number("market.h100_on_demand.aws_p5"), base)),
        _reg(a, "published.mult.azure", "throughput_multiple_azure",
             model.throughput_multiple(a.number("market.h100_on_demand.azure_nc40ads_h100_v5"), base)),
        _reg(a, "published.mult.gcp", "throughput_multiple_gcp",
             model.throughput_multiple(a.number("market.h100_on_demand.gcp_a3"), base)),
        _reg(a, "published.kw.it_load", "kw.it_load", fp.it_load_kw),
        _reg(a, "published.kw.facility_load", "kw.facility_load", fp.facility_load_kw),
        _reg(a, "published.kw.kwh_month", "kw.kwh_month", fp.kwh_month),
        _reg(a, "published.kw.energy_month", "kw.energy_month", floor.electricity),
        _reg(a, "published.kw.total_rent_low", "kw.total_rent150", _facility_at(model, low)),
        _reg(a, "published.kw.total_rent_mid", "kw.total_rent200", _facility_at(model, mid)),
        _reg(a, "published.kw.total_rent_high", "kw.total_rent250", _facility_at(model, high)),
        _reg(a, "published.kw.floor_rate_100pct", "kw.floor_rate_100pct",
             model.with_facility(rent_per_kw_month=low).cost_per_gpu_hour(1.0, Scope.FACILITY)),
        _reg(a, "published.kw.floor_rate_20pct", "kw.floor_rate_20pct",
             model.with_facility(rent_per_kw_month=low).cost_per_gpu_hour(0.2, Scope.FACILITY)),
        _reg(a, "published.kw.utilisation_floor_low", "kw.utilisation_floor_low", u_at(base, low)),
        _reg(a, "published.kw.utilisation_floor_high", "kw.utilisation_floor_high", u_at(base, high)),
        _reg(a, "published.kw.utilisation_floor_199_low", "kw.utilisation_floor_199_low", u_at(cheap, low)),
        _reg(a, "published.kw.utilisation_floor_199_high", "kw.utilisation_floor_199_high", u_at(cheap, high)),
    ]


def supplementary(a: Assumptions, scenario: Scenario | None = None) -> list[Regression]:
    """Everything Post 06 adds: full TCO, two scopes, industrial power, cost index."""
    scenario = scenario or build(a)
    model = scenario.model
    full = model.stack(Scope.FULL)
    floor = model.stack(Scope.FACILITY)
    base = a.number("market.h100_on_demand.akash_floor")
    median = a.number("market.h100_on_demand.market_median")
    industrial = a.number("facility.power_price_industrial")
    industrial_model = model.with_facility(power_price=industrial)

    checks: list[tuple[str, str, Callable[[], float]]] = [
        ("post06.tco_total", "tco.total", lambda: full.total),
        ("post06.tco_electricity", "tco.electricity", lambda: full.electricity),
        ("post06.tco_space", "tco.space", lambda: full.space),
        ("post06.tco_depreciation", "tco.depreciation", lambda: full.depreciation),
        ("post06.tco_staff", "tco.staff", lambda: full.staff),
        ("post06.gpu_hour_100", "tco.gpu_hour_100pct", lambda: model.cost_per_gpu_hour(1.0, Scope.FULL)),
        ("post06.gpu_hour_50", "tco.gpu_hour_50pct", lambda: model.cost_per_gpu_hour(0.5, Scope.FULL)),
        ("post06.gpu_hour_30", "tco.gpu_hour_30pct", lambda: model.cost_per_gpu_hour(0.3, Scope.FULL)),
        ("post06.gpu_hour_20", "tco.gpu_hour_20pct", lambda: model.cost_per_gpu_hour(0.2, Scope.FULL)),
        ("post06.u_full_255", "scope2.u_full_255", lambda: model.break_even_utilisation(base, Scope.FULL)),
        ("post06.u_full_372", "scope2.u_full_372", lambda: model.break_even_utilisation(median, Scope.FULL)),
        ("post06.u_full_688", "scope2.u_full_688",
         lambda: model.break_even_utilisation(a.number("market.h100_on_demand.aws_p5"), Scope.FULL)),
        ("post06.u_facility_255", "scope2.u_facility_255",
         lambda: floor.total / (model.footprint.gpu_hours_month * base)),
        ("post06.u_full_255_industrial", "power.u_full_255_industrial",
         lambda: industrial_model.break_even_utilisation(base, Scope.FULL)),
        ("published.index.runpod_low", "index.runpod_low",
         lambda: model.cost_index(a.number("market.h100_on_demand.runpod_community"), median)),
        ("published.index.akash", "index.akash", lambda: model.cost_index(base, median)),
        ("published.index.lambda", "index.lambda",
         lambda: model.cost_index(a.number("market.h100_on_demand.lambda_single_gpu"), median)),
        ("published.index.aws", "index.aws",
         lambda: model.cost_index(a.number("market.h100_on_demand.aws_p5"), median)),
        ("published.index.azure", "index.azure",
         lambda: model.cost_index(a.number("market.h100_on_demand.azure_nc40ads_h100_v5"), median)),
        ("published.index.gcp", "index.gcp",
         lambda: model.cost_index(a.number("market.h100_on_demand.gcp_a3"), median)),
    ]
    return [_reg(a, key, target, fn()) for key, target, fn in checks]


def this_article(a: Assumptions, scenario: Scenario | None = None) -> list[Regression]:
    """The numbers *this* article publishes, counted by ``make regress``.

    ``reported()`` above covers the two earlier posts. This set is the one the
    footnote in the article promises: 40,553 / 90.8% / 24.4% and the rest are
    recomputed on every run, so editing ``assumptions.toml`` cannot move the
    headline while ``regress`` stays green.
    """
    return [reg for reg in supplementary(a, scenario) if reg.key.startswith("post06.")]


def run(
    a: Assumptions,
    scenario: Scenario | None = None,
    show_all: bool = False,
    out: TextIO | None = None,
) -> int:
    out = out or sys.stdout
    scenario = scenario or build(a)
    primary = reported(a, scenario)
    ok = render_regressions(
        primary,
        a,
        out=out,
        title="the two earlier posts: The 30 kW question + the inference bill",
    )
    own = this_article(a, scenario)
    print("", file=out)
    ok = render_regressions(
        own,
        a,
        out=out,
        title="this article: full TCO, two scopes, the per-GPU-hour ladder, industrial power",
        label="this article's published targets",
    ) and ok
    print("", file=out)
    total, passed = len(primary) + len(own), sum(r.passed for r in primary) + sum(r.passed for r in own)
    print(f"regress: {passed}/{total} targets reproduced from cited inputs.", file=out)
    if show_all:
        extra = supplementary(a, scenario)
        print("", file=out)
        ok = render_regressions(
            extra,
            a,
            out=out,
            title="supplementary: the extension (full TCO, two scopes, industrial power, cost index)",
            counted=False,
        ) and ok
    return 0 if ok else 1
