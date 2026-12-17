#!/usr/bin/env python3
"""Re-fetch the cited prices and report drift. Never edits assumptions.toml.

Usage:
    python3 tools/refresh_sources.py            # report, exit 0 unless a fetch fails
    python3 tools/refresh_sources.py --strict   # exit 1 on any drift, 2 on any fetch failure

For a drifted input the tool prints the exact TOML block to append to the
entry's ``history``. Adopting a new default is a decision, not a refresh: the
published numbers were computed from the old value, so the old value stays
until someone decides otherwise and re-runs the regressions.
"""

from __future__ import annotations

import argparse
import gzip
import json
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from gpu_breakeven.assumptions import Assumptions  # noqa: E402

UA = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/140.0 Safari/537.36",
    "Accept-Language": "en-US,en;q=0.9",
}

AWS_MAP = (
    "https://b0.p.awsstatic.com/pricing/2.0/meteredUnitMaps/ec2/USD/current/"
    "ec2-ondemand-without-sec-sel/US%20East%20(N.%20Virginia)/Linux/index.json"
)
AZURE_FILTER = (
    "armRegionName eq 'eastus' and serviceName eq 'Virtual Machines' "
    "and armSkuName eq 'Standard_NC40ads_H100_v5'"
)
AZURE_URL = "https://prices.azure.com/api/retail/prices?" + urllib.parse.urlencode(
    {"$filter": AZURE_FILTER}
)
AKASH_URL = "https://console-api.akash.network/v1/gpu-prices"
EIA_URL = "https://www.eia.gov/electricity/monthly/epm_table_grapher.php?t=epmt_5_6_a"
BLS_API = "https://api.bls.gov/publicAPI/v1/timeseries/data/"
NVIDIA_URL = "https://docs.nvidia.com/dgx/dgxh100-user-guide/introduction-to-dgxh100.html"
GETDEPLOYING_URL = "https://getdeploying.com/gpus/nvidia-h100"

OES_SERIES = "OEUN000000000000015124413"      # 15-1244, annual median wage
ECEC_TOTAL_SERIES = "CMU2010000000000D"      # private industry, total compensation, $/h
ECEC_WAGE_SERIES = "CMU2020000000000D"       # private industry, wages and salaries, $/h


class FetchError(RuntimeError):
    pass


def fetch(url: str, timeout: float = 60.0) -> bytes:
    request = urllib.request.Request(url, headers=UA)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            body = response.read()
            encoding = (response.headers.get("Content-Encoding") or "").lower()
    except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError) as exc:
        raise FetchError(f"{url}: {exc}") from exc
    if encoding == "gzip" or body[:2] == b"\x1f\x8b":
        body = gzip.decompress(body)
    return body


def fetch_json(url: str) -> dict:
    return json.loads(fetch(url))


def post_json(url: str, payload: dict, timeout: float = 90.0) -> dict:
    request = urllib.request.Request(
        url, data=json.dumps(payload).encode(), headers={**UA, "Content-Type": "application/json"}
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.loads(response.read())
    except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError) as exc:
        raise FetchError(f"{url}: {exc}") from exc


# ---------------------------------------------------------------------------
# one reader per source
# ---------------------------------------------------------------------------
def read_aws() -> tuple[float, str]:
    data = fetch_json(AWS_MAP)
    region = next(iter(data["regions"]))
    region_data = data["regions"][region]
    rows = region_data.get("ec2", region_data)  # shape differs between price-map revisions
    per_gpu = None
    node = None
    for key, value in rows.items():
        if not key.startswith("p5 "):
            continue
        if value.get("Instance Type") == "p5.4xlarge":
            per_gpu = float(value["price"])
        elif value.get("Instance Type") == "p5.48xlarge":
            node = float(value["price"])
    if per_gpu is None:
        raise FetchError("p5.4xlarge not present in the price map")
    published = data.get("manifest", {}).get("hawkFilePublicationDate", "unknown")
    note = f"p5.4xlarge {per_gpu:.4f}; p5.48xlarge {node:.4f}" if node else "p5.4xlarge"
    return per_gpu, f"{note}; map {published}"


