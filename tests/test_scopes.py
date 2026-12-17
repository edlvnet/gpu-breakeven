"""Two scopes over one footprint: the gap is the argument of Post 06."""

import unittest

from gpu_breakeven.model import Scope
from gpu_breakeven.scenario import build
from tests.support import load

A = load()


class TestTwoScopes(unittest.TestCase):
    def setUp(self):
        self.scenario = build(A)
        self.model = self.scenario.model

    def test_facility_floor_total(self):
        self.assertAlmostEqual(self.model.stack(Scope.FACILITY).total, 10901.4489, places=3)

    def test_full_tco_total(self):
        self.assertAlmostEqual(self.model.stack(Scope.FULL).total, 40552.6394, places=3)

    def test_facility_break_even_is_24_4_percent(self):
        self.assertAlmostEqual(self.model.break_even_utilisation(2.55, Scope.FACILITY), 0.2440, places=4)

    def test_full_break_even_is_90_8_percent(self):
        self.assertAlmostEqual(self.model.break_even_utilisation(2.55, Scope.FULL), 0.9077, places=4)

    def test_the_gap_is_66_points(self):
        floor = self.model.break_even_utilisation(2.55, Scope.FACILITY)
        full = self.model.break_even_utilisation(2.55, Scope.FULL)
        self.assertAlmostEqual((full - floor) * 100, 66.4, delta=0.05)

    def test_the_gap_is_exactly_depreciation_plus_staff(self):
        floor = self.model.stack(Scope.FACILITY)
        full = self.model.stack(Scope.FULL)
        gap = full.total - floor.total
        self.assertAlmostEqual(gap, full.depreciation + full.staff, places=6)
        self.assertAlmostEqual(gap, 29651.19, places=2)

    def test_at_one_ninety_nine_full_scope_never_breaks_even(self):
        u = self.model.break_even_utilisation(1.99, Scope.FULL)
        self.assertGreater(u, 1.0)
        self.assertAlmostEqual(u, 1.1632, delta=0.001)
        self.assertFalse(self.model.breaks_even(1.99, Scope.FULL))

    def test_at_one_ninety_nine_the_facility_floor_still_does(self):
        self.assertTrue(self.model.breaks_even(1.99, Scope.FACILITY))
        self.assertAlmostEqual(self.model.break_even_utilisation(1.99, Scope.FACILITY), 0.3127, delta=0.001)


class TestScopesMoveIndependently(unittest.TestCase):
    def setUp(self):
        self.model = build(A).model

    def test_doubling_capex_leaves_the_facility_floor_untouched(self):
        before = self.model.stack(Scope.FACILITY).total
        after = self.model.with_ownership(gpu_capex_per_gpu=71400).stack(Scope.FACILITY).total
        self.assertAlmostEqual(before, after, places=6)

    def test_doubling_capex_moves_the_full_tco(self):
        before = self.model.stack(Scope.FULL).total
        after = self.model.with_ownership(gpu_capex_per_gpu=71400).stack(Scope.FULL).total
        self.assertGreater(after - before, 17000)

    def test_adding_staff_leaves_the_facility_floor_untouched(self):
        before = self.model.stack(Scope.FACILITY).total
        after = self.model.with_ownership(staff_ftes=3).stack(Scope.FACILITY).total
        self.assertAlmostEqual(before, after, places=6)

    def test_adding_staff_moves_the_full_tco(self):
        before = self.model.stack(Scope.FULL).total
        after = self.model.with_ownership(staff_ftes=3).stack(Scope.FULL).total
        self.assertAlmostEqual(after - before, 2 * self.model.ownership.staff_monthly, places=6)

    def test_industrial_power_changes_only_the_electricity_line(self):
        industrial = self.model.with_facility(power_price=0.0952)
        facility = self.model.stack(Scope.FULL)
        cheaper = industrial.stack(Scope.FULL)
        self.assertAlmostEqual(facility.space, cheaper.space, places=6)
        self.assertAlmostEqual(facility.depreciation, cheaper.depreciation, places=6)
        self.assertAlmostEqual(facility.staff, cheaper.staff, places=6)
        self.assertLess(cheaper.electricity, facility.electricity)
        self.assertAlmostEqual(cheaper.electricity, 3189.8664, places=3)

    def test_industrial_full_break_even_is_87_2_percent(self):
        industrial = self.model.with_facility(power_price=0.0952)
        self.assertAlmostEqual(industrial.break_even_utilisation(2.55, Scope.FULL), 0.8721, places=4)

    def test_industrial_is_worth_3_6_points(self):
        commercial = self.model.break_even_utilisation(2.55, Scope.FULL)
        industrial = self.model.with_facility(power_price=0.0952).break_even_utilisation(2.55, Scope.FULL)
        self.assertAlmostEqual((commercial - industrial) * 100, 3.6, delta=0.05)


class TestScenarioOverrides(unittest.TestCase):
    def test_rent_override_is_echoed(self):
        scenario = build(A, rent=150)
        self.assertIn("rent=150", " ".join(scenario.overrides))

    def test_defaults_produce_no_override_lines(self):
        self.assertEqual(build(A).overrides, ())

    def test_power_override_names_the_profile(self):
        scenario = build(A, power="industrial")
        self.assertEqual(scenario.power_profile, "industrial")
        self.assertAlmostEqual(scenario.power_price, 0.0952)

    def test_power_accepts_an_explicit_price(self):
        scenario = build(A, power=0.11)
        self.assertAlmostEqual(scenario.power_price, 0.11)

    def test_unknown_power_profile_is_rejected(self):
        with self.assertRaises(ValueError):
            build(A, power="nuclear")

    def test_systems_override_scales_the_footprint(self):
        scenario = build(A, systems=6)
        self.assertEqual(scenario.model.footprint.gpus, 48)
        self.assertAlmostEqual(scenario.model.footprint.it_load_kw, 61.2, places=6)


if __name__ == "__main__":
    unittest.main()
