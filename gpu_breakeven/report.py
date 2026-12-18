"""Rendering. Pure text out, so a reader can diff two runs."""

from __future__ import annotations

import json
import sys
from io import StringIO
from pathlib import Path
from typing import Iterable, TextIO

from .assumptions import REPO_ROOT, Assumptions
from .model import NETWORK_STORAGE_UNPRICED, Scope
from . import sensitivity as sens
from .scenario import Scenario, ladder
from .units import money, pct, per_1000_queries, per_mtok, per_query

WIDTH = 92
UTILISATIONS = (1.0, 0.5, 0.3, 0.2)


def _line(char: str = "-") -> str:
    return char * WIDTH


def _table(
    headers: list[str],
    rows: Iterable[list[str]],
    aligns: list[str] | None = None,
) -> list[str]:
    rows = [list(row) for row in rows]
    widths = [len(h) for h in headers]
    for row in rows:
        for i, cell in enumerate(row):
            widths[i] = max(widths[i], len(cell))
    if aligns is None:
        aligns = ["l"] + ["r"] * (len(headers) - 1)

    def fmt(cells: list[str]) -> str:
        out = []
        for cell, width, align in zip(cells, widths, aligns):
            out.append(cell.ljust(width) if align == "l" else cell.rjust(width))
        return "  ".join(out).rstrip()

    lines = [fmt(headers), _table_rule(widths)]
    lines.extend(fmt(row) for row in rows)
    return lines


def _table_rule(widths: list[int]) -> str:
    return "  ".join("-" * w for w in widths)


def never_or_pct(value: float, decimals: int = 1) -> str:
    if value > 1.0:
        return "never"
    return pct(value, decimals)


def display_path(path) -> str:
    """The assumptions file as a reader sees it: relative inside the repo.

    Transcripts in docs/ are regenerated on other machines, so an absolute
    ``/home/<someone>/...`` path in the header would make every run differ.
    """
    p = Path(path)
    try:
        return str(p.resolve().relative_to(REPO_ROOT))
    except (ValueError, OSError):
        return str(p)


def _header(a: Assumptions, scenario: Scenario | None = None, title: str = "") -> list[str]:
    path = display_path(a.path) if a.path else "<in-memory>"
    schema = a.meta.get("schema", "?")
    updated = a.meta.get("updated", "?")
    lines = ["Blulama -- on-prem vs cloud GPU break-even"]
    lines.append(f"assumptions: {path} (schema {schema}, updated {updated})")
    if scenario and scenario.overrides:
        lines.append("overrides: " + "; ".join(scenario.overrides))
    if title:
        lines.append(_line())
        lines.append(title)
    return lines


def _footprint_lines(scenario: Scenario) -> list[str]:
    fp = scenario.model.footprint
    own = scenario.model.ownership
    capex_total = fp.gpus * own.gpu_capex_per_gpu
    room = scenario.model.facility
    lines = [
        f"footprint   {fp.systems} systems x {fp.gpus_per_system} GPU = {fp.gpus} GPU"
        f" | {fp.kw_per_system:g} kW/system | PUE {fp.pue:g} | {fp.hours_per_month:g} h/month",
        f"            IT load {fp.it_load_kw:.1f} kW -> facility {fp.facility_load_kw:.1f} kW"
        f" -> {fp.kwh_month:,.0f} kWh/month",
        f"            capex {money(capex_total)} ({fp.gpus} x {money(own.gpu_capex_per_gpu)})"
        f" over {own.refresh_months:g} months",
        f"room terms  {scenario.power_short} {room.power_price * 100:.2f} c/kWh"
        f" | colo {money(room.rent_per_kw_month)}/kW-month"
        f" | {room.redundancy:g} provisioned kW per IT kW",
        f"staff       {own.staff_ftes:g} FTE x {money(own.annual_wage)} /"
        f" (1 - {own.benefits_share:.2f}) / 12 = {money(own.staff_monthly, 2)}/month",
    ]
    return lines


