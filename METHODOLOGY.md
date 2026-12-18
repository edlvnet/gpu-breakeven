# Methodology

What this model computes, why each formula is shaped the way it is, which
inputs were verified by running code and which are citations, and what the
sensitivity says. Every number below is reproducible with `make report`,
`make regress` and `make sensitivity`.

The repo answers one question with two different definitions of "cost":

> At what share of the month must 24 owned H100s be sold before owning costs
> less per GPU-hour than renting one at the published floor?

The answer is **24.4%** on a facility-floor definition and **90.8%** on a
full-TCO definition, for the same footprint. That gap is the argument in
Post 06, and it is one screen wide in `make report`.

---

## The two scopes

Same hardware, same month, same utilisation. Only the definition of cost
changes.

| scope | what it counts | what it answers |
|---|---|---|
| **facility floor** | electricity + colo space | "what does the room cost per GPU-hour" |
| **full TCO** | facility floor + hardware depreciation + staff | "what does *owning* cost per GPU-hour" |

The facility floor is the scope the published *The 30 kW question* article
uses, and reproducing its numbers requires it exactly as written: no
depreciation, no staff, no amortisation.

The full TCO is the scope a buyer actually faces. It is the one that shows why
"power and space are only $0.53 per GPU-hour" is a true statement that answers
the wrong question.

Scope is not a display flag over one model: `Scope.FACILITY` and `Scope.FULL`
return different `CostStack` objects, and the tests assert that a change to
capex or staff moves the full-TCO stack and leaves the facility stack exactly
where it was.

---

## Formulas

Notation: `G` GPUs, `P` kW per system, `S` systems, `U` utilisation,
`h` hours per month, `p` power price ($/kWh), `r` colo rent ($/kW-month),
`k` redundancy multiplier, `C` GPU capex per GPU, `M` refresh horizon in
months, `W` annual wage, `b` benefits share of total compensation, `n` FTEs.

**1. IT load** — nameplate, before the multiplier

```
IT_kW = S x P
```

**2. Facility load** — at the meter

```
facility_kW = IT_kW x PUE
```

**3. Monthly energy**

```
kWh = facility_kW x h
```

**4. Electricity cost**

```
electricity = kWh x p
```

**5. Colo space cost** — billed on provisioned kW, not on the load

```
space = r x IT_kW x k
```

**6. Depreciation** — straight line, no residual

```
depreciation = G x C / M
```

**7. Staff cost** — benefits are a *share of total compensation*, so divide

```
staff_annual  = n x W / (1 - b)
staff_monthly = staff_annual / 12
```

**8. Monthly cost stack**

```
facility_cost = electricity + space
full_cost     = electricity + space + depreciation + network_storage + staff
```

**9. Cost per GPU-hour sold**

```
cost_per_gpu_hour(U) = cost / (G x h x U)
```

**10. Break-even utilisation against a rental price `q`** ($/GPU-hour)

```
U*(q) = cost / (G x h x q)
```

`U*` is a utilisation, so a value above 1.0 means *no* utilisation makes owning
break even at that price. The model returns the number and the reporter prints
"never" rather than a percentage above 100%.

**11. Break-even throughput multiple** — the published ratio

```
multiple = q_offer / q_baseline
```

If one offer costs `P` times more per hour it must serve `P` times the tokens
in the same hour to tie on cost per token. This is why the AWS/Azure/GCP
multiples are ratios to the $2.55 Akash floor and do not depend on the market
median.

**12. Unit wiring** — the trap

```
USD per 1,000 queries = USD per 1M tokens x tokens_per_query / 1000
```

The two units agree at exactly 1,000 tokens/query and nowhere else. At 4,000
tokens/query, reading $/1M tokens as $/1,000 queries understates the API bill
by 4x. The same error one level up — a per-GPU rate divided by whole-node
throughput — understates by the GPU count (8x on an 8-GPU node).

---

## Redundancy

`facility.redundancy_multiplier` scales the **provisioned** kW that the colo
bills, and nothing else:

```
space = r x IT_kW x k
```

