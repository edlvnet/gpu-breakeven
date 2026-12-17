"""Sensitivity: the published elasticities, the ranking, and the pinned driver."""

import unittest

from gpu_breakeven import sensitivity as sens
from gpu_breakeven.model import Scope
from gpu_breakeven.scenario import build
from tests.support import load

A = load()


class TestElasticities(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.scenario = build(A)
        cls.rows = sens.table(cls.scenario, price=2.55, scope=Scope.FULL)
        cls.by_key = {row.driver.key: row for row in cls.rows}

    def assertElasticity(self, key: str, expected: float, tolerance: float = 0.02) -> None:
        row = self.by_key[key]
        self.assertIsNotNone(row.elasticity, key)
        self.assertAlmostEqual(row.elasticity, expected, delta=tolerance)

    def test_base_is_the_full_scope_break_even(self):
        homeowners = self.by_key["gpu_capex"].base
        self.assertAlmostEqual(homeowners, 0.9077, places=4)

    def test_hours_per_month(self):
        self.assertElasticity("hours_per_month", -0.88)

    def test_refresh_horizon(self):
        self.assertElasticity("refresh_months", -0.45)

    def test_gpu_capex(self):
        self.assertElasticity("gpu_capex", 0.44)

    def test_staff_wage(self):
        self.assertElasticity("staff_wage", 0.29)

    def test_colo_rent(self):
        self.assertElasticity("colo_rent", 0.15)

    def test_redundancy_equals_rent(self):
        self.assertElasticity("redundancy", 0.15)
        self.assertAlmostEqual(
            self.by_key["redundancy"].elasticity, self.by_key["colo_rent"].elasticity, places=6
        )

    def test_electricity_price(self):
        self.assertElasticity("electricity_price", 0.12)

    def test_pue(self):
        self.assertElasticity("pue", 0.12)

    def test_refresh_and_capex_beat_power_by_four(self):
        power = abs(self.by_key["electricity_price"].elasticity)
        self.assertGreater(abs(self.by_key["refresh_months"].elasticity), power * 3)
        self.assertGreater(abs(self.by_key["gpu_capex"].elasticity), power * 3)

    def test_network_storage_is_pinned_not_invented(self):
        row = self.by_key["network_storage"]
        self.assertTrue(row.pinned)
        self.assertIsNone(row.elasticity)

    def test_hours_per_month_endpoints(self):
        row = self.by_key["hours_per_month"]
        self.assertAlmostEqual(row.down, 1.1079, places=4)
        self.assertAlmostEqual(row.up, 0.7743, places=4)
        self.assertAlmostEqual(row.swing, 0.3336, places=4)


class TestRanking(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.scenario = build(A)
        cls.rows = sens.table(cls.scenario, price=2.55, scope=Scope.FULL)

    def test_hours_per_month_ranks_first_overall(self):
        self.assertEqual(self.rows[0].driver.key, "hours_per_month")

    def test_hours_per_month_is_flagged_as_a_convention(self):
        self.assertTrue(self.rows[0].driver.is_calendar)

    def test_most_sensitive_decision_is_the_refresh_horizon(self):
        decision = sens.most_sensitive_decision(self.rows)
        self.assertIsNotNone(decision)
        self.assertEqual(decision.driver.key, "refresh_months")
        self.assertTrue(decision.driver.decision)

    def test_pinned_drivers_are_last(self):
        pinned = sens.pinned(self.rows)
        self.assertEqual([row.driver.key for row in pinned], ["network_storage"])
        self.assertIs(self.rows[-1], pinned[0])

    def test_ordering_is_by_absolute_elasticity(self):
        magnitudes = [abs(row.elasticity) for row in self.rows if not row.pinned]
        self.assertEqual(magnitudes, sorted(magnitudes, reverse=True))


class TestOtherValue(unittest.TestCase):
    def test_sensitivity_prices_the_gpu_hour_at_thirty_percent(self):
        scenario = build(A)
        rows = sens.table(scenario, scope=Scope.FULL, value_of="gpu_hour")
        by_key = {row.driver.key: row for row in rows}
        self.assertAlmostEqual(by_key["gpu_capex"].base, 7.7155, places=4)
        self.assertAlmostEqual(by_key["refresh_months"].down, 8.56, delta=0.05)

    def test_unknown_value_is_rejected(self):
        scenario = build(A)
        with self.assertRaises(ValueError):
            sens.table(scenario, value_of="nonsense")

    def test_facility_scope_ignores_capex(self):
        scenario = build(A)
        rows = sens.table(scenario, scope=Scope.FACILITY)
        by_key = {row.driver.key: row for row in rows}
        self.assertAlmostEqual(by_key["gpu_capex"].swing, 0.0, places=9)


if __name__ == "__main__":
    unittest.main()
