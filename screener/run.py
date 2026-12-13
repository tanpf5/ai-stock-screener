"""CLI for screening, AI review and local reports."""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

from screener.edgar import (
    empty_metrics,
    entity_name,
    extract_metrics,
    load_company_facts,
    load_ticker_table,
    preferred_name,
)
from screener.i18n import LANGUAGES, translate
from screener.market import add_valuations
from screener.render import make_payload, render_html, write_outputs
from screener.selection import make_request, screen, select
from screener.strategy import PRESETS, Strategy, load_strategy

ROOT = Path(__file__).resolve().parent.parent


def load_universe(path: Path | None = None) -> list[dict]:
    source = path or (ROOT / "data" / "universe.json")
    rows = json.loads(source.read_text(encoding="utf-8"))
    if not isinstance(rows, list) or not all(
        isinstance(r, dict) and all(isinstance(r.get(k), str) and r[k].strip()
                                    for k in ("ticker", "sector")) for r in rows
    ):
        raise ValueError("Universe must be an array of ticker and sector objects")
    seen: set[str] = set()
    universe = []
    for row in rows:
        ticker = str(row["ticker"]).upper().strip()
        if ticker in seen:
            raise ValueError(f"Duplicate ticker in universe: {ticker}")
        seen.add(ticker)
        universe.append({"ticker": ticker, "sector": row["sector"].strip()})
    return universe


def _error_row(item: dict, message: str, cik: int | None = None) -> dict:
    return {
        "ticker": item["ticker"],
        "name": item["ticker"],
        "sector": item["sector"],
        "cik": cik,
        "error": " ".join(message.split())[:200],
        "metrics": empty_metrics(),
        "summary": None,
    }


def collect(universe: list[dict], tickers: dict[str, tuple[int, str]], cache: Path, refresh: bool) -> list[dict]:
    rows = []
    total = len(universe)
    for index, item in enumerate(universe, start=1):
        ticker = item["ticker"]
        info = tickers.get(ticker)
        if info is None:
            print(f"[{index:>2}/{total}] {ticker:<5} not in SEC ticker list", flush=True)
            rows.append(_error_row(item, "not in SEC ticker list"))
            continue
        cik, title = info
        try:
            facts = load_company_facts(cik, cache, refresh)
            metrics = extract_metrics(facts)
        except (OSError, RuntimeError, ValueError, KeyError, TypeError, OverflowError) as exc:
            message = " ".join(str(exc).split())[:200]
            print(f"[{index:>2}/{total}] {ticker:<5} {message}", flush=True)
            rows.append(_error_row(item, message, cik))
            continue
        fiscal_year = metrics.get("fiscal_year") or "----"
        print(f"[{index:>2}/{total}] {ticker:<5} FY{fiscal_year}", flush=True)
        rows.append(
            {
                "ticker": ticker,
                "name": preferred_name(entity_name(facts), title) or ticker,
                "sector": item["sector"],
                "cik": cik,
                "error": None,
                "metrics": metrics,
                "summary": None,
            }
        )
    return rows


