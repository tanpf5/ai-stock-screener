import io
import json
import os
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from screener.edgar import extract_metrics, load_cached
from screener.market import add_valuations
from screener.run import main
from tests.test_edgar import _facts, _item, _series


def annual(*values):
    return _series([(year, value, f"{year+1}-02-01") for year, value in enumerate(values, 2020)
                    if value is not None])


def filings():
    return _facts({
        "Revenues": annual(100, 120, 140, 160),
        "OperatingIncomeLoss": annual(10, 30, 50, None),
        "NetIncomeLoss": annual(10, 10, 15, 20),
        "GrossProfit": annual(50, 60, 70, 80),
        "NetCashProvidedByUsedInOperatingActivities": annual(5, 18, 14, 32),
        "PaymentsToAcquirePropertyPlantAndEquipment": annual(2, -6, 7, 8),
    })


def quarter(year, value, start="04-01", end="06-30", filed="08-01"):
    return _item(year, value, f"{year}-{filed}", start=f"{year}-{start}", end=f"{year}-{end}",
                 form="10-Q", fp="Q2")


class FactorTests(unittest.TestCase):
    def test_growth_cash_history_and_stale_operating_profit(self):
        m = extract_metrics(filings())
        self.assertAlmostEqual(m["revenue_cagr_3y"], 1.6 ** (1 / 3) - 1)
        self.assertAlmostEqual(m["fcf_floor_3y"], .05)
        self.assertAlmostEqual(m["fcf_margin"], .15)
        self.assertEqual(m["free_cash_flow"], 24)
        self.assertEqual(m["earnings_basis"], "net_income")
        self.assertAlmostEqual(m["earnings_growth"], 1 / 3)

    def test_incomplete_history_does_not_fill_or_skip_missing_years(self):
        data = filings()
        gaap = data["facts"]["us-gaap"]
        gaap["PaymentsToAcquirePropertyPlantAndEquipment"] = annual(3, 4, None, 8)
        gaap["Revenues"] = annual(None, 120, 140, 160)
        m = extract_metrics(data)
        self.assertIsNone(m["revenue_cagr_3y"])
        self.assertIsNone(m["fcf_floor_3y"])
        self.assertAlmostEqual(m["fcf_margin"], .15)
        gaap["PaymentsToAcquirePropertyPlantAndEquipment"] = annual(3, 4, 6, None)
        self.assertIsNone(extract_metrics(data)["free_cash_flow"])

    def test_comparable_quarters_exclude_ytd_and_prefer_restatement(self):
        data = filings()
        data["facts"]["us-gaap"]["Revenues"]["units"]["USD"].extend([
            quarter(2023, 100), quarter(2024, 115), quarter(2024, 120, filed="08-04"),
            quarter(2024, 500, start="01-01"), quarter(2024, 999, start="01-01", end="09-30"),
        ])
        m = extract_metrics(data)
        self.assertEqual(m["quarter_end"], "2024-06-30")
        self.assertAlmostEqual(m["quarterly_revenue_growth"], .20)
        self.assertEqual(m["revenue"], 160)

    def test_quarters_cannot_cross_tags_or_use_old_periods(self):
        data = filings()
        gaap = data["facts"]["us-gaap"]
        gaap["Revenues"]["units"]["USD"].extend([quarter(2022, 80), quarter(2023, 100)])
        self.assertIsNone(extract_metrics(data)["quarterly_revenue_growth"])
        gaap["SalesRevenueNet"] = {"units": {"USD": [quarter(2024, 110)]}}
        self.assertIsNone(extract_metrics(data)["quarterly_revenue_growth"])

    def test_invalid_market_csv_is_rejected(self):
        with TemporaryDirectory() as d:
            path = Path(d) / "caps.csv"
            for lines in ["A,-12,2025-01-01", "A,nan,2025-01-01", "A,100,2999-01-01",
                          "A,100,2025-01-01\nA,101,2025-01-01",
                          "A,100,2025-01-01\nB,100,2025-01-02", "B,100,2025-01-01"]:
                path.write_text("ticker,market_cap_usd,as_of\n" + lines)
                with self.subTest(lines=lines), self.assertRaises(ValueError):
                    add_valuations([{"ticker": "A", "metrics": {"free_cash_flow": 5}}], path)

    def test_cache_expiration_and_refresh(self):
        with TemporaryDirectory() as d, patch("screener.edgar.fetch_bytes", return_value=b'{"new":1}') as fetch:
            path = Path(d) / "cached.json"
            path.write_text('{"old":1}')
            self.assertEqual(load_cached("test", path, False), {"old": 1})
            fetch.assert_not_called()
            os.utime(path, (1, 1))
            self.assertEqual(load_cached("test", path, False), {"new": 1})
            load_cached("test", path, True)
            self.assertEqual(fetch.call_count, 2)

    def test_end_to_end_custom_universe_and_market_data(self):
        with TemporaryDirectory() as d, redirect_stdout(io.StringIO()), \
                patch("urllib.request.urlopen", side_effect=AssertionError("unexpected network")):
            root = Path(d)
            (root / "facts").mkdir()
            (root / "universe.json").write_text('[{"ticker":"XYZ","sector":"Test"}]')
            (root / "company_tickers.json").write_text('{"0":{"ticker":"XYZ","title":"Example Co","cik_str":1}}')
            (root / "facts/CIK0000000001.json").write_text(json.dumps(filings()))
            (root / "market.csv").write_text("ticker,market_cap_usd,as_of\nXYZ,600,2024-06-30\n")
            (root / "strategy.json").write_text('{"minimums":{"fcf_yield":0.04}}')
            status = main(["--universe", str(root / "universe.json"), "--market-caps", str(root / "market.csv"),
                           "--cache", d, "--output", d, "--profile", str(root / "strategy.json"), "--ai", "off"])
            self.assertEqual(status, 0)
            result = json.loads((root / "ranking.json").read_text())
            self.assertEqual(result["market_date"], "2024-06-30")
            self.assertEqual(result["picks"], ["XYZ"])
            self.assertAlmostEqual(result["stocks"][0]["metrics"]["fcf_yield"], .04)
            self.assertIn("FCF yield", (root / "index.html").read_text())
