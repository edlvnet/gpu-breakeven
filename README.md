# gpu-breakeven

[![reproduce](https://github.com/edlvnet/gpu-breakeven/actions/workflows/reproduce.yml/badge.svg)](https://github.com/edlvnet/gpu-breakeven/actions/workflows/reproduce.yml)

At what utilisation do 24 owned H100s cost the same per GPU-hour as renting
one? Two answers, same footprint:

| scope | monthly cost | break-even at $2.55/GPU-hr |
|---|---|---|
| facility floor (power + space) | $10,901.45 | **24.4%** |
| full TCO (+ depreciation + staff) | $40,552.64 | **90.8%** |

The 66-point gap is the argument: "power and space are only $0.53 per
GPU-hour" is a true statement about the room that says almost nothing about
the decision. `make report` prints both scopes side by side, one screen wide.

## Quickstart

```
make test          # 220 tests, stdlib only
make regress       # 30/30 published targets reproduced
make report        # both scopes, the $/GPU-hour ladder, the crossovers
make sensitivity   # which input moves the answer most
make calc-power    # commercial 14.27 c/kWh vs industrial 9.52 c/kWh
make refresh       # re-fetch the live sources and report drift (network)
```

No make? The raw commands are the same thing:

```
python3 -m unittest discover -s tests -t .
python3 -m gpu_breakeven regress
python3 -m gpu_breakeven report
```

Python 3.11+ (uses `tomllib`), standard library only. Nothing to install.

## The CLI

| command | what it does |
|---|---|
| `report` | both scopes, cost stack, $/GPU-hour sold at 100/50/30/20%, break-even against the whole rental ladder |
| `regress` | recompute the 16 published targets; exits non-zero on any miss, prints the delta, never adjusts a default |
| `regress --all` | the 16 plus 20 supplementary checks (full TCO, both scopes, industrial power, cost index) |
| `sensitivity` | elasticity of U* to each input at ±20% |
| `calc` | one scenario, both scopes, plus the commercial/industrial power comparison |
| `per-token` | the `$/1M tokens` vs `$/1,000 queries` unit trap, proven in both directions |
| `dump` | every assumption with its source, URL and date checked (`--json`, `--drift`) |

Overridable on the command line: `--systems`, `--rent`, `--power`,
`--redundancy`, `--capex`, `--refresh-months`, `--ftes`, `--price`. Every
override that changes a cited default is echoed in the output.

## The rule this repo enforces

Every default lives in `assumptions.toml` and carries **value, unit, source,
url, date_checked, status**. The loader refuses to return a number from a file
that has an uncited entry, and `tests/test_assumptions.py` fails the build on
one. A bare scalar in the TOML is an error, not a default.

Statuses: `verified` (fetched from the primary source), `published` (a number
this project already put its name on), `cited` (named third party, not
re-fetched), `assumed` (no published rate exists -- needs a written
rationale), `derived` (arithmetic or convention).

`url` is a real URL, or `local:METHODOLOGY.md#anchor` where no published rate
exists and the rationale lives in the methodology.

## Drift is recorded, not adopted

The H100 market median moved during December 2026: **$3.72** (published,
2026-12-08) → **$3.59** (09:52Z) → **$3.66** (17:26Z) on 2026-12-17. The
default stays at $3.72, because that is what the published cost-index column
was computed from; the readings are recorded in the entry's `history` and
`make dump --drift` prints them. `make refresh` re-fetches all nine sources,
prints match/drift and the exact TOML block to append. It never edits the file.

The 2.70x / 2.74x / 4.34x multiples are ratios to the $2.55 Akash floor and do
not depend on the median at all.

## Layout

```
assumptions.toml          64 cited defaults, including the drift history
METHODOLOGY.md            formulas, sensitivity, verification ledger
gpu_breakeven/
  assumptions.py          loader and citation enforcement
  model.py                footprint, cost stacks, both scopes, break-even
  units.py                $/Mtok vs $/1,000 queries, node vs GPU
  scenario.py             cited assumptions -> a runnable scenario
  sensitivity.py          elasticities and the ranking
  regressions.py          the acceptance ledger
  report.py               rendering
  cli.py                  the six commands
tests/                    220 unittest tests, no third-party deps
tools/refresh_sources.py  live re-check with drift reporting
tools/verification_transcript.py  regenerates docs/ from the current tree
LICENSE                   MIT
```

## What this model is not

- It does not model a specific cloud's networking, egress or storage bill:
  network/storage capex ships at 0 and every table prints the line as
  **unpriced**. Treat the 90.8% as a floor on the full-TCO answer.
- It does not price the value of the hardware at the end of its life (no
  residual), or the cost of capital.
- It contains no employer, client or negotiated rate. Every number is either
  published, fetched from a public pricing endpoint, or labelled as an
  assumption.

Local repository only. There is no git remote and no published URL: whether
this ships, and under what name, is the owner's call.

## Licence

MIT (`LICENSE`). Reuse it, but change the inputs before quoting it: every
default is either published, fetched, or labelled an assumption, and none of
them is a measurement of your deployment.
