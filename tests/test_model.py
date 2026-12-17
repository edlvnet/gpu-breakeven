"""The arithmetic of both scopes, pinned to the published numbers."""

import unittest

from gpu_breakeven.model import (
    NETWORK_STORAGE_UNPRICED,
    FacilityTerms,
    Footprint,
    Model,
    OwnershipTerms,
    Scope,
)
from tests.support import load

A = load()


def default_model() -> Model:
    return Model(
        footprint=Footprint(
            systems=int(A.number("facility.systems")),
            gpus_per_system=int(A.number("facility.gpus_per_system")),
            kw_per_system=A.number("facility.kw_per_system"),
            pue=A.number("facility.pue"),
            hours_per_month=A.number("facility.hours_per_month"),
        ),
        facility=FacilityTerms(
            power_price=A.number("facility.power_price_commercial"),
            rent_per_kw_month=A.number("facility.colo_rent_per_kw_month"),
            redundancy=A.number("facility.redundancy_multiplier"),
        ),
        ownership=OwnershipTerms(
            gpu_capex_per_gpu=A.number("hardware.gpu_capex_per_gpu"),
            refresh_months=A.number("hardware.refresh_months"),
            network_storage_capex_per_gpu=A.number("hardware.network_storage_capex_per_gpu"),
            staff_ftes=A.number("staff.ftes"),
            annual_wage=A.number("staff.annual_wage_median_151244"),
            benefits_share=A.number("staff.benefits_share_of_total_comp"),
        ),
    )


class TestFootprint(unittest.TestCase):
    def test_gpu_count(self):
        self.assertEqual(default_model().footprint.gpus, 24)

    def test_it_load_is_30_6_kw(self):
        self.assertAlmostEqual(default_model().footprint.it_load_kw, 30.6, places=6)

    def test_facility_load_applies_pue(self):
        self.assertAlmostEqual(default_model().footprint.facility_load_kw, 45.9, places=6)

    def test_monthly_energy(self):
        self.assertAlmostEqual(default_model().footprint.kwh_month, 33507.0, places=6)

    def test_gpu_hours_in_month(self):
        self.assertAlmostEqual(default_model().footprint.gpu_hours_month, 17520.0, places=6)

    def test_rejects_zero_systems(self):
        with self.assertRaises(ValueError):
            Footprint(systems=0)

    def test_rejects_zero_pue(self):
        with self.assertRaises(ValueError):
            Footprint(pue=0)

    def test_replace_does_not_mutate(self):
        fp = Footprint()
        changed = fp.replace(systems=4)
        self.assertEqual(fp.systems, 3)
        self.assertEqual(changed.systems, 4)
        self.assertAlmostEqual(changed.it_load_kw, 40.8, places=6)


class TestFacilityScope(unittest.TestCase):
    def setUp(self):
        self.model = default_model()
        self.stack = self.model.stack(Scope.FACILITY)

    def test_electricity_is_4781(self):
        self.assertAlmostEqual(self.stack.electricity, 4781.4489, places=3)

    def test_space_is_6120(self):
        self.assertAlmostEqual(self.stack.space, 6120.0, places=6)

    def test_no_depreciation_in_facility_scope(self):
        self.assertEqual(self.stack.depreciation, 0.0)

    def test_no_staff_in_facility_scope(self):
        self.assertEqual(self.stack.staff, 0.0)

    def test_total_is_10901(self):
        self.assertAlmostEqual(self.stack.total, 10901.4489, places=3)

    def test_low_rent_rung(self):
        stack = self.model.with_facility(rent_per_kw_month=150).stack(Scope.FACILITY)
        self.assertAlmostEqual(stack.total, 9371.4489, places=3)

    def test_high_rent_rung(self):
        stack = self.model.with_facility(rent_per_kw_month=250).stack(Scope.FACILITY)
        self.assertAlmostEqual(stack.total, 12431.4489, places=3)

    def test_cost_per_gpu_hour_at_full_utilisation_low_rung(self):
        model = self.model.with_facility(rent_per_kw_month=150)
        self.assertAlmostEqual(model.cost_per_gpu_hour(1.0, Scope.FACILITY), 0.5349, places=4)

    def test_cost_per_gpu_hour_at_twenty_percent_low_rung(self):
        model = self.model.with_facility(rent_per_kw_month=150)
        self.assertAlmostEqual(model.cost_per_gpu_hour(0.2, Scope.FACILITY), 2.6745, places=4)

    def test_utilisation_floor_at_255_low_rung(self):
        u = self.model.with_facility(rent_per_kw_month=150).break_even_utilisation(2.55, Scope.FACILITY)
        self.assertAlmostEqual(u, 0.2098, places=4)

    def test_utilisation_floor_at_255_high_rung(self):
        u = self.model.with_facility(rent_per_kw_month=250).break_even_utilisation(2.55, Scope.FACILITY)
        self.assertAlmostEqual(u, 0.2783, places=4)

    def test_utilisation_floor_at_199_low_rung(self):
        u = self.model.with_facility(rent_per_kw_month=150).break_even_utilisation(1.99, Scope.FACILITY)
        self.assertAlmostEqual(u, 0.2688, places=4)

    def test_utilisation_floor_at_199_high_rung(self):
        u = self.model.with_facility(rent_per_kw_month=250).break_even_utilisation(1.99, Scope.FACILITY)
        self.assertAlmostEqual(u, 0.3566, places=4)