def _parse(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Select stocks using SEC fundamentals and an investor profile.")
    parser.add_argument("--lang", "--language", choices=LANGUAGES, default="en",
                        help="Report and AI review language: en (default) or zh (Simplified Chinese)")
    parser.add_argument("--demo", action="store_true", help="Use the bundled annual snapshot without SEC downloads")
    parser.add_argument("--output", type=Path, default=Path("reports/latest"), help="Output folder")
    parser.add_argument("--cache", type=Path, default=Path("cache"), help="SEC download cache")
    parser.add_argument("--refresh", action="store_true", help="Ignore the 24-hour SEC cache")
    parser.add_argument("--universe", type=Path, help="Custom ticker/sector JSON list")
    parser.add_argument("--tickers", help="Comma-separated subset to score")
    parser.add_argument("--market-caps", type=Path, help="CSV of ticker,market_cap_usd,as_of for FCF yield")
    parser.add_argument("--top", type=int, default=10, help="Maximum number of picks")
    parser.add_argument("--profile", type=Path, help="JSON strategy profile")
    parser.add_argument("--risk", choices=PRESETS, help="Override profile risk")
    parser.add_argument("--philosophy", help="Free-form investment philosophy for AI comparison")
    ai = parser.add_mutually_exclusive_group()
    ai.add_argument("--ai", choices=("auto", "off", "required"), default="auto",
                    help="Auto uses XAI_API_KEY when set, required forces a new AI review")
    ai.add_argument("--no-summary", action="store_const", dest="ai", const="off",
                    help="Alias for --ai off")
    ai.add_argument("--request", type=Path, help="Export a self-contained AI request and stop")
    ai.add_argument("--review", type=Path, help="Import a completed AI review from JSON")
    return parser.parse_args(argv)


def _inputs(args: argparse.Namespace) -> tuple[list[dict], str | None]:
    if args.top < 1:
        raise ValueError("--top must be at least 1")
    if args.demo and (args.refresh or args.universe or args.market_caps):
        raise ValueError("Demo has fixed source data. Omit --refresh, --universe and --market-caps.")
    if args.demo:
        demo = json.loads((ROOT / "data/demo.json").read_text(encoding="utf-8"))
        universe = demo["rows"]
    else:
        universe = load_universe(args.universe)
    if args.tickers is not None:
        wanted = {part.strip().upper() for part in args.tickers.split(",") if part.strip()}
        missing = wanted - {row["ticker"] for row in universe}
        if missing:
            raise ValueError("Not in universe: " + ", ".join(sorted(missing)))
        universe = [row for row in universe if row["ticker"] in wanted]
    if not universe:
        raise ValueError("Universe is empty.")
    if args.demo:
        return universe, demo["as_of"]
    if args.lang == "zh":
        print(f"共 {len(universe)} 家公司，缓存目录为 {args.cache}")
    else:
        print(f"{len(universe)} companies. Cache: {args.cache}")
    tickers = load_ticker_table(args.cache, args.refresh)
    return collect(universe, tickers, args.cache, args.refresh), None


def _saved_demo(ranked: list[dict], strategy: Strategy, top: int, lang: str) -> dict | None:
    """A smaller display limit may show a prefix of a verified ten-pick example."""
    if top > 10:
        return None
    packet = make_request(ranked, strategy, 10, lang)
    saved = json.loads((ROOT / "data/demo_reviews.json").read_text(encoding="utf-8"))
    sample = next((r for r in saved if r["request_ids"][lang] == packet["request_id"]), None)
    if sample is None:
        return None
    # Each translation shares the same order and evidence keys.
    review = {
        "request_id": sample["request_ids"][lang], "limitations": sample["limitations"][lang],
        "picks": [{"ticker": p["ticker"], "strength_metric": p["strength_metric"],
                   "risk_metric": p["risk_metric"], **p[lang]} for p in sample["picks"]],
    }
    result = select(ranked, packet, "off", review)
    result["mode"] = "demo"
    for row in ranked:
        if (row["pick_rank"] or 0) > top:
            row.update(pick_rank=None, summary=None, risk=None, strength_metric=None, risk_metric=None)
    return result


def _example_pages(args: argparse.Namespace, generated: str) -> dict[str, str]:
    # Generate the companion language locally for the three saved examples.
    # Live screens never trigger another model call to provide a translation.
    pages = {}
    for name in ("index", "defensive", "growth"):
        strategy = Strategy() if name == "index" else load_strategy(ROOT / "profiles" / f"{name}.json")
        rows, snapshot = _inputs(args)
        ranked = screen(rows, strategy)
        for lang in LANGUAGES:
            if name == "index" and lang == args.lang:
                continue
            review = _saved_demo(ranked, strategy, args.top, lang)
            if not review:
                return {}
            payload = make_payload(ranked, generated, args.top, strategy=strategy, lang=lang,
                                   selection=review, snapshot=snapshot)
            suffix = "" if lang == args.lang else f".{lang}"
            pages[name + suffix] = render_html({**payload, "examples": True, "primary_lang": args.lang})
    return pages


def _execute(args: argparse.Namespace) -> int:
    strategy = load_strategy(args.profile, risk=args.risk, philosophy=args.philosophy)
    rows, snapshot = _inputs(args)
    market_date = add_valuations(rows, args.market_caps) if args.market_caps else None
    ranked = screen(rows, strategy)
    if not any(r["score"] is not None for r in ranked):
        raise ValueError("No companies could be scored. Check data coverage and factor weights.")
    packet = make_request(ranked, strategy, args.top, args.lang)
    if args.request:
        if not packet["count"]:
            raise ValueError("No eligible companies to review")
        args.request.parent.mkdir(parents=True, exist_ok=True)
        args.request.write_text(json.dumps(packet, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        if args.lang == "zh":
            print(f"已将 {len(packet['candidates'])} 家候选公司及个人偏好保存至 {args.request}")
        else:
            print(f"Saved {len(packet['candidates'])} candidates and private profile to {args.request}.")
        return 0

    result = None
    if args.demo and args.ai == "auto" and not args.review:
        result = _saved_demo(ranked, strategy, args.top, args.lang)
    if result is None:
        review = json.loads(args.review.read_text(encoding="utf-8")) if args.review else None
        if args.review and not isinstance(review, dict):
            raise ValueError("Expected a JSON review object")
        mode = "off" if args.demo and args.ai == "auto" else args.ai
        result = select(ranked, packet, mode, review)
    picks = sorted((r for r in ranked if r["pick_rank"]), key=lambda r: r["pick_rank"])
    generated = datetime.now(timezone.utc).isoformat(timespec="seconds")
    payload = make_payload(ranked, generated, args.top, strategy=strategy, selection=result,
                           snapshot=snapshot, market_date=market_date, lang=args.lang)
    pages = {}
    if result["mode"] == "demo" and strategy == Strategy():
        pages = _example_pages(args, generated)
        payload["examples"] = bool(pages)
    write_outputs(args.output, payload)
    for name, html in pages.items():
        (args.output / f"{name}.html").write_text(html, encoding="utf-8")
    if args.lang == "zh":
        risk_name = {"balanced": "均衡型", "aggressive": "成长型", "conservative": "防守型"}
        mode_name = {"live": "AI 评审", "imported": "已导入评审", "demo": "AI 评审示例",
                     "quantitative": "纯量化", "empty": "无符合条件的公司"}
        print(f"{risk_name[strategy.risk]} | {mode_name[result['mode']]} | "
              f"{len(packet['candidates'])} 家符合条件 | 入选 {len(picks)} 家")
    else:
        print(f"{strategy.risk} | {result['mode']} | {len(packet['candidates'])} eligible | {len(picks)} selected")
    print(result["limitations"])
    quant = translate(args.lang)("Quant")
    for row in picks:
        print(f"{row['pick_rank']:>2}. {row['ticker']:<6} {quant} #{row['rank']} ({row['score']:.1f})"
              + (f"  {row['summary']}" if row["summary"] else ""))
    message = "HTML、CSV 和 JSON 已保存至" if args.lang == "zh" else "Wrote HTML, CSV and JSON to"
    print(message, args.output.resolve())
    return 0


def main(argv: list[str] | None = None) -> int:
    args = _parse(argv)
    try:
        return _execute(args)
    except (ValueError, OSError, RuntimeError, OverflowError) as exc:
        print(f"{translate(args.lang)('Screen failed')}: {exc}", file=sys.stderr)
        return 1
