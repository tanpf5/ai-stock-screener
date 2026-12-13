import csv
import io
import json
import re
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from screener.run import ROOT, main
from screener.selection import apply_review, make_request, screen
from screener.strategy import Strategy
from tests.test_selection import answer, candidates


class LanguageTests(unittest.TestCase):
    def generate(self, target, *options):
        with redirect_stdout(io.StringIO()), patch("urllib.request.urlopen", side_effect=AssertionError):
            self.assertEqual(main(["--demo", "--output", str(target), *options]), 0)
        return json.loads((target / "ranking.json").read_text())

    def test_default_is_english_and_chinese_preserves_rank_and_evidence(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            en = self.generate(root / "english")
            zh = self.generate(root / "chinese", "--lang", "zh")
            self.assertEqual((en["language"], zh["language"]), ("en", "zh"))
            self.assertEqual(en["picks"], zh["picks"])
            for left, right in zip(en["stocks"], zh["stocks"]):
                for key in ("ticker", "rank", "score", "metrics", "weights", "eligible",
                            "pick_rank", "strength_metric", "risk_metric"):
                    self.assertEqual(left[key], right[key])
                if left["pick_rank"]:
                    for field in ("summary", "risk"):
                        self.assertNotRegex(left[field], "[一-鿿]")
                        self.assertRegex(right[field], "[一-鿿]")
            with (root / "chinese" / "ranking.csv").open(encoding="utf-8") as stream:
                top = next(csv.DictReader(stream))
            self.assertEqual(top["ticker"], zh["picks"][0])
            self.assertRegex(top["summary"], "[一-鿿]")

    def test_demo_links_keep_current_strategy_and_language(self):
        with TemporaryDirectory() as directory:
            for lang, other in (("zh", "en"), ("en", "zh")):
                folder = Path(directory) / lang
                self.generate(folder, "--lang", lang, "--top", "3")
                for name in ("index", "defensive", "growth"):
                    main_page = (folder / f"{name}.html").read_text()
                    other_page = (folder / f"{name}.{other}.html").read_text()
                    self.assertIn(f'class="language" href="{name}.{other}.html"', main_page)
                    self.assertIn(f'class="language" href="{name}.html"', other_page)
                    self.assertIn(f'href="defensive.{other}.html"', other_page)
                    self.assertEqual(re.findall(r"<h3>(.*?)</h3>", main_page),
                                     re.findall(r"<h3>(.*?)</h3>", other_page))
                    english, chinese = (main_page, other_page) if lang == "en" else (other_page, main_page)
                    self.assertIn('<html lang="en">', english)
                    self.assertIn('<html lang="zh-CN">', chinese)
                    for text in ("评分明细", "入选理由", "风险与待核实事项", "自由现金流率", "选股方法"):
                        self.assertIn(text, chinese)
                        self.assertNotIn(text, english)
                    self.assertNotIn("Not scored", chinese)
                    self.assertNotRegex(english.replace(">中文</a>", "></a>"), "[一-鿿]")

    def test_chinese_quantitative_filters(self):
        with TemporaryDirectory() as directory:
            folder = Path(directory)
            data = self.generate(folder, "--language", "zh", "--ai", "off", "--profile",
                                 str(ROOT / "profiles/defensive.json"))
            self.assertEqual(data["selection"]["mode"], "quantitative")
            page = (folder / "index.html").read_text()
            for text in ("纯量化选股", "已排除该行业", "缺少净现金 / 营收数据", "未评分"):
                self.assertIn(text, page)
            self.assertNotIn("Excluded sector", page)
            self.assertNotIn('class="language"', page)

    def test_language_controls_prompt_and_invalidates_mismatched_review(self):
        profile = Strategy(philosophy="偏好长期复利")
        rows = screen(candidates(), profile)
        en = make_request(rows, profile, 2)
        zh = make_request(rows, profile, 2, "zh")
        self.assertIn("in English", en["instructions"])
        self.assertIn("in Simplified Chinese", zh["instructions"])
        self.assertEqual(zh["candidates"], en["candidates"])
        with self.assertRaises(ValueError):
            apply_review(rows, zh, answer(en, "CASH"))

    def test_rejects_unknown_language(self):
        with self.assertRaises(SystemExit) as error, redirect_stderr(io.StringIO()):
            main(["--demo", "--lang", "invalid"])
        self.assertEqual(error.exception.code, 2)
