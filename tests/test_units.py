"""The unit-wiring trap: $/1M tokens is not $/1,000 queries.

Both directions are asserted. A test that only checks the 1,000-token shape
passes on the buggy implementation, because that is the shape where the two
units coincide.
"""

import unittest

from gpu_breakeven import units


class TestPerThousandQueries(unittest.TestCase):
    PRICE = 0.61

    def test_200_tokens_per_query(self):
        self.assertAlmostEqual(units.per_1000_queries(self.PRICE, 200), 0.122, places=6)

    def test_500_tokens_per_query(self):
        self.assertAlmostEqual(units.per_1000_queries(self.PRICE, 500), 0.305, places=6)

    def test_1000_tokens_per_query_matches_per_mtok(self):
        self.assertAlmostEqual(units.per_1000_queries(self.PRICE, 1000), 0.61, places=6)

    def test_2000_tokens_per_query(self):
        self.assertAlmostEqual(units.per_1000_queries(self.PRICE, 2000), 1.22, places=6)

    def test_4000_tokens_per_query(self):
        self.assertAlmostEqual(units.per_1000_queries(self.PRICE, 4000), 2.44, places=6)

    def test_coincidence_is_exactly_one_thousand(self):
        self.assertEqual(units.COINCIDENCE_TOKENS_PER_QUERY, 1000.0)

    def test_substitution_error_is_one_at_the_coincidence(self):
        self.assertAlmostEqual(units.substitution_error_factor(1000), 1.0)

    def test_substitution_understates_by_four_at_4000(self):
        self.assertAlmostEqual(units.substitution_error_factor(4000), 4.0)
        naive = self.PRICE  # reading $/Mtok as $/1,000 queries
        real = units.per_1000_queries(self.PRICE, 4000)
        self.assertAlmostEqual(real / naive, 4.0, places=6)

    def test_per_query_is_a_thousandth_of_per_1000(self):
        self.assertAlmostEqual(
            units.per_query(self.PRICE, 2000), units.per_1000_queries(self.PRICE, 2000) / 1000
        )

    def test_rejects_zero_tokens_per_query(self):
        with self.assertRaises(ValueError):
            units.per_1000_queries(self.PRICE, 0)


class TestNodeVsGpuWiring(unittest.TestCase):
    NODE_RATE = 53.52
    SERVER_THROUGHPUT = 87444.0
    INTERACTIVE_THROUGHPUT = 13155.0

    def test_server_limit_per_mtok(self):
        self.assertAlmostEqual(units.per_mtok(self.NODE_RATE, self.SERVER_THROUGHPUT), 0.17, places=2)

    def test_interactive_limit_per_mtok(self):
        self.assertAlmostEqual(units.per_mtok(self.NODE_RATE, self.INTERACTIVE_THROUGHPUT), 1.13, places=2)

    def test_node_rate_over_gpu_count_is_per_gpu(self):
        self.assertAlmostEqual(units.per_gpu_hourly_rate(self.NODE_RATE, 8), 6.69, places=4)

    def test_per_gpu_rate_over_node_throughput_understates_by_eight(self):
        per_gpu = units.per_gpu_hourly_rate(self.NODE_RATE, 8)
        wrong = units.per_mtok(per_gpu, self.SERVER_THROUGHPUT)
        right = units.per_mtok(self.NODE_RATE, self.SERVER_THROUGHPUT)
        self.assertAlmostEqual(right / wrong, 8.0, places=6)
        self.assertAlmostEqual(wrong, 0.0213, places=3)

    def test_rejects_zero_throughput(self):
        with self.assertRaises(ValueError):
            units.per_mtok(self.NODE_RATE, 0)


class TestConventions(unittest.TestCase):
    def test_hours_per_month_is_730(self):
        self.assertAlmostEqual(units.hours_per_month(), 730.0)

    def test_hours_per_month_from_365_by_24(self):
        self.assertAlmostEqual(units.hours_per_month(365, 12), 730.0)

    def test_money_formatting(self):
        self.assertEqual(units.money(40552.6394), "$40,553")
        self.assertEqual(units.money(40552.6394, 2), "$40,552.64")

    def test_pct_formatting(self):
        self.assertEqual(units.pct(0.9077), "90.8%")
        self.assertEqual(units.pct(0.9077, 0), "91%")


if __name__ == "__main__":
    unittest.main()
