import csv
import io
import json
import os
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from screener.run import ROOT, main
from screener.selection import apply_review, make_request, screen, select
from screener.strategy import PRESETS, Strategy, load_strategy
from tests.test_score import row


def candidates():
    return [
        row("GROW", "Technology", revenue_growth=.6, earnings_growth=.5,
            fcf_margin=.02, gross_margin=.4, net_cash_margin=-.7),
        row("CASH", "Healthcare", revenue_growth=.08, earnings_growth=.04,
            fcf_margin=.27, gross_margin=.4, net_cash_margin=.5),
        row("THIN", "Energy", fcf_margin=.35, earnings_growth=.15),
    ]


def pick(ticker):
    return {"ticker": ticker, "thesis": "Check cash generation.", "risk": "Sales may slow.",
            "strength_metric": "fcf_margin", "risk_metric": "revenue_growth"}


def answer(packet, *tickers):
    return {"request_id": packet["request_id"], "limitations": "Annual data only.",
            "picks": [pick(ticker) for ticker in tickers]}


class StrategyTests(unittest.TestCase):
    def test_risk_changes_ranking(self):
        self.assertEqual(screen(candidates(), Strategy(risk="conservative"))[0]["ticker"], "CASH")
        self.assertEqual(screen(candidates(), Strategy(risk="aggressive"))[0]["ticker"], "GROW")
        for risk in PRESETS:
            self.assertAlmostEqual(sum(Strategy(risk=risk).factors.values()), 1)

    def test_gate_does_not_distort_percentiles(self):
        baseline = screen(candidates(), Strategy())
        policy = Strategy(exclude_tickers=["GROW"], minimums={"fcf_margin": .27})
        screened = screen(candidates(), policy)
        self.assertEqual([r["score"] for r in baseline], [r["score"] for r in screened])
        packet = make_request(screened, policy, 10)
        self.assertEqual([r["ticker"] for r in packet["candidates"]], ["CASH"])
        self.assertEqual(packet["count"], 1)

    def test_missing_bounds_exclusions_and_inclusions(self):
        strategy = Strategy(minimums={"fcf_yield": 0}, maximums={"revenue_growth": .2},
                            include_sectors=["Energy"], exclude_sectors=["Technology"])
        ranked = screen(candidates(), strategy)
        self.assertFalse(any(r["eligible"] for r in ranked))
        self.assertEqual(len(next(r for r in ranked if r["ticker"] == "GROW")["exclusions"]), 4)
        self.assertIn("FCF yield unavailable", ranked[0]["exclusions"])
        packet = make_request(ranked, strategy, 3)
        with patch("screener.selection.request_review") as api:
            self.assertEqual(select(ranked, packet, "auto")["mode"], "empty")
            api.assert_not_called()

    def test_profile_overrides_and_normalization(self):
        with TemporaryDirectory() as d:
            profile = Path(d) / "profile.json"
            profile.write_text(json.dumps({"risk": "aggressive", "philosophy": "Growth",
                                          "exclude_tickers": [" test ", "TEST"],
                                          "weights": {"revenue_growth": 1, "fcf_margin": 2, "gross_margin": 1}}))
            actual = load_strategy(profile, risk="balanced", philosophy="盈利质量")
            self.assertEqual(actual.risk, "balanced")
            self.assertEqual(actual.philosophy, "盈利质量")
            self.assertEqual(actual.exclude_tickers, ["TEST"])
            self.assertEqual(actual.factors["fcf_margin"], .5)

    def test_malformed_profile_cannot_silently_disable_rules(self):
        with TemporaryDirectory() as d:
            path = Path(d) / "profile.json"
            for data in [
                {"risk": "very"}, {"philosophy": 10}, {"minimum": {}},
                {"minimums": {"fcf_margin": True}}, {"maximums": {"price": 10}},
                {"minimums": {"fcf_margin": .1}, "maximums": {"fcf_margin": .09}},
                {"weights": {"gross_margin": 2}}, {"exclude_tickers": "AAPL"},
                {"weights": {"gross_margin": -1, "fcf_margin": 1, "net_cash_margin": 1}},
                {"weights": {"gross_margin": float("nan")}},
                {"include_sectors": ["Tech"], "exclude_sectors": ["Tech"]},
            ]:
                with self.subTest(data=data), self.assertRaises(ValueError):
                    path.write_text(json.dumps(data))
                    load_strategy(path)


