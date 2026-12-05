import unittest

from screener.edgar import entity_name, extract_metrics, preferred_name


def _item(fiscal_year, value, filed, *, instant=False, start=None, end=None, fp="FY", form="10-K"):
    item = {
        "fy": fiscal_year,
        "fp": fp,
        "form": form,
        "filed": filed,
        "val": value,
        "end": end or f"{fiscal_year}-12-31",
    }
    if not instant:
        item["start"] = start or f"{fiscal_year}-01-01"
    return item


def _series(values, *, instant=False, extra=None):
    items = [_item(year, value, filed, instant=instant) for year, value, filed in values]
    if extra:
        items.extend(extra)
    return {"units": {"USD": items}}


def _facts(concepts, name="Example Co"):
    return {"entityName": name, "facts": {"us-gaap": concepts}}


class EdgarTests(unittest.TestCase):
    def test_entity_name(self):
        self.assertEqual(entity_name({"entityName": "Apple Inc."}), "Apple Inc.")
        self.assertEqual(entity_name({}), "")

    def test_annual_metrics_ignore_noise(self):
        revenue_noise = [
            _item(2024, 50, "2024-06-01"),
            _item(2024, 5, "2025-03-01", start="2024-12-01", end="2024-12-31"),
            _item(2024, 999999, "2025-02-02", start="2024-10-01", end="2024-12-31", fp="Q4", form="10-Q"),
        ]
        facts = _facts(
            {
                "Revenues": _series([(2023, 10, "2024-02-01"), (2024, 1, "2025-02-01")]),
                "RevenueFromContractWithCustomerExcludingAssessedTax": _series(
                    [(2022, 100, "2023-02-01"), (2023, 110, "2024-02-01"), (2024, 121, "2025-02-01")],
                    extra=revenue_noise,
                ),
                "OperatingIncomeLoss": _series([(2023, 25, "2024-02-01"), (2024, 30, "2025-02-01")]),
                "GrossProfit": _series([(2024, 60.5, "2025-02-01")]),
                "CostOfRevenue": _series([(2024, 10, "2025-02-01")]),
                "NetCashProvidedByUsedInOperatingActivities": _series([(2024, 30, "2025-02-01")]),
                "PaymentsToAcquirePropertyPlantAndEquipment": _series([(2024, 6, "2025-02-01")]),
                "CashAndCashEquivalentsAtCarryingValue": _series(
                    [(2024, 40, "2025-02-01")],
                    instant=True,
                    extra=[_item(2024, 9999, "2025-03-01", start="2024-01-01")],
                ),
                "LongTermDebtNoncurrent": _series([(2024, 20, "2025-02-01")], instant=True),
                "LongTermDebtCurrent": _series([(2024, 5, "2025-02-01")], instant=True),
                "LongTermDebt": _series([(2024, 999, "2025-02-01")], instant=True),
            }
        )
        metrics = extract_metrics(facts)
        self.assertEqual(metrics["fiscal_year"], 2024)
        self.assertEqual(metrics["revenue"], 121)
        self.assertAlmostEqual(metrics["revenue_growth"], 0.1)
        self.assertAlmostEqual(metrics["earnings_growth"], 0.2)
        self.assertEqual(metrics["earnings_basis"], "operating_income")
        self.assertAlmostEqual(metrics["gross_margin"], 0.5)
        self.assertAlmostEqual(metrics["fcf_margin"], 24 / 121)
        self.assertAlmostEqual(metrics["net_cash_margin"], 15 / 121)

    def test_more_recent_revenue_tag_wins(self):
        facts = _facts(
            {
                "Revenues": _series([(2020, 10, "2021-02-01"), (2021, 12, "2022-02-01")]),
                "SalesRevenueNet": _series([(2023, 90, "2024-02-01"), (2024, 110, "2025-02-01")]),
            }
        )
        metrics = extract_metrics(facts)
        self.assertEqual(metrics["revenue"], 110)
        self.assertAlmostEqual(metrics["revenue_growth"], 20 / 90)

    def test_growth_gap_is_dropped(self):
        facts = _facts(
            {
                "Revenues": _series([(2020, 100, "2021-02-01"), (2024, 200, "2025-02-01")]),
                "OperatingIncomeLoss": _series([(2023, 10, "2024-02-01"), (2024, 12, "2025-02-01")]),
            }
        )
        metrics = extract_metrics(facts)
        self.assertIsNone(metrics["revenue_growth"])
        self.assertAlmostEqual(metrics["earnings_growth"], 0.2)

    def test_gross_margin_falls_back_to_cogs(self):
        facts = _facts(
            {
                "Revenues": _series([(2023, 90, "2024-02-01"), (2024, 100, "2025-02-01")]),
                "CostOfRevenue": _series([(2024, 25, "2025-02-01")]),
            }
        )
        self.assertAlmostEqual(extract_metrics(facts)["gross_margin"], 0.75)

    def test_implausible_gross_margin_is_missing(self):
        facts = _facts(
            {
                "Revenues": _series([(2023, 100, "2024-02-01"), (2024, 100, "2025-02-01")]),
                "GrossProfit": _series([(2024, 500, "2025-02-01")]),
            }
        )
        self.assertIsNone(extract_metrics(facts)["gross_margin"])

    def test_earnings_fall_back_to_net_income(self):
        facts = _facts(
            {
                "Revenues": _series([(2023, 100, "2024-02-01"), (2024, 100, "2025-02-01")]),
                "NetIncomeLoss": _series([(2023, 10, "2024-02-01"), (2024, 15, "2025-02-01")]),
            }
        )
        metrics = extract_metrics(facts)
        self.assertEqual(metrics["earnings_basis"], "net_income")
        self.assertAlmostEqual(metrics["earnings_growth"], 0.5)

    def test_negative_capex_is_an_outflow(self):
        facts = _facts(
            {
                "Revenues": _series([(2024, 121, "2025-02-01")]),
                "NetCashProvidedByUsedInOperatingActivities": _series([(2024, 30, "2025-02-01")]),
                "PaymentsToAcquirePropertyPlantAndEquipment": _series([(2024, -6, "2025-02-01")]),
            }
        )
        self.assertAlmostEqual(extract_metrics(facts)["fcf_margin"], 24 / 121)

    def test_retail_fiscal_year_keeps_the_company_label(self):
        # FY2025 ends the following February. Both columns are stamped fy=2025.
        revenue = {
            "units": {
                "USD": [
                    _item(2025, 100, "2026-03-18", start="2024-02-04", end="2025-02-02"),
                    _item(2025, 110, "2026-03-18", start="2025-02-03", end="2026-02-01"),
                ]
            }
        }
        metrics = extract_metrics(_facts({"Revenues": revenue}))
        self.assertEqual(metrics["fiscal_year"], 2025)
        self.assertEqual(metrics["revenue"], 110)
        self.assertAlmostEqual(metrics["revenue_growth"], 0.10)

    def test_prior_year_column_is_kept_when_fy_is_shared(self):
        # One 10-K stamps fy=2025 on both the current year and the comparative.
        revenue = {
            "units": {
                "USD": [
                    _item(2025, 100, "2026-02-01", start="2024-01-01", end="2024-12-31"),
                    _item(2025, 121, "2026-02-01", start="2025-01-01", end="2025-12-31"),
                ]
            }
        }
        metrics = extract_metrics(_facts({"Revenues": revenue}))
        self.assertEqual(metrics["fiscal_year"], 2025)
        self.assertEqual(metrics["revenue"], 121)
        self.assertAlmostEqual(metrics["revenue_growth"], 0.21)

    def test_skipped_year_is_not_year_over_year_growth(self):
        facts = _facts(
            {"Revenues": _series([(2023, 100, "2024-02-01"), (2025, 150, "2026-02-01")])}
        )
        metrics = extract_metrics(facts)
        self.assertEqual(metrics["revenue"], 150)
        self.assertIsNone(metrics["revenue_growth"])

    def test_capex_falls_back_to_productive_assets(self):
        facts = _facts(
            {
                "Revenues": _series([(2025, 100, "2026-02-01")]),
                "NetCashProvidedByUsedInOperatingActivities": _series([(2025, 40, "2026-02-01")]),
                "PaymentsToAcquirePropertyPlantAndEquipment": _series([(2016, 5, "2017-02-01")]),
                "PaymentsToAcquireProductiveAssets": _series([(2025, 10, "2026-02-01")]),
            }
        )
        self.assertAlmostEqual(extract_metrics(facts)["fcf_margin"], 0.30)

    def test_lease_obligations_fill_a_missing_debt_total(self):
        facts = _facts(
            {
                "Revenues": _series([(2025, 100, "2026-02-01")]),
                "CashAndCashEquivalentsAtCarryingValue": _series(
                    [(2025, 10, "2026-02-01")], instant=True
                ),
                "LongTermDebt": _series([(2021, 80, "2022-02-01")], instant=True),
                "LongTermDebtAndCapitalLeaseObligations": _series(
                    [(2025, 60, "2026-02-01")], instant=True
                ),
            }
        )
        self.assertAlmostEqual(extract_metrics(facts)["net_cash_margin"], -0.50)

    def test_newer_noncurrent_debt_is_not_hidden(self):
        facts = _facts(
            {
                "Revenues": _series([(2025, 100, "2026-02-01")]),
                "CashAndCashEquivalentsAtCarryingValue": _series(
                    [(2025, 10, "2026-02-01")], instant=True
                ),
                "LongTermDebtCurrent": _series([(2013, 5, "2014-02-01")], instant=True),
                "LongTermDebt": _series([(2024, 80, "2025-02-01")], instant=True),
                "LongTermDebtNoncurrent": _series([(2025, 40, "2026-02-01")], instant=True),
            }
        )
        self.assertAlmostEqual(extract_metrics(facts)["net_cash_margin"], -0.30)

    def test_stale_net_cash_is_missing(self):
        facts = _facts(
            {
                "Revenues": _series([(2019, 80, "2020-02-01"), (2025, 100, "2026-02-01")]),
                "CashAndCashEquivalentsAtCarryingValue": _series(
                    [(2019, 10, "2020-02-01")], instant=True
                ),
                "LongTermDebt": _series([(2019, 50, "2020-02-01")], instant=True),
            }
        )
        self.assertIsNone(extract_metrics(facts)["net_cash_margin"])

    def test_claims_cost_is_not_a_gross_margin(self):
        facts = _facts(
            {
                "Revenues": _series([(2025, 100, "2026-02-01")]),
                "CostOfGoodsAndServicesSold": _series([(2025, 10, "2026-02-01")]),
                "PolicyholderBenefitsAndClaimsIncurredNet": _series([(2025, 70, "2026-02-01")]),
            }
        )
        self.assertIsNone(extract_metrics(facts)["gross_margin"])

    def test_short_term_investments_are_cash(self):
        facts = _facts(
            {
                "Revenues": _series([(2025, 100, "2026-02-01")]),
                "CashAndCashEquivalentsAtCarryingValue": _series(
                    [(2025, 10, "2026-02-01")], instant=True
                ),
                "MarketableSecuritiesCurrent": _series([(2025, 15, "2026-02-01")], instant=True),
                "LongTermDebt": _series([(2025, 30, "2026-02-01")], instant=True),
            }
        )
        self.assertAlmostEqual(extract_metrics(facts)["net_cash_margin"], -0.05)

    def test_gapped_operating_income_falls_back_to_net_income(self):
        facts = _facts(
            {
                "Revenues": _series([(2025, 100, "2026-02-01")]),
                "OperatingIncomeLoss": _series(
                    [(2023, 10, "2024-02-01"), (2025, 30, "2026-02-01")]
                ),
                "NetIncomeLoss": _series([(2024, 8, "2025-02-01"), (2025, 12, "2026-02-01")]),
            }
        )
        metrics = extract_metrics(facts)
        self.assertEqual(metrics["earnings_basis"], "net_income")
        self.assertAlmostEqual(metrics["earnings_growth"], 0.5)

    def test_preferred_name_rejects_a_different_registrant(self):
        self.assertEqual(
            preferred_name("BofA Finance LLC", "BANK OF AMERICA CORP /DE/"),
            "BANK OF AMERICA CORP /DE/",
        )
        self.assertEqual(
            preferred_name("ELI LILLY AND COMPANY", "ELI LILLY & Co"),
            "ELI LILLY AND COMPANY",
        )


if __name__ == "__main__":
    unittest.main()