Electricity follows measured IT load, not provisioned capacity: an idle
redundant feed does not consume kWh. A 2N build therefore moves `space` and
leaves `electricity` alone, which is why the sensitivity of U* to redundancy
equals the sensitivity to rent (0.15) and not the sum.

The published scenario is `k = 1.0`: no N+1. Raising it to 2.0 adds $6,120 a
month to the same footprint.

## Hours per month

`h = 730`: 365 days x 24 h / 12 months. It is a calendar convention, not an
observation, and it is `status = "derived"` for that reason.

It still ranks first in the sensitivity table (−0.88) because it is a divisor
on the revenue side *and* a multiplier on the energy side, while rent,
depreciation and staff are fixed per month. That is arithmetic, not advice:
nobody negotiates the length of a month. The table prints it, then prints the
most sensitive **decision** input separately so the two are not confused.

## Refresh horizon

`M = 48` months, straight line, no residual value. This is the most sensitive
decision input in the model (−0.44 on U*), ahead of GPU capex (+0.44) and far
ahead of the electricity price (+0.12).

Three years instead of four raises the depreciation line by a third:
$23,800/month instead of $17,850 on 24 GPUs at $35,700. A buyer who is quoted
"$35,700 per GPU" without a refresh horizon has not been quoted a cost.

## Staffing

`n = 1` FTE, `W = $99,130` (BLS OES May 2025, SOC 15-1244, national annual
median), `b = 0.30` (BLS ECEC September 2026, private industry: benefits are
30.0% of total compensation).

The load factor is `1 / (1 - 0.30) = 1.4286`, not `1 + 0.30 = 1.30`. The
difference is 9.0% of the staff line ($10,739 vs $11,801 a month), and it is
the most common error in this arithmetic, because `wage x 1.3` looks right and
is systematically low.

One FTE at 24 GPUs is generous. It is also 29% of the monthly full-TCO stack,
which is why the number is printed in the header of every report rather than
buried in a config file.

## Unpriced inputs

Network and storage capex ships at **0** and every table prints the line as
`0 (unpriced)` rather than folding a guess into another line. No published
per-GPU figure was found for this hardware generation. Spreading an invented
number across the other lines would make the total look more complete and be
less true.

A real number here raises full TCO and raises U* further, so the 90.8% figure
is a **floor on the full-TCO answer**, not a ceiling.

---

## Sensitivity

Definition: for each driver, recompute `U*` at −20% and +20% of that input,
then report the mean of the two one-sided log elasticities

```
e = 1/2 x [ ln(U*/U*0) / ln(1+h)  +  ln(U*0/U*) / ln(1-h) ]      h = 0.20
```

The mean rather than a symmetric percentage difference, because `U*` is not
linear in any of these inputs: the two one-sided elasticities disagree by up to
0.04 for hours per month, and printing both endpoints keeps that visible.

Measured with `make sensitivity` at $2.55/GPU-hour, full-TCO scope, 2026-12-17:

| driver | −20% | base | +20% | swing | elasticity |
|---|---|---|---|---|---|
| Hours per month *(calendar convention)* | 1.1079 | 0.9077 | 0.7743 | 0.3336 | **−0.88** |
| Refresh horizon | 1.0076 | 0.9077 | 0.8411 | 0.1665 | **−0.44** |
| GPU capex | 0.8278 | 0.9077 | 0.9876 | 0.1598 | **+0.44** |
| Staff wage | 0.8549 | 0.9077 | 0.9605 | 0.1057 | +0.29 |
| Colo rent | 0.8803 | 0.9077 | 0.9351 | 0.0548 | +0.15 |
| Redundancy (provisioned kW) | 0.8803 | 0.9077 | 0.9351 | 0.0548 | +0.15 |
| Electricity price | 0.8863 | 0.9077 | 0.9291 | 0.0428 | +0.12 |
| PUE | 0.8863 | 0.9077 | 0.9291 | 0.0428 | +0.12 |
| Network + storage capex | — | — | — | — | pinned at 0 |