def read_azure() -> tuple[float, str]:
    data = fetch_json(AZURE_URL)
    for item in data.get("Items", []):
        if item.get("type") == "Consumption" and item.get("meterName") == "NC40adsH100v5":
            return float(item["retailPrice"]), f"effective {item.get('effectiveStartDate')}"
    raise FetchError("no Consumption row for NC40adsH100v5 in the response")


def read_akash() -> tuple[float, str]:
    data = fetch_json(AKASH_URL)
    for model in data.get("models", []):
        if (
            model.get("vendor") == "nvidia"
            and model.get("model", "").lower() == "h100"
            and "80" in str(model.get("ram"))
        ):
            price = model["price"]
            return (
                float(price["min"]),
                f"min {price['min']}, med {price['med']}, max {price['max']}, "
                f"wavg {price['weightedAverage']}",
            )
    raise FetchError("no H100 80GB row in the Akash response")


def read_eia() -> tuple[float, tuple[float, str]]:
    html = fetch(EIA_URL).decode("utf-8", "replace")
    for row in re.findall(r"<tr[^>]*>(.*?)</tr>", html, flags=re.S | re.I):
        cells = [
            re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", cell)).strip()
            for cell in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", row, flags=re.S | re.I)
        ]
        if cells and cells[0].replace("\xa0", " ") == "U.S. Total":
            commercial = float(cells[3]) / 100.0
            industrial = float(cells[5]) / 100.0
            period = "September 2026" if "September 2026" in html else "current period"
            return commercial, (industrial, f"{period}: commercial {cells[3]}, industrial {cells[5]}")
    raise FetchError("U.S. Total row not found in Table 5.6.A")


def read_bls_wage() -> tuple[float, str]:
    data = post_json(BLS_API, {"seriesid": [OES_SERIES], "startyear": "2024", "endyear": "2026"})
    series = data.get("Results", {}).get("series", [])
    if not series:
        raise FetchError(f"no data for {OES_SERIES}: {data.get('message')}")
    for row in series[0].get("data", []):
        if row.get("year") == "2025":
            return float(row["value"]), f"series {OES_SERIES}, May {row['year']}"
    raise FetchError("May 2025 observation absent from the OES series")


def read_bls_benefits() -> tuple[float, str]:
    data = post_json(
        BLS_API,
        {"seriesid": [ECEC_TOTAL_SERIES, ECEC_WAGE_SERIES], "startyear": "2026", "endyear": "2026"},
    )
    values: dict[str, tuple[str, float]] = {}
    for series in data.get("Results", {}).get("series", []):
        for row in series.get("data", []):
            if row.get("period") == "Q03":
                values[series["seriesID"]] = (row["year"], float(row["value"]))
    if len(values) != 2:
        raise FetchError(f"expected two Q03 observations, got {values}")
    total = values[ECEC_TOTAL_SERIES][1]
    wage = values[ECEC_WAGE_SERIES][1]
    return 1.0 - wage / total, f"Q03 {values[ECEC_TOTAL_SERIES][0]}: total {total}, wages {wage}"


def read_nvidia() -> tuple[float, str]:
    text = re.sub(r"<[^>]+>", " ", fetch(NVIDIA_URL).decode("utf-8", "replace"))
    text = re.sub(r"\s+", " ", text)
    match = re.search(r"(\d+\.\d)\s*kW\s*max", text)
    if match:
        return float(match.group(1)), "DGX H100 guide, power specifications"
    raise FetchError("10.2 kW max not found in the DGX H100 guide")