class TestFullTcoScope(unittest.TestCase):
    def setUp(self):
        self.model = default_model()
        self.stack = self.model.stack(Scope.FULL)

    def test_depreciation_is_24_times_35700_over_48(self):
        self.assertAlmostEqual(self.stack.depreciation, 17850.0, places=6)

    def test_staff_divides_by_one_minus_benefits(self):
        expected = 99130 / 0.7 / 12
        self.assertAlmostEqual(self.stack.staff, expected, places=4)

    def test_staff_is_not_wage_times_1_3(self):
        wrong = 99130 * 1.3 / 12
        self.assertAlmostEqual(self.stack.staff, 11801.19, places=2)
        self.assertAlmostEqual(wrong, 10739.08, places=2)
        # the naive "add 30%" is 9.0% below the correct loaded cost
        self.assertAlmostEqual(1 - wrong / self.stack.staff, 0.090, places=3)

    def test_total_is_40553(self):
        self.assertAlmostEqual(self.stack.total, 40552.6394, places=3)

    def test_shares_sum_to_one(self):
        self.assertAlmostEqual(sum(self.stack.shares().values()), 1.0, places=9)

    def test_depreciation_is_44_percent_of_the_stack(self):
        self.assertAlmostEqual(self.stack.share("depreciation"), 0.440, places=3)

    def test_staff_is_29_percent_of_the_stack(self):
        self.assertAlmostEqual(self.stack.share("staff"), 0.291, places=3)

    def test_electricity_is_about_12_percent(self):
        self.assertAlmostEqual(self.stack.share("electricity"), 0.118, places=3)

    def test_network_storage_is_flagged_unpriced(self):
        self.assertIn(NETWORK_STORAGE_UNPRICED, self.stack.unpriced)
        self.assertEqual(self.stack.network_storage, 0.0)

    def test_gpu_hour_at_100_percent(self):
        self.assertAlmostEqual(self.model.cost_per_gpu_hour(1.0, Scope.FULL), 2.3146, places=4)

    def test_gpu_hour_at_50_percent(self):
        self.assertAlmostEqual(self.model.cost_per_gpu_hour(0.5, Scope.FULL), 4.6293, places=4)

    def test_gpu_hour_at_30_percent(self):
        self.assertAlmostEqual(self.model.cost_per_gpu_hour(0.3, Scope.FULL), 7.7155, places=4)

    def test_gpu_hour_at_20_percent(self):
        self.assertAlmostEqual(self.model.cost_per_gpu_hour(0.2, Scope.FULL), 11.5732, places=4)

    def test_break_even_against_akash_floor(self):
        self.assertAlmostEqual(self.model.break_even_utilisation(2.55, Scope.FULL), 0.9077, places=4)

    def test_break_even_against_median(self):
        self.assertAlmostEqual(self.model.break_even_utilisation(3.72, Scope.FULL), 0.6222, places=4)

    def test_break_even_against_aws(self):
        self.assertAlmostEqual(self.model.break_even_utilisation(6.88, Scope.FULL), 0.3364, places=4)

    def test_break_even_against_runpod_is_impossible(self):
        u = self.model.break_even_utilisation(1.99, Scope.FULL)
        self.assertGreater(u, 1.0)
        self.assertFalse(self.model.breaks_even(1.99, Scope.FULL))

    def test_rejects_impossible_utilisation(self):
        with self.assertRaises(ValueError):
            self.model.cost_per_gpu_hour(0.0, Scope.FULL)

    def test_rejects_non_positive_price(self):
        with self.assertRaises(ValueError):
            self.model.break_even_utilisation(0.0, Scope.FULL)


class TestComparisons(unittest.TestCase):
    def test_aws_multiple(self):
        self.assertAlmostEqual(Model.throughput_multiple(6.88, 2.55), 2.6980, places=4)

    def test_azure_multiple(self):
        self.assertAlmostEqual(Model.throughput_multiple(6.98, 2.55), 2.7373, places=4)

    def test_gcp_multiple(self):
        self.assertAlmostEqual(Model.throughput_multiple(11.06, 2.55), 4.3373, places=4)

    def test_cost_index_against_median(self):
        self.assertAlmostEqual(Model.cost_index(2.55, 3.72), 0.6855, places=4)

    def test_cost_index_rejects_zero_reference(self):
        with self.assertRaises(ValueError):
            Model.cost_index(2.55, 0.0)

    def test_multiple_rejects_zero_baseline(self):
        with self.assertRaises(ValueError):
            Model.throughput_multiple(6.88, 0.0)


class TestTermValidation(unittest.TestCase):
    def test_rejects_benefits_share_of_one(self):
        with self.assertRaises(ValueError):
            OwnershipTerms(benefits_share=1.0)

    def test_rejects_negative_capex(self):
        with self.assertRaises(ValueError):
            OwnershipTerms(gpu_capex_per_gpu=-1)

    def test_rejects_zero_refresh_horizon(self):
        with self.assertRaises(ValueError):
            OwnershipTerms(refresh_months=0)

    def test_rejects_negative_power_price(self):
        with self.assertRaises(ValueError):
            FacilityTerms(power_price=0)

    def test_zero_rent_is_allowed(self):
        self.assertEqual(FacilityTerms(rent_per_kw_month=0).rent_per_kw_month, 0.0)


if __name__ == "__main__":
    unittest.main()
