"""End-to-end CLI behaviour: what a reader actually sees."""

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from gpu_breakeven import cli


def run_cli(*args: str) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = cli.main(list(args))
    return code, out.getvalue(), err.getvalue()


class TestReport(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.code, cls.text, cls.err = run_cli("report")

    def test_exits_zero(self):
        self.assertEqual(self.code, 0, self.err)

    def test_prints_both_scopes(self):
        self.assertIn("facility floor", self.text)
        self.assertIn("full TCO", self.text)

    def test_prints_both_break_even_answers(self):
        self.assertIn("24.4%", self.text)
        self.assertIn("90.8%", self.text)

    def test_prints_the_gap_in_one_line(self):
        self.assertIn("+66.4 points", self.text)

    def test_prints_the_cost_stack(self):
        self.assertIn("$4,781.45", self.text)
        self.assertIn("$6,120.00", self.text)
        self.assertIn("$17,850.00", self.text)
        self.assertIn("$11,801.19", self.text)
        self.assertIn("$40,552.64", self.text)

    def test_marks_network_storage_as_unpriced(self):
        self.assertIn("unpriced", self.text)

    def test_prints_the_per_gpu_hour_ladder(self):
        self.assertIn("$2.31", self.text)
        self.assertIn("$4.63", self.text)
        self.assertIn("$7.72", self.text)
        self.assertIn("$11.57", self.text)

    def test_prints_the_rental_ladder_and_never(self):
        self.assertIn("Akash H100 floor", self.text)
        self.assertIn("AWS p5", self.text)
        self.assertIn("never", self.text)

    def test_names_the_assumptions_file(self):
        self.assertIn("assumptions.toml", self.text)


class TestRegress(unittest.TestCase):
    def test_prints_sixteen_of_sixteen(self):
        code, text, err = run_cli("regress")
        self.assertEqual(code, 0, err)
        self.assertIn("16/16 regressions reproduced from cited inputs.", text)

    def test_every_row_says_pass(self):
        _, text, _ = run_cli("regress")
        self.assertEqual(text.count("PASS"), 30)
        self.assertNotIn("FAIL", text)

    def test_counts_this_articles_numbers_too(self):
        _, text, _ = run_cli("regress")
        self.assertIn("14/14 this article's published targets reproduced from cited inputs.", text)
        self.assertIn("regress: 30/30 targets reproduced from cited inputs.", text)

    def test_this_articles_headline_is_in_the_ledger(self):
        _, text, _ = run_cli("regress")
        for target in ("tco.total", "scope2.u_full_255", "scope2.u_facility_255", "tco.gpu_hour_20pct"):
            self.assertIn(target, text)

    def test_all_flag_adds_the_supplementary_block(self):
        code, text, err = run_cli("regress", "--all")
        self.assertEqual(code, 0, err)
        self.assertIn("20/20 supplementary checks reproduced.", text)
        self.assertIn("16/16 regressions", text)


class TestSensitivityCli(unittest.TestCase):
    def test_prints_the_driver_table(self):
        code, text, err = run_cli("sensitivity")
        self.assertEqual(code, 0, err)
        for label in ("Hours per month", "Refresh horizon", "GPU capex", "Staff wage", "PUE"):
            self.assertIn(label, text)

    def test_prints_the_top_elasticity(self):
        _, text, _ = run_cli("sensitivity")
        self.assertIn("-0.88", text)

    def test_names_the_decision_input_separately(self):
        _, text, _ = run_cli("sensitivity")
        self.assertIn("most sensitive decision input: Refresh horizon", text)

    def test_lists_the_pinned_driver(self):
        _, text, _ = run_cli("sensitivity")
        self.assertIn("pinned at zero", text)


class TestCalc(unittest.TestCase):
    def test_industrial_run_compares_both_series(self):
        code, text, err = run_cli("calc", "--power", "industrial")
        self.assertEqual(code, 0, err)
        self.assertIn("87.2%", text)
        self.assertIn("90.8%", text)
        self.assertIn("14.27 c/kWh", text)
        self.assertIn("9.52 c/kWh", text)
        self.assertIn("Table 5.6.A", text)

    def test_industrial_run_names_the_eia_sectors(self):
        _, text, _ = run_cli("calc", "--power", "industrial")
        self.assertIn("commercial average", text)
        self.assertIn("industrial average", text)

    def test_price_override_to_runpod_prints_never(self):
        code, text, err = run_cli("calc", "--price", "1.99")
        self.assertEqual(code, 0, err)
        self.assertIn("never", text)

    def test_rent_override_changes_the_facility_total(self):
        _, text, _ = run_cli("calc", "--rent", "150")
        self.assertIn("$9,371.45", text)

    def test_refresh_override_is_echoed(self):
        _, text, _ = run_cli("calc", "--refresh-months", "36")
        self.assertIn("refresh_months=36", text)


class TestPerToken(unittest.TestCase):
    def test_prints_the_five_shapes(self):
        code, text, err = run_cli("per-token")
        self.assertEqual(code, 0, err)
        for row in ("$0.1220", "$0.3050", "$0.6100", "$1.2200", "$2.4400"):
            self.assertIn(row, text)

    def test_prints_the_error_factor(self):
        _, text, _ = run_cli("per-token")
        self.assertIn("x4", text)
        self.assertIn("x0.2", text)

    def test_prints_the_node_rates(self):
        _, text, _ = run_cli("per-token")
        self.assertIn("$0.17/1M output tokens", text)
        self.assertIn("$1.13/1M output tokens", text)


class TestDump(unittest.TestCase):
    def test_json_is_valid_and_complete(self):
        code, text, err = run_cli("dump", "--json")
        self.assertEqual(code, 0, err)
        payload = json.loads(text)
        self.assertEqual(payload["meta"]["schema"], 1)
        self.assertGreaterEqual(len(payload["entries"]), 60)
        for entry in payload["entries"]:
            for field in ("key", "value", "source", "url", "date_checked", "status"):
                self.assertIn(field, entry)

    def test_drift_only_shows_the_moved_input(self):
        code, text, err = run_cli("dump", "--drift")
        self.assertEqual(code, 0, err)
        self.assertIn("market.h100_on_demand.market_median", text)
        self.assertIn("3.66", text)
        self.assertIn("3.59", text)

    def test_plain_dump_shows_sources(self):
        code, text, err = run_cli("dump")
        self.assertEqual(code, 0, err)
        self.assertIn("https://", text)
        self.assertIn("status", text)


class TestErrors(unittest.TestCase):
    def test_unknown_power_profile_exits_two(self):
        code, _, err = run_cli("calc", "--power", "nuclear")
        self.assertEqual(code, 2)
        self.assertIn("unknown power profile", err)

    def test_missing_assumptions_file_exits_two(self):
        code, _, err = run_cli("report", "--assumptions", "/nonexistent/assumptions.toml")
        self.assertEqual(code, 2)
        self.assertIn("no assumptions file", err)

    def test_uncited_default_exits_two_with_the_key(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "assumptions.toml"
            path.write_text(
                "[meta]\nschema = 1\n\n[thing]\nvalue = 1.0\nunit = 'x'\n"
                "url = 'https://example.com'\ndate_checked = '2026-12-17'\nstatus = 'verified'\n",
                encoding="utf-8",
            )
            code, _, err = run_cli("report", "--assumptions", str(path))
        self.assertEqual(code, 2)
        self.assertIn("missing source", err)

    def test_unknown_command_is_rejected_by_argparse(self):
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            cli.main(["frobnicate"])

    def test_version_exits_zero(self):
        with contextlib.redirect_stdout(io.StringIO()), self.assertRaises(SystemExit):
            cli.main(["--version"])


if __name__ == "__main__":
    unittest.main()