def read_market_median() -> tuple[float, str]:
    """Best-effort scrape: the page is a live table, not a documented API."""
    text = re.sub(r"<script.*?</script>", " ", fetch(GETDEPLOYING_URL).decode("utf-8", "replace"), flags=re.S)
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"\s+", " ", text.replace("&nbsp;", " "))
    price = re.search(r"\$(\d+\.\d\d)\s*/\s*GPU/hr\s*on-demand", text)
    coverage = re.search(r"Coverage\s+(\d+)\s+providers\s+(\d+)\s+price points", text)
    if not price:
        raise FetchError("median on-demand price not found on the page")
    note = f"{coverage.group(1)} providers, {coverage.group(2)} price points" if coverage else "unparsed"
    return float(price.group(1)), note


@dataclass
class Result:
    key: str
    default: float
    live: float | None
    status: str
    note: str


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--strict", action="store_true", help="exit 1 on drift, 2 on a fetch failure")
    args = parser.parse_args(argv)

    assumptions = Assumptions.load()
    results: list[Result] = []
    failures = 0

    eia_cache: tuple[float, tuple[float, str]] | None = None

    def eia() -> tuple[float, tuple[float, str]]:
        nonlocal eia_cache
        if eia_cache is None:
            eia_cache = read_eia()
        return eia_cache

    readers = [
        ("market.h100_on_demand.aws_p5", read_aws, AWS_MAP),
        ("market.h100_on_demand.azure_nc40ads_h100_v5", read_azure, AZURE_URL),
        ("market.h100_on_demand.akash_floor", read_akash, AKASH_URL),
        ("facility.power_price_commercial", lambda: (eia()[0], eia()[1][1]), EIA_URL),
        ("facility.power_price_industrial", lambda: (eia()[1][0], eia()[1][1]), EIA_URL),
        ("staff.annual_wage_median_151244", read_bls_wage, BLS_API),
        ("staff.benefits_share_of_total_comp", read_bls_benefits, BLS_API),
        ("facility.kw_per_system", read_nvidia, NVIDIA_URL),
        ("market.h100_on_demand.market_median", read_market_median, GETDEPLOYING_URL),
    ]

    print("gpu-breakeven -- live source check")
    print(f"assumptions: {assumptions.path}")
    print("-" * 104)
    header = f"{'input':<48} {'default':>9} {'live':>9}  {'status':<8} note"
    print(header)
    print("-" * 104)

    live_urls: dict[str, str] = {}
    for key, reader, source_url in readers:
        live_urls[key] = source_url
        entry = assumptions.entry(key)
        default = float(entry.value)
        try:
            live, note = reader()
        except FetchError as exc:
            failures += 1
            results.append(Result(key, default, None, "no-fetch", str(exc)[:60]))
            print(f"{key:<48} {default:>9.4f} {'-':>9}  {'no-fetch':<8} {str(exc)[:60]}")
            continue
        # Same number to the precision we publish: within half a percent.
        if abs(live - default) <= max(abs(default) * 0.005, 1e-9):
            status = "match"
        elif key == "market.h100_on_demand.market_median":
            status = "drift"
        else:
            status = "MOVED"
        results.append(Result(key, default, live, status, note))
        print(f"{key:<48} {default:>9.4f} {live:>9.4f}  {status:<8} {note}")

    print("-" * 104)
    matched = sum(1 for r in results if r.status == "match")
    drifted = [r for r in results if r.status in ("drift", "MOVED")]
    print(f"{matched}/{len(results)} match; {len(drifted)} moved; {failures} could not be fetched")

    for result in drifted:
        entry = assumptions.entry(result.key)
        print()
        print(f"drift on {result.key}: default {result.default:g} -> live {result.live:g}")
        print(f"  current source: {entry.source[:100]}")
        print("  the default is NOT updated automatically. To record the drift, append:")
        print()
        print(f"  [[{result.key}.history]]")
        print('  date = "YYYY-MM-DD"')
        print(f"  value = {result.live:g}")
        print('  source = "<how you read it>"')
        print(f'  url = "{live_urls.get(result.key, entry.url)}"')
        print("  and re-run `make regress` before touching the default.")

    if failures:
        print()
        print("A fetch failure means this check did not run -- not that the number is wrong.")
        return 2
    if args.strict and any(r.status != "match" for r in results):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
