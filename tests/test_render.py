import unittest

from screener.render import DISCLAIMER, _pretty_name, make_payload, render_csv, render_html
from tests.test_score import row
from screener.score import score_universe


class RenderTests(unittest.TestCase):
    def _payload(self):
        ranked = score_universe(
            [
                row(
                    "LOW",
                    "Technology",
                    revenue_growth=-0.1,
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
        ranked[0]["name"] = "High & Co"
        ranked[0]["summary"] = "<script>alert(1)</script>"
        return make_payload(ranked, "2026-12-05T12:00:00+00:00", 10)

    def test_html_is_static_and_escapes(self):
        page = render_html(self._payload())
        self.assertIn("High &amp; Co", page)
        self.assertIn("HIGH", page)
        self.assertIn(DISCLAIMER, page)
        self.assertIn("Score breakdown", page)
        self.assertIn("https://www.sec.gov/edgar/browse/?CIK=100", page)
        self.assertNotIn("<script", page)
        self.assertIn("&lt;script&gt;", page)
        self.assertIn('class="num neg"', page)
        self.assertNotIn("stylesheet", page)

    def test_csv_header_and_rank(self):
        text = render_csv(self._payload()["stocks"])
        self.assertTrue(text.startswith("rank,ticker"))
        self.assertIn("HIGH", text)
        self.assertIn("LOW", text)

    def test_pretty_name_softens_shouting(self):
        self.assertEqual(_pretty_name("ELI LILLY AND COMPANY"), "Eli Lilly and Company")
        self.assertEqual(_pretty_name("Booking Holdings Inc."), "Booking Holdings Inc.")
        self.assertEqual(_pretty_name("WELLS        FARGO & COMPANY/MN"), "Wells Fargo & Company")
        self.assertEqual(_pretty_name("QUALCOMM INC/DE"), "Qualcomm Inc")
        self.assertEqual(_pretty_name("WALT DISNEY CO/"), "Walt Disney Co")
        self.assertEqual(_pretty_name("HOME DEPOT,\u00a0INC."), "Home Depot, Inc.")

    def test_empty_universe_still_renders(self):
        page = render_html(make_payload([], "2026-12-05T00:00:00+00:00", 10))
        self.assertIn(DISCLAIMER, page)
        self.assertIn("No company had enough annual data", page)


if __name__ == "__main__":
    unittest.main()