# ---------------------------------------------------------------------------
# report
# ---------------------------------------------------------------------------
def render_report(a: Assumptions, scenario: Scenario, out: TextIO | None = None) -> None:
    out = out or sys.stdout
    facility = scenario.model.stack(Scope.FACILITY)
    full = scenario.model.stack(Scope.FULL)
    fp = scenario.model.footprint
    price = scenario.price

    lines = _header(a, scenario)
    lines.append("")
    lines.extend(_footprint_lines(scenario))

    lines.append("")
    lines.append("TWO SCOPES, ONE FOOTPRINT -- the same 24 GPUs, two definitions of cost")
    rows = []
    for stack in (facility, full):
        rows.append(
            [
                stack.scope.label + (" (power + space)" if stack.scope is Scope.FACILITY else " (+ capex + staff)"),
                money(stack.electricity, 2),
                money(stack.space, 2),
                money(stack.depreciation, 2),
                "0 (unpriced)" if NETWORK_STORAGE_UNPRICED in stack.unpriced else money(stack.network_storage, 2),
                money(stack.staff, 2),
                money(stack.total, 2),
            ]
        )
    lines.extend(
        _table(
            ["scope", "electricity", "space", "depreciation", "network/storage", "staff", "total/month"],
            rows,
            aligns=["l", "r", "r", "r", "r", "r", "r"],
        )
    )

    gap = full.total - facility.total
    points = (full.total - facility.total) / (fp.gpu_hours_month * price) * 100.0
    lines.append("")
    lines.append("break-even utilisation U* -- the share of the month you must sell")
    rows = []
    for stack in (facility, full):
        u = stack.total / (fp.gpu_hours_month * price)
        rows.append([stack.scope.label, never_or_pct(u), money(stack.total / fp.gpu_hours_month, 2)])
    lines.extend(
        _table(
            ["scope", f"U* at {money(price, 2)}/GPU-hr", "cost per GPU-hour at 100%"],
            rows,
        )
    )

    lines.append("")
    lines.append(
        f"the gap, in one line: facility floor {pct(facility.total / (fp.gpu_hours_month * price))}"
        f" -> full TCO {pct(full.total / (fp.gpu_hours_month * price))}"
        f" = +{points:.1f} points of break-even utilisation on the same footprint"
    )
    lines.append(
        f"  {money(gap)} of the {money(full.total)} monthly stack is not in the room:"
        f" depreciation {money(full.depreciation)} ({pct(full.share('depreciation'), 0)} of monthly cost)"
        f" and staff {money(full.staff)} ({pct(full.share('staff'), 0)})."
    )
    lines.append(
        f"  electricity is {money(full.electricity)} ({pct(full.share('electricity'), 0)}) and worth"
        f" {(facility.electricity / (fp.gpu_hours_month * price)) * 100:.1f} points of U*."
        " It arrives before the first customer; it does not decide the answer."
    )

    lines.append("")
    lines.append(f"$/GPU-hour sold ({fp.gpus} GPU x {fp.hours_per_month:g} h = {fp.gpu_hours_month:,.0f} GPU-hours/month)")
    rows = []
    for utilisation in UTILISATIONS:
        rows.append(
            [
                pct(utilisation, 0),
                f"{fp.gpu_hours_month * utilisation:,.0f}",
                money(facility.total / (fp.gpu_hours_month * utilisation), 2),
                money(full.total / (fp.gpu_hours_month * utilisation), 2),
            ]
        )
    lines.extend(_table(["utilisation", "GPU-hours sold", "facility floor", "full TCO"], rows))

    lines.append("")
    lines.append(f"break-even against the published rental ladder (U* at each offer's price)")
    rows = []
    oversubscribed = False
    for label, offer in ladder(a):
        u_floor = facility.total / (fp.gpu_hours_month * offer)
        u_full = full.total / (fp.gpu_hours_month * offer)
        if u_full > 1.0:
            oversubscribed = True
        rows.append([label, money(offer, 2), pct(u_floor), never_or_pct(u_full)])
    lines.extend(_table(["offer", "$/GPU-hr", "facility floor U*", "full TCO U*"], rows))
    if oversubscribed:
        lines.append(
            "  never = the full-TCO answer needs more than 100% of the GPU-hours that exist:"
            " renting wins at any utilisation."
        )

    lines.append("")
    lines.append(
        "reading: the facility floor answers 'what does the room cost per GPU-hour'. The full TCO answers"
    )
    lines.append(
        "'what does owning cost per GPU-hour'. Post 06's argument is the distance between those two rows."
    )

    print("\n".join(lines), file=out)


# ---------------------------------------------------------------------------
# sensitivity
# ---------------------------------------------------------------------------
def render_sensitivity(
    a: Assumptions,
    scenario: Scenario,
    out: TextIO | None = None,
    price: float | None = None,
    scope: Scope | str = Scope.FULL,
) -> None:
    out = out or sys.stdout
    price = scenario.price if price is None else price
    scope = Scope(scope)
    rows = sens.table(scenario, price=price, scope=scope)
    visible = [row for row in rows if not row.pinned]

    lines = _header(a, scenario)
    lines.append("")
    lines.append(
        f"sensitivity of U* (break-even utilisation) at {money(price, 2)}/GPU-hr, {scope.label} scope"
    )
    lines.extend(
        _table(
            ["driver", "-20%", "base", "+20%", "swing", "elast"],
            [
                [
                    row.driver.label,
                    f"{row.down:.4f}",
                    f"{row.base:.4f}",
                    f"{row.up:.4f}",
                    f"{row.swing:.4f}",
                    "n/a" if row.elasticity is None else f"{row.elasticity:+.2f}",
                ]
                for row in visible
            ],
        )
    )

    pinned = sens.pinned(rows)
    if pinned:
        lines.append("")
        lines.append("pinned at zero, so not testable as a percentage:")
        for row in pinned:
            lines.append(f"  * {row.driver.label} ({row.driver.entry_key}) -- {row.driver.note}")

    top = sens.most_sensitive(rows)
    decision = sens.most_sensitive_decision(rows)
    lines.append("")
    if decision is not None:
        lines.append(
            f"most sensitive decision input: {decision.driver.label}"
            f" ({decision.elasticity:+.2f}). A 20% move either way swings U* from"
            f" {pct(decision.down)} to {pct(decision.up)}."
        )
    if top is not None and top is not decision:
        lines.append(
            f"calendar convention ranks first overall ({top.driver.label}: {pct(top.down)}..{pct(top.up)}),"
            " but nobody negotiates the length of a month."
        )

    print("\n".join(lines), file=out)


