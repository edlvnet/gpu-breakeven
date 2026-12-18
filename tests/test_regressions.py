"""The acceptance test: 16 published targets, then the extension's checks."""

import unittest

from gpu_breakeven.regressions import Regression, reported, run, supplementary, this_article
from tests.support import load

A = load()


class TestPublishedTargets(unittest.TestCase):
    def setUp(self):
        self.regs = reported(A)

    def test_there_are_sixteen(self):
        self.assertEqual(len(self.regs), 16)

    def test_all_sixteen_pass(self):
        failures = [r.target for r in self.regs if not r.passed]
        self.assertEqual(failures, [], f"published numbers did not reproduce: {failures}")

    def test_target_names_are_unique(self):
        names = [r.target for r in self.regs]
        self.assertEqual(len(names), len(set(names)))

    def test_every_delta_is_rounding_not_disagreement(self):
        for reg in self.regs:
            self.assertLessEqual(abs(reg.delta), reg.tolerance, reg.target)

    def test_aws_multiple_is_two_point_seven(self):
        reg = self._find("throughput_multiple_aws")
        self.assertAlmostEqual(reg.published, 2.70)
        self.assertAlmostEqual(reg.model, 2.6980, places=4)

    def test_azure_multiple(self):
        reg = self._find("throughput_multiple_azure")
        self.assertAlmostEqual(reg.model, 2.7373, places=4)

    def test_gcp_multiple(self):
        reg = self._find("throughput_multiple_gcp")
        self.assertAlmostEqual(reg.model, 4.3373, places=4)

    def test_30kw_figures(self):
        self.assertAlmostEqual(self._find("kw.it_load").model, 30.6, places=6)
        self.assertAlmostEqual(self._find("kw.facility_load").model, 45.9, places=6)
        self.assertAlmostEqual(self._find("kw.kwh_month").model, 33507.0, places=6)

    def test_energy_and_rent_totals(self):
        self.assertAlmostEqual(self._find("kw.energy_month").model, 4781.4489, places=3)
        self.assertAlmostEqual(self._find("kw.total_rent150").model, 9371.4489, places=3)
        self.assertAlmostEqual(self._find("kw.total_rent200").model, 10901.4489, places=3)
        self.assertAlmostEqual(self._find("kw.total_rent250").model, 12431.4489, places=3)

    def test_floor_rates(self):
        self.assertAlmostEqual(self._find("kw.floor_rate_100pct").model, 0.5349, places=4)
        self.assertAlmostEqual(self._find("kw.floor_rate_20pct").model, 2.6745, places=4)

    def test_utilisation_floor_bracket_is_21_to_28_percent(self):
        low = self._find("kw.utilisation_floor_low").model
        high = self._find("kw.utilisation_floor_high").model
        self.assertAlmostEqual(low, 0.2098, places=4)
        self.assertAlmostEqual(high, 0.2783, places=4)
        self.assertGreater(high, low)

    def test_utilisation_floor_against_runpod_is_27_to_36(self):
        low = self._find("kw.utilisation_floor_199_low").model
        high = self._find("kw.utilisation_floor_199_high").model
        self.assertAlmostEqual(low, 0.2688, places=4)
        self.assertAlmostEqual(high, 0.3566, places=4)

    def test_regress_returns_zero(self):
        self.assertEqual(run(A, out=_sink()), 0)

    def test_a_corrupted_target_fails_and_returns_one(self):
        broken = A.with_value("published.mult.aws", 3.00)
        regs = reported(broken)
        failed = [r for r in regs if not r.passed]
        self.assertEqual([r.target for r in failed], ["throughput_multiple_aws"])
        self.assertAlmostEqual(failed[0].delta, -0.302, places=3)
        self.assertEqual(run(broken, out=_sink()), 1)

    def test_running_regress_does_not_mutate_a_default(self):
        before = {e.key: e.value for e in A}
        reported(A)
        after = {e.key: e.value for e in A}
        self.assertEqual(before, after)

    def _find(self, target: str) -> Regression:
        for reg in self.regs:
            if reg.target == target:
                return reg
        raise AssertionError(f"no regression named {target}")


class TestThisArticle(unittest.TestCase):
    """``make regress`` must pin this article's numbers, not only the earlier posts."""

    def setUp(self):
        self.regs = this_article(A)

    def test_there_are_fourteen(self):
        self.assertEqual(len(self.regs), 14)

    def test_all_pass(self):
        failures = [r.target for r in self.regs if not r.passed]
        self.assertEqual(failures, [])

    def test_covers_the_headline(self):
        targets = {r.target for r in self.regs}
        for target in ("tco.total", "scope2.u_full_255", "scope2.u_facility_255"):
            self.assertIn(target, targets)

    def test_a_moved_default_fails_the_ledger(self):
        """The drift the article's footnote promises to catch."""
        moved = A.with_value("hardware.refresh_months", 36)
        failed = [r.target for r in this_article(moved) if not r.passed]
        self.assertIn("tco.total", failed)
        self.assertEqual(run(moved, out=_sink()), 1)

    def _find(self, target: str) -> Regression:
        for reg in self.regs:
            if reg.target == target:
                return reg
        raise AssertionError(f"no this-article check named {target}")


class TestSupplementary(unittest.TestCase):
    def setUp(self):
        self.regs = supplementary(A)

    def test_there_are_twenty(self):
        self.assertEqual(len(self.regs), 20)

    def test_all_pass(self):
        failures = [r.target for r in self.regs if not r.passed]
        self.assertEqual(failures, [])

    def test_full_tco_total(self):
        reg = self._find("tco.total")
        self.assertAlmostEqual(reg.model, 40552.6394, places=3)

    def test_depreciation_and_staff(self):
        self.assertAlmostEqual(self._find("tco.depreciation").model, 17850.0, places=6)
        self.assertAlmostEqual(self._find("tco.staff").model, 11801.1905, places=3)

    def test_per_gpu_hour_ladder(self):
        self.assertAlmostEqual(self._find("tco.gpu_hour_100pct").model, 2.3146, places=4)
        self.assertAlmostEqual(self._find("tco.gpu_hour_50pct").model, 4.6293, places=4)
        self.assertAlmostEqual(self._find("tco.gpu_hour_30pct").model, 7.7155, places=4)
        self.assertAlmostEqual(self._find("tco.gpu_hour_20pct").model, 11.5732, places=4)

    def test_two_scopes(self):
        self.assertAlmostEqual(self._find("scope2.u_facility_255").model, 0.2440, places=4)
        self.assertAlmostEqual(self._find("scope2.u_full_255").model, 0.9077, places=4)

    def test_full_scope_ladder(self):
        self.assertAlmostEqual(self._find("scope2.u_full_372").model, 0.6222, places=4)
        self.assertAlmostEqual(self._find("scope2.u_full_688").model, 0.3364, places=4)

    def test_industrial_power_run(self):
        self.assertAlmostEqual(self._find("power.u_full_255_industrial").model, 0.8721, places=4)

    def test_cost_index_column(self):
        self.assertAlmostEqual(self._find("index.akash").model, 0.6855, places=4)
        self.assertAlmostEqual(self._find("index.aws").model, 1.8495, places=4)
        self.assertAlmostEqual(self._find("index.gcp").model, 2.9731, places=4)

    def _find(self, target: str) -> Regression:
        for reg in self.regs:
            if reg.target == target:
                return reg
        raise AssertionError(f"no supplementary check named {target}")


class _sink:
    def write(self, _text: str) -> int:
        return 0

    def flush(self) -> None:
        return None


if __name__ == "__main__":
    unittest.main()
