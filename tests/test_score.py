import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.score import band_for, estimate_slippage, exit_score


class TestSlippage(unittest.TestCase):
    def test_zero_position_no_slippage(self):
        self.assertEqual(estimate_slippage(0, 100_000), 0.0)

    def test_position_equal_to_quote_side_loses_half(self):
        # reserve 200k -> quote side 100k; selling 100k of value -> 50%
        self.assertAlmostEqual(estimate_slippage(100_000, 200_000), 0.5)

    def test_small_position_small_slippage(self):
        self.assertLess(estimate_slippage(100, 1_000_000), 0.001)

    def test_no_reserve_total_loss(self):
        self.assertEqual(estimate_slippage(100, 0), 1.0)


class TestExitScore(unittest.TestCase):
    def test_deep_clean_pool_is_safe(self):
        s = exit_score(1_000, 2_000_000, 500_000, 2.0, None, None, 5_000)
        self.assertEqual(s.band, "SAFE")
        self.assertGreaterEqual(s.score, 70)

    def test_no_pool_is_zero_trap(self):
        s = exit_score(500, 0)
        self.assertEqual((s.score, s.band), (0, "TRAP"))

    def test_freeze_authority_caps_at_trap(self):
        s = exit_score(100, 5_000_000, 2_000_000, 0.0, None, "FreezeAuth", 9_000)
        self.assertLessEqual(s.score, 39)
        self.assertEqual(s.band, "TRAP")
        self.assertTrue(any("Freeze" in r for r in s.reasons))

    def test_mint_authority_never_safe(self):
        s = exit_score(100, 5_000_000, 2_000_000, 0.0, "MintAuth", None, 9_000)
        self.assertLessEqual(s.score, 69)
        self.assertNotEqual(s.band, "SAFE")

    def test_oversized_position_is_trap(self):
        # $50k position in a $60k pool: slippage = 50/(30+50) = 62.5%
        s = exit_score(50_000, 60_000, 100_000, 5.0, None, None, 1_000)
        self.assertEqual(s.band, "TRAP")
        self.assertGreater(s.slippage_pct, 35)

    def test_thin_dead_new_pool_scores_low(self):
        s = exit_score(1_000, 4_000, 0, -80.0, "MintAuth", None, 0.5)
        self.assertEqual(s.band, "TRAP")

    def test_unknown_authority_not_assumed_safe(self):
        known = exit_score(100, 1_000_000, 200_000, 0.0, None, None, 2_000)
        unknown = exit_score(100, 1_000_000, 200_000, 0.0, None, None, 2_000,
                             authority_known=False)
        self.assertLess(unknown.score, known.score)
        self.assertTrue(any("could not be verified" in r for r in unknown.reasons))

    def test_components_sum_within_caps(self):
        s = exit_score(2_500, 300_000, 90_000, -20.0, None, None, 400)
        self.assertAlmostEqual(sum(s.components.values()), s.score, delta=1.0)
        self.assertEqual(set(s.components),
                         {"depth", "reserve", "volume", "stability", "authority", "age"})

    def test_bands(self):
        self.assertEqual(band_for(70), "SAFE")
        self.assertEqual(band_for(69), "WATCH")
        self.assertEqual(band_for(40), "WATCH")
        self.assertEqual(band_for(39), "TRAP")

    def test_proceeds_consistent_with_slippage(self):
        s = exit_score(10_000, 200_000, 50_000, 0.0, None, None, 100)
        self.assertAlmostEqual(
            s.est_proceeds_usd, 10_000 * (1 - s.slippage_pct / 100), places=1)


if __name__ == "__main__":
    unittest.main()