# ---------------------------------------------------------------------------
# calc
# ---------------------------------------------------------------------------
def render_calc(scenario: Scenario, out: TextIO | None = None) -> None:
    out = out or sys.stdout
    a = scenario.assumptions
    fp = scenario.model.footprint
    lines = _header(a, scenario)
    lines.append("")
    lines.extend(_footprint_lines(scenario))
    lines.append("")

    rows = []
    for scope in (Scope.FACILITY, Scope.FULL):
        stack = scenario.model.stack(scope)
        u = scenario.model.break_even_utilisation(scenario.price, scope)
        rows.append(
            [
                scope.label,
                money(stack.electricity, 2),
                money(stack.space, 2),
                money(stack.depreciation, 2),
                money(stack.staff, 2),
                money(stack.total, 2),
                f"{pct(u)}" if u <= 1 else "never",
            ]
        )
    lines.extend(
        _table(
            ["scope", "electricity", "space", "depreciation", "staff", "total/month", f"U* at {money(scenario.price, 2)}"],
            rows,
        )
    )

    lines.append("")
    lines.append("$/GPU-hour sold, full TCO")
    rows = [
        [pct(u, 0), money(scenario.model.cost_per_gpu_hour(u, Scope.FULL), 2)] for u in UTILISATIONS
    ]
    lines.extend(_table(["utilisation", "full TCO"], rows))

    lines.append("")
    lines.append("power profile comparison -- the EIA series does the work, not the hardware")
    rows = []
    for profile in ("commercial", "industrial"):
        price = a.number(
            {
                "commercial": "facility.power_price_commercial",
                "industrial": "facility.power_price_industrial",
            }[profile]
        )
        model = scenario.model.with_facility(power_price=price)
        u_full = model.break_even_utilisation(scenario.price, Scope.FULL)
        u_floor = model.break_even_utilisation(scenario.price, Scope.FACILITY)
        marker = " <-" if profile == scenario.power_profile else ""
        rows.append(
            [
                f"{profile} average",
                f"{price * 100:.2f} c/kWh",
                money(model.stack(Scope.FULL).electricity, 2),
                pct(u_floor),
                pct(u_full) + marker,
            ]
        )
    lines.extend(
        _table(
            ["power profile", "EIA Table 5.6.A, U.S. Total, Sep 2026", "electricity/month", "facility U*", f"full U* at {money(scenario.price, 2)}"],
            rows,
        )
    )
    commercial = a.number("facility.power_price_commercial")
    industrial = a.number("facility.power_price_industrial")
    u_com = scenario.model.with_facility(power_price=commercial).break_even_utilisation(scenario.price)
    u_ind = scenario.model.with_facility(power_price=industrial).break_even_utilisation(scenario.price)
    lines.append("")
    lines.append(
        f"  commercial {commercial * 100:.2f} c/kWh -> U* {pct(u_com)}"
        f" | industrial {industrial * 100:.2f} c/kWh -> U* {pct(u_ind)}"
        f" | gap {(u_com - u_ind) * 100:.1f} points"
    )
    lines.append(
        "  a colo tenant sees a blended/commercial tariff; a self-build in an industrial park may not."
        " Post 06 must name the series it quotes."
    )
    print("\n".join(lines), file=out)


