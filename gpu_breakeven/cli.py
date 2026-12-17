"""Command line: report, regress, sensitivity, calc, per-token, dump."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Sequence

from . import __version__
from .assumptions import DEFAULT_PATH, AssumptionError, Assumptions
from .model import Scope
from .regressions import run as run_regressions, reported, supplementary
from .report import (
    render_calc,
    render_dump,
    render_per_token,
    render_report,
    render_sensitivity,
)
from .scenario import build


def _add_common(parser: argparse.ArgumentParser, overrides: bool = True) -> None:
    parser.add_argument(
        "--assumptions",
        type=Path,
        default=None,
        help=f"assumptions file (default: {DEFAULT_PATH})",
    )
    if not overrides:
        return
    parser.add_argument("--systems", type=int, default=None, help="number of systems (default 3)")
    parser.add_argument("--rent", type=float, default=None, help="colo rent, USD per kW-month (default 200)")
    parser.add_argument(
        "--power",
        default=None,
        help="power profile: commercial (EIA 14.27 c/kWh), industrial (EIA 9.52 c/kWh) or a $/kWh number",
    )
    parser.add_argument("--price", type=float, default=None, help="rental price to break even against, $/GPU-hr")
    parser.add_argument("--capex", type=float, default=None, help="GPU capex per GPU, USD")
    parser.add_argument("--refresh-months", type=float, default=None, help="depreciation horizon, months")
    parser.add_argument("--ftes", type=float, default=None, help="staff, full-time equivalents")
    parser.add_argument("--redundancy", type=float, default=None, help="provisioned kW per IT kW")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="gpu-breakeven",
        description="On-prem vs cloud GPU break-even. Every input is cited in assumptions.toml.",
        epilog="Exit codes: 0 ok, 1 a published number did not reproduce, 2 bad input.",
    )
    parser.add_argument("--version", action="version", version=f"gpu-breakeven {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    p_report = sub.add_parser("report", help="both scopes side by side, the $/GPU-hour ladder and the crossovers")
    _add_common(p_report)

    p_regress = sub.add_parser("regress", help="recompute the 16 published targets (the acceptance test)")
    _add_common(p_regress, overrides=False)
    p_regress.add_argument("--all", action="store_true", help="also run the extension's supplementary checks")

    p_sens = sub.add_parser("sensitivity", help="which input moves U* most")
    _add_common(p_sens)
    p_sens.add_argument("--scope", choices=[Scope.FACILITY.value, Scope.FULL.value], default=Scope.FULL.value)

    p_calc = sub.add_parser("calc", help="one scenario, both scopes, plus the power-profile comparison")
    _add_common(p_calc)

    p_token = sub.add_parser("per-token", help="the $/M tokens vs $/1,000 queries unit trap")
    _add_common(p_token, overrides=False)

    p_dump = sub.add_parser("dump", help="every assumption with its source, url and date checked")
    _add_common(p_dump, overrides=False)
    p_dump.add_argument("--json", action="store_true", help="machine-readable")
    p_dump.add_argument("--drift", action="store_true", help="only inputs that have moved")
    p_dump.add_argument("--regressions", action="store_true", help="print the 16 targets instead")

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        assumptions = Assumptions.load(args.assumptions)
    except AssumptionError as exc:
        print(f"gpu-breakeven: {exc}", file=sys.stderr)
        return 2

    try:
        if args.command == "regress":
            return run_regressions(assumptions, show_all=args.all)

        if args.command == "dump":
            if getattr(args, "regressions", False):
                from .report import render_regressions

                ok = render_regressions(reported(assumptions), assumptions)
                print("", file=sys.stdout)
                ok = render_regressions(
                    supplementary(assumptions),
                    assumptions,
                    title="supplementary checks",
                    counted=False,
                ) and ok
                return 0 if ok else 1
            render_dump(assumptions, as_json=args.json, drift_only=args.drift)
            return 0

        if args.command == "per-token":
            render_per_token(assumptions)
            return 0

        scenario = build(
            assumptions,
            systems=args.systems,
            rent=args.rent,
            power=args.power,
            redundancy=args.redundancy,
            capex=args.capex,
            refresh_months=args.refresh_months,
            ftes=args.ftes,
            price=args.price,
        )

        if args.command == "report":
            render_report(assumptions, scenario)
        elif args.command == "sensitivity":
            render_sensitivity(assumptions, scenario, scope=Scope(args.scope))
        elif args.command == "calc":
            render_calc(scenario)
        else:  # pragma: no cover - argparse rejects unknown commands
            parser.error(f"unknown command {args.command!r}")
        return 0
    except (AssumptionError, ValueError) as exc:
        print(f"gpu-breakeven: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