**What it says.** The answer is decided by how long you keep the hardware and
what you paid for it. The electricity price — the input every article about
data-centre costs leads with — is the least sensitive of the eight, because
electricity is about 12% of the monthly full-TCO stack.

Power still matters, and the article should say why: **it arrives before the
first customer.** It is the cost that exists at 0% utilisation, so it sets the
floor below which owning cannot compete no matter how busy you are. That is a
statement about the facility-floor scope; it is not a statement about
elasticity.

An earlier build of this model printed −0.45 for the refresh horizon under an
estimator it did not record. The definition above gives −0.44; both round to
the same conclusion and the ranking is unchanged. The difference is recorded
here rather than tuned away.

## The two-scope result

Facility floor $10,901.45/month, full TCO $40,552.64/month, same 24 GPUs,
same month, same $2.55 rental price:

| scope | monthly cost | U* at $2.55 | U* at $1.99 | U* at $6.88 |
|---|---|---|---|---|
| facility floor | $10,901.45 | **24.4%** | 31.3% | 9.0% |
| full TCO | $40,552.64 | **90.8%** | never (116.3%) | 33.6% |

The 66.4-point gap is composed entirely of items that are not in the room:
depreciation $17,850 (44.0% of the monthly stack) and staff $11,801 (29.1%).

At the $1.99 RunPod floor the full-TCO answer is not "a high utilisation", it
is "no utilisation": you would have to sell 116% of the GPU-hours that exist.
That is the honest form of the answer and the model prints it as `never`
rather than as a percentage nobody could reach.

## The industrial-power run

`calc --power industrial` swaps the EIA series and nothing else. Measured
2026-12-17:

| power profile | EIA series (Table 5.6.A, U.S. Total, Sep 2026) | price | electricity/month | full-TCO U* at $2.55 |
|---|---|---|---|---|
| commercial | commercial average | 14.27 ¢/kWh | $4,781.45 | **90.8%** |
| industrial | industrial average | 9.52 ¢/kWh | $3,189.87 | **87.2%** |

4.75 ¢/kWh of tariff is worth **3.6 points of break-even utilisation** and
$1,592 a month on this footprint. It is a real saving and it is not the lever
that decides the answer — refresh horizon and GPU capex are four times larger.

Both runs name their series in the output because they are different published
numbers: the 30 kW article's floor uses the **commercial** average even though
the commission for this model said industrial. Post 06 must say which it
quotes. A colo tenant sees a blended/commercial tariff; a self-build in an
industrial park may see the industrial one.

---

## Verification ledger

Read this as: what was verified **by fetching it**, what was verified by
**running the arithmetic**, and what is a citation. Nothing in the first
column was recalled from memory.

### Verified from the primary source on 2026-12-17

| input | value | source, as read |
|---|---|---|
| AWS p5 on-demand | $6.88/GPU-hr | EC2 price map, us-east-1 Linux: `p5.4xlarge` $6.8800/hr (1 GPU), `p5.48xlarge` $55.0400/hr (8 GPU) — map published 2026-12-17T00:26:33Z |
| Azure NC40ads H100 v5 | $6.98/GPU-hr | Azure Retail Prices API, eastus, Linux Consumption; spot $1.56003, low priority $3.528; effective 2024-03-01 |
| Akash H100 floor | $2.55/GPU-hr | `console-api.akash.network/v1/gpu-prices`: min 2.55, median 2.56, max 3.16, weighted avg 2.73, 56 cards listed / 8 available |
| EIA commercial power | 14.27 ¢/kWh | Electric Power Monthly Table 5.6.A, U.S. Total row, September 2026 (release 2026-11-24): residential 18.17, commercial 14.27, industrial 9.52 |
| EIA industrial power | 9.52 ¢/kWh | same table, same row |
| DGX H100 power | 10.2 kW/system | DGX H100 User Guide, Table 3 Power Specifications: "10.2 kW max" |
| DGX H100 GPU count | 8 per system | same guide |
| BLS median wage | $99,130/yr | OES May 2025, SOC 15-1244, national annual median. Fetched via `api.bls.gov/publicAPI/v1` series `OEUN000000000000015124413` (year 2025 = 99130) because `bls.gov` returns 403 to non-browser clients |
| BLS benefits share | 30.0% of total comp | ECEC September 2026, private industry: total comp $47.39/h (`CMU2010000000000D`) vs wages $33.17/h (`CMU2020000000000D`) → 1 − 33.17/47.39 = 0.3001 |
| The 16 published targets | see `regress` | re-read from the live posts on 2026-12-17: "AWS P5 at $6.88 needs 2.70x", "Azure NC H100 v5 at $6.98 needs 2.74x", "GCP A3 at $11.06 needs 4.34x", "three systems, 24 H100s, 30.6 kW", "46 kW of facility load", "33,507 kWh x $0.1427", "$4,800 a month", "$9,400-$12,400 a month", "$0.53-$0.71 per GPU-hour at perfect utilisation", "$2.67-$3.55 at 20%", "below roughly 21-28% utilisation", "flips between 21% and 36%" |