class ReviewTests(unittest.TestCase):
    def setUp(self):
        self.strategy = Strategy(philosophy="偏爱自我融资的公司")
        self.rows = screen(candidates(), self.strategy)
        self.packet = make_request(self.rows, self.strategy, 2)

    def test_one_structured_call_can_reverse_the_rank(self):
        first, second = self.rows[:2]
        reply = answer(self.packet, second["ticker"], first["ticker"])
        body = {"status": "completed", "output": [
            {"type": "reasoning"}, {"type": "message", "content": [
                {"type": "output_text", "text": json.dumps(reply)}]}]}
        with patch.dict(os.environ, {"XAI_API_KEY": "secret", "XAI_MODEL": "test-model"}), \
                patch("screener.selection.urllib.request.urlopen") as call:
            call.return_value = io.BytesIO(json.dumps(body).encode())
            result = select(self.rows, self.packet, "required")
            request = json.loads(call.call_args.args[0].data)
            self.assertFalse(request["store"])
            self.assertEqual(request["text"]["format"]["type"], "json_schema")
            self.assertIn(self.strategy.philosophy, request["input"])
            self.assertEqual(call.call_count, 1)
        self.assertEqual(first["rank"], 1)
        self.assertEqual(second["pick_rank"], 1)
        self.assertEqual(first["pick_rank"], 2)
        self.assertEqual(result["model"], "test-model")

    def test_bad_response_is_atomic(self):
        for bad in [pick("UNKNOWN"), pick("THIN"), pick("CASH"),
                    dict(pick("GROW"), strength_metric="fcf_yield"),
                    dict(pick("GROW"), risk_metric="fcf_margin"),
                    dict(pick("GROW"), risk="  ")]:
            reply = answer(self.packet, "CASH")
            reply["picks"].append(bad)
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                apply_review(self.rows, self.packet, reply)
            self.assertFalse(any(r["pick_rank"] for r in self.rows))

    def test_stale_profile_or_evidence_invalidates_review(self):
        review = answer(self.packet, "CASH")
        for new in (make_request(self.rows, Strategy(), 2), make_request(self.rows, self.strategy, 1)):
            with self.assertRaises(ValueError):
                apply_review(self.rows, new, review)
        self.rows[0]["metrics"]["revenue_growth"] = .1234
        with self.assertRaises(ValueError):
            apply_review(self.rows, make_request(self.rows, self.strategy, 2), review)

    @patch.dict(os.environ, {"XAI_API_KEY": ""})
    def test_no_silent_fallback_for_custom_text_or_required_ai(self):
        with self.assertRaises(ValueError):
            select(self.rows, self.packet, "auto")
        with self.assertRaises(ValueError):
            select(self.rows, make_request(self.rows, Strategy(), 1), "required")

    def test_failed_request_must_not_publish_as_ai(self):
        with patch.dict(os.environ, {"XAI_API_KEY": "secret"}), \
                patch("screener.selection.urllib.request.urlopen", side_effect=OSError("secret")):
            with self.assertRaises(ValueError) as error:
                select(self.rows, self.packet, "auto")
            self.assertNotIn("secret", str(error.exception))
            self.assertFalse(any(r["pick_rank"] for r in self.rows))


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.path = Path(temporary.name)

    def run_cli(self, *args):
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()), \
                patch("urllib.request.urlopen", side_effect=AssertionError("unexpected network")):
            return main(["--demo", "--output", str(self.path), *args])

    def test_saved_examples_and_prefix(self):
        for name, first in [("", "NVDA"), ("defensive", "META"), ("growth", "NVDA")]:
            profile = ["--profile", str(ROOT / "profiles" / (name + ".json"))] if name else []
            self.assertEqual(self.run_cli("--top", "3", *profile), 0)
            result = json.loads((self.path / "ranking.json").read_text())
            self.assertEqual(result["selection"]["mode"], "demo")
            self.assertEqual(len(result["picks"]), 3)
            self.assertEqual(result["picks"][0], first)
            self.assertEqual(sum(bool(r["pick_rank"]) for r in result["stocks"]), 3)
            self.assertTrue(all(r["eligible"] for r in result["stocks"] if r["pick_rank"]))
        for example in ("growth", "defensive"):
            self.assertTrue((self.path / (example + ".html")).exists())

    def test_export_import_and_escaping(self):
        request = self.path / "packet.json"
        review = self.path / "response.json"
        args = ["--philosophy", "avoid personal data 444", "--top", "1"]
        self.assertEqual(self.run_cli(*args, "--request", str(request)), 0)
        packet = json.loads(request.read_text())
        reply = answer(packet, "MSFT")
        reply["picks"][0].update(thesis="<script>unsafe()</script>", risk="=1+1")
        review.write_text(json.dumps(reply))
        self.assertEqual(self.run_cli(*args, "--review", str(review)), 0)
        page = (self.path / "index.html").read_text()
        self.assertNotIn("<script>", page)
        self.assertIn("&lt;script&gt;", page)
        self.assertNotIn("avoid personal data 444", page)
        self.assertIn("Quant #", page)
        with (self.path / "ranking.csv").open() as stream:
            rows = list(csv.DictReader(stream))
        chosen = next(r for r in rows if r["pick_rank"])
        self.assertEqual(chosen["ticker"], "MSFT")
        self.assertEqual(chosen["risk"], "'=1+1")
        self.assertNotEqual(self.run_cli("--risk", "conservative", "--review", str(review)), 0)
        self.assertEqual(page, (self.path / "index.html").read_text())

    def test_legacy_opt_out_and_duplicate_subset(self):
        with patch.dict(os.environ, {"XAI_API_KEY": "unused"}):
            self.assertEqual(self.run_cli("--tickers", "AAPL,AAPL,MSFT", "--no-summary"), 0)
        result = json.loads((self.path / "ranking.json").read_text())
        self.assertEqual(result["selection"]["mode"], "quantitative")
        self.assertEqual(result["universe_size"], 2)
        self.assertNotEqual(self.run_cli("--tickers", "unknown"), 0)

    def test_empty_eligibility_has_no_cards(self):
        profile = self.path / "profile.json"
        profile.write_text('{"minimums":{"fcf_yield":0.02}}')
        self.assertEqual(self.run_cli("--profile", str(profile)), 0)
        page = (self.path / "index.html").read_text()
        self.assertIn("No company passed", page)
        self.assertNotIn('<article class="card"', page)
