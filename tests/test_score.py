import unittest
from collections import Counter
from pathlib import Path

from screener.run import load_universe
from screener.score import SECTOR_MIN, WEIGHTS, composite, percentile_ranks, score_universe


def row(ticker, sector, **metrics):
    base = {key: None for key in WEIGHTS}
    base.update({"fiscal_year": 2024, "revenue": 100.0, "earnings_basis": "operating_income"})
    base.update(metrics)
    return {
        "ticker": ticker,
        "name": ticker,
        "sector": sector,
        "cik": 100,
        "error": None,
        "metrics": base,
        "summary": None,
    }


class ScoreTests(unittest.TestCase):
    def test_weights_sum_to_one(self):
        self.assertAlmostEqual(sum(WEIGHTS.values()), 1.0)

    def test_percentiles_average_ties(self):
        ranks = percentile_ranks([10, 20, 20, 40])
        self.assertAlmostEqual(ranks[0], 12.5)
        self.assertAlmostEqual(ranks[1], 50.0)
        self.assertAlmostEqual(ranks[2], 50.0)
        self.assertAlmostEqual(ranks[3], 87.5)
        self.assertIsNone(percentile_ranks([None, 1])[0])

    def test_renormalize_drops_missing_metrics(self):
        score, weights = composite(
            {
                "revenue_growth": 80.0,
                "earnings_growth": 60.0,
                "gross_margin": None,
                "fcf_margin": 40.0,
                "net_cash_margin": None,
            }
        )
        self.assertAlmostEqual(weights["revenue_growth"], 0.25 / 0.70)
        self.assertAlmostEqual(weights["earnings_growth"], 0.25 / 0.70)
        self.assertAlmostEqual(weights["fcf_margin"], 0.20 / 0.70)
        self.assertAlmostEqual(score, (0.25 * 80 + 0.25 * 60 + 0.20 * 40) / 0.70)

    def test_one_metric_is_not_enough(self):
        score, weights = composite(
            {
                "revenue_growth": 80.0,
                "earnings_growth": None,
                "gross_margin": None,
                "fcf_margin": None,
                "net_cash_margin": None,
            }
        )
        self.assertIsNone(score)
        self.assertEqual(weights, {})
        score, weights = composite(
            {
                "revenue_growth": 80.0,
                "earnings_growth": 60.0,
                "gross_margin": None,
                "fcf_margin": None,
                "net_cash_margin": None,
            }
        )
        self.assertIsNone(score)

    def test_higher_fundamentals_rank_first(self):
        ranked = score_universe(
            [
                row(
                    "LOW",
                    "Technology",
                    revenue_growth=0.0,
                    earnings_growth=0.0,
                    gross_margin=0.1,
                    fcf_margin=0.0,
                    net_cash_margin=-0.2,
                ),
                row(
                    "HIGH",
                    "Technology",
                    revenue_growth=0.5,
                    earnings_growth=0.5,
                    gross_margin=0.8,
                    fcf_margin=0.3,
                    net_cash_margin=0.4,
                ),
            ]
        )
        self.assertEqual(ranked[0]["ticker"], "HIGH")
        self.assertEqual(ranked[0]["rank"], 1)
        self.assertGreater(ranked[0]["score"], ranked[1]["score"])

    def test_sector_blend_lifts_a_sector_leader(self):
        rows = [
            row("T1", "Technology", revenue_growth=1, gross_margin=0.5, fcf_margin=0.1),
            row("T2", "Technology", revenue_growth=2, gross_margin=0.5, fcf_margin=0.1),
            row("T3", "Technology", revenue_growth=3, gross_margin=0.5, fcf_margin=0.1),
            row("T4", "Technology", revenue_growth=100, gross_margin=0.5, fcf_margin=0.1),
            row("E1", "Energy", revenue_growth=200, gross_margin=0.5, fcf_margin=0.1),
            row("E2", "Energy", revenue_growth=300, gross_margin=0.5, fcf_margin=0.1),
            row("E3", "Energy", revenue_growth=400, gross_margin=0.5, fcf_margin=0.1),
            row("E4", "Energy", revenue_growth=500, gross_margin=0.5, fcf_margin=0.1),
        ]
        ranked = {item["ticker"]: item for item in score_universe(rows)}
        # Universe percentile of 100 is 43.75; sector percentile is 87.5.
        self.assertAlmostEqual(ranked["T4"]["percentiles"]["revenue_growth"], 65.625)
        self.assertTrue(ranked["T4"]["sector_relative"])

    def test_small_sector_uses_the_universe_only(self):
        ranked = score_universe(
            [
                row("A", "Technology", revenue_growth=1, gross_margin=0.2),
                row("B", "Technology", revenue_growth=2, gross_margin=0.2),
                row("C", "Technology", revenue_growth=3, gross_margin=0.2),
            ]
        )
        self.assertLess(len({item["sector"] for item in ranked}), SECTOR_MIN)
        self.assertFalse(ranked[0]["sector_relative"])
        top = next(item for item in ranked if item["ticker"] == "C")
        self.assertAlmostEqual(top["percentiles"]["revenue_growth"], 100 * 2.5 / 3)

    def test_universe_file_shape(self):
        universe = load_universe(Path(__file__).resolve().parents[1] / "data" / "universe.json")
        self.assertGreaterEqual(len(universe), 50)
        self.assertLessEqual(len(universe), 100)
        self.assertEqual(len(universe), len({item["ticker"] for item in universe}))
        for sector, count in Counter(item["sector"] for item in universe).items():
            self.assertGreaterEqual(count, SECTOR_MIN, sector)


if __name__ == "__main__":
    unittest.main()