# ---------------------------------------------------------------------------
# per-token
# ---------------------------------------------------------------------------
def render_per_token(a: Assumptions, out: TextIO | None = None) -> None:
    out = out or sys.stdout
    lines = _header(a)
    lines.append(_line())
    lines.append("unit wiring: $/1M tokens is not $/1,000 queries")
    lines.append(_line())
    price_per_mtok = a.number("units.output_price_per_mtok")
    rows = []
    for tokens in (200, 500, 1000, 2000, 4000):
        factor = tokens / 1000.0
        rows.append(
            [
                f"{tokens:,}",
                f"${price_per_mtok:.2f}",
                f"${per_query(price_per_mtok, tokens):.6f}",
                f"${per_1000_queries(price_per_mtok, tokens):.4f}",
                f"x{factor:g}" if factor != 1 else "x1",
            ]
        )
    lines.extend(
        _table(
            ["tokens/query", "$/1M tokens", "$/query", "$/1,000 queries", "error if substituted"],
            rows,
        )
    )
    lines.append("")
    lines.append("The two columns coincide at exactly 1,000 tokens/query, which is why the bug")
    lines.append("survives review. At 4,000 tokens/query a model that substitutes one for the")
    lines.append("other understates the API bill by 4x and makes owning look better than it is.")
    lines.append("")
    node_rate = a.number("units.node_hourly_rate_8x_b200")
    for label, key in (
        ("Server limit", "units.throughput_server_limit"),
        ("Interactive limit", "units.throughput_interactive_limit"),
    ):
        throughput = a.number(key)
        lines.append(
            f"8x B200, gpt-oss-120b, {label:<17} {throughput:>7,.0f} tok/s"
            f"  -> ${per_mtok(node_rate, throughput):.2f}/1M output tokens"
            f" (node rate ${node_rate:.2f}/hr)"
        )
    lines.append("")
    lines.append(
        "same trap one level up: a per-GPU rate over whole-node throughput understates by 8x"
        " on an 8-GPU node."
    )
    print("\n".join(lines), file=out)


# ---------------------------------------------------------------------------
# dump
# ---------------------------------------------------------------------------
def render_dump(
    a: Assumptions,
    out: TextIO | None = None,
    as_json: bool = False,
    drift_only: bool = False,
) -> None:
    out = out or sys.stdout
    entries = a.drifted() if drift_only else list(a)
    if as_json:
        payload = {
            "meta": a.meta,
            "entries": [
                {
                    "key": e.key,
                    "value": e.value,
                    "unit": e.unit,
                    "source": e.source,
                    "url": e.url,
                    "date_checked": e.date_checked,
                    "status": e.status,
                    "note": e.note,
                    "derivation": e.derivation,
                    "tolerance": e.tolerance,
                    "history": [
                        {"date": d.date, "value": d.value, "source": d.source, "url": d.url}
                        for d in e.history
                    ],
                }
                for e in entries
            ],
        }
        print(json.dumps(payload, indent=2, sort_keys=False), file=out)
        return

    lines = _header(a)
    lines.append("")
    lines.append(f"{len(entries)} cited assumptions" + (" (drifted only)" if drift_only else ""))
    for entry in entries:
        lines.append("")
        lines.append(f"{entry.key} = {entry.value} {entry.unit}")
        lines.append(f"  status       {entry.status}  (checked {entry.date_checked})")
        lines.append(f"  source       {entry.source}")
        lines.append(f"  url          {entry.url}")
        if entry.derivation:
            lines.append(f"  derivation   {entry.derivation}")
        if entry.note:
            lines.append(f"  note         {entry.note}")
        for d in entry.history:
            marker = "default" if abs(d.value - float(entry.value)) < 1e-9 else "moved  "
            lines.append(f"  drift {marker} {d.date}  {d.value:g}  {d.source}")
    print("\n".join(lines), file=out)


def render_regressions(
    regs: list,
    a: Assumptions,
    out: TextIO | None = None,
    title: str = "regression: recompute what we already published",
    counted: bool = True,
    label: str = "regressions",
) -> bool:
    out = out or sys.stdout
    lines = _header(a)
    lines.append(title)
    lines.append(_line())
    rows = []
    for reg in regs:
        rows.append(
            [
                reg.target,
                f"{reg.published:g}",
                f"{reg.model:.4f}",
                f"{reg.delta:+.4f}",
                f"{reg.tolerance:g}",
                "PASS" if reg.passed else "FAIL",
            ]
        )
    table = _table(
        ["target", "published", "model", "delta", "tol", ""],
        rows,
        aligns=["l", "r", "r", "r", "r", "l"],
    )
    lines.extend(table)
    passed = sum(1 for r in regs if r.passed)
    lines.append("")
    if counted:
        lines.append(f"{passed}/{len(regs)} {label} reproduced from cited inputs.")
    else:
        lines.append(f"{passed}/{len(regs)} supplementary checks reproduced.")
    if passed != len(regs):
        lines.append("")
        lines.append("A miss is a real disagreement, not a rounding error: the delta is printed above.")
        lines.append("Do not adjust a default to make a test pass -- find out whether the model or the")
        lines.append("published number is wrong, and say which.")
    print("\n".join(lines), file=out)
    return passed == len(regs)


def to_string(renderer, *args, **kwargs) -> str:
    buffer = StringIO()
    renderer(*args, out=buffer, **kwargs)
    return buffer.getvalue()