### Cited, not independently re-fetched

| input | value | why |
|---|---|---|
| GCP A3 | $11.06/GPU-hr | price page is JS-rendered; the Cloud Billing price-list JSON that used to expose the row returned HTTP 404 on 2026-12-17. Region and SKU dependent |
| RunPod community | $1.99/GPU-hr | published range $1.99–$2.89; the marker is a live pricing page, not a machine-readable feed |
| Lambda single-GPU | $4.89/GPU-hr | same |
| H100 capex | $35,700/GPU | server price divided by GPU count; cross-checked against CloudZero's $250k–$320k per 8-GPU server ($31,250–$40,000/GPU) |

### Assumed, with no published rate anywhere

PUE 1.5, colo rent $150/$200/$250 per kW-month, refresh horizon 48 months,
1 FTE, redundancy multiplier 1.0, and network/storage capex 0 (reported as
UNPRICED, never folded into another line). Each carries `status = "assumed"`
plus a note in `assumptions.toml`, and `tests/test_assumptions.py` fails the
build if an assumed entry loses its note.

### Drift log

One input moved. It is recorded, not adopted:

| date | value | reading |
|---|---|---|
| 2026-12-08 | $3.72 | published table, 53 tracked providers (the number the cost-index column was computed from) |
| 2026-12-17 09:52Z | $3.59 | re-check: 67 providers, 496 price points |
| 2026-12-17 17:26Z | $3.66 | re-check: 67 providers, 501 price points |

The default stays at **$3.72** so the published cost-index column remains
reproducible. The 2.70x/2.74x/4.34x multiples are ratios to the $2.55 Akash
floor and are unaffected either way; the index column is not. `make dump
--drift` prints this history from `assumptions.toml`.

The AWS, Azure, Akash, EIA and BLS figures were unchanged from their earlier
reads, so the regression passes are stable rather than lucky.

---

## Reproducing this

```
make test          # unittest, stdlib only
make regress       # 30/30 published targets
make report        # both scopes side by side
make sensitivity   # the table above
make calc-power    # the industrial comparison
make refresh       # re-fetch the live sources, report drift (network)
```

Raw commands, no make required:

```
python3 -m gpu_breakeven report
python3 -m gpu_breakeven regress
python3 -m unittest discover -s tests -t .
```

`regress` exits non-zero on any miss and prints the delta. It never adjusts a
default to make a test pass.

The ledger counts two groups: the 16 targets from *The 30 kW question* and
*Why your inference bill has nothing to do with GPU price*, and the 14 that
this article publishes — the $40,553 full-TCO total, the 90.8% and 24.4%
break-evens, the per-GPU-hour ladder and the industrial-power run. Edit
`hardware.refresh_months` from 48 to 36 and `make regress` fails on
`tco.total` before the headline can move quietly:

```
$ make regress
tco.total                        40553  46502.6394  +5949.6394      1  FAIL
regress: 20/30 targets reproduced from cited inputs.
make: *** [regress] Error 1
```

`docs/verification-<date>.txt` and `docs/regress-<date>.txt` are generated by
`tools/verification_transcript.py`, which runs each command and writes paths
relative to the repository — so the files are identical on any machine.
