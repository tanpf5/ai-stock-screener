"""Command line entry: fetch EDGAR facts, score the universe, write docs/."""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

from screener.edgar import (
    DEFAULT_UA,
    empty_metrics,
    entity_name,
    extract_metrics,
    load_company_facts,
    load_ticker_table,
    preferred_name,
)
from screener.render import make_payload, write_outputs
from screener.score import score_universe
from screener.summarize import add_summaries

ROOT = Path(__file__).resolve().parent.parent


def load_universe(path: Path | None = None) -> list[dict]:
    source = path or (ROOT / "data" / "universe.json")
    rows = json.loads(source.read_text(encoding="utf-8"))
    seen: set[str] = set()
    universe = []
    for row in rows:
        ticker = str(row["ticker"]).upper().strip()
        if not ticker or ticker in seen:
            continue
        seen.add(ticker)
        universe.append({"ticker": ticker, "sector": str(row["sector"])})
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
        except Exception as exc:
            message = " ".join(str(exc).split())[:200]
            print(f"[{index:>2}/{total}] {ticker:<5} {message}", flush=True)
            rows.append(_error_row(item, message, cik))
            continue
        metrics = extract_metrics(facts)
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


def _print_top(picks: list[dict]) -> None:
    if not picks:
        print("\nNo scored companies.")
        return
    print("\nRank  Ticker  Score  Sector")
    for row in picks:
        metrics = row["metrics"]
        growth = metrics.get("revenue_growth")
        growth_text = "n/a" if growth is None else f"{growth * 100:+.1f}%"
        print(
            f"{row['rank']:4}  {row['ticker']:<6}  {row['score']:5.1f}  "
            f"{row['sector']}  rev {growth_text}"
        )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Rank a fixed list of US stocks on SEC annual fundamentals."
    )
    parser.add_argument("--output", default="docs", help="Directory for the HTML page, JSON, and CSV")
    parser.add_argument("--cache", default="cache", help="Directory for downloaded SEC files")
    parser.add_argument("--top", type=int, default=10, help="How many names to feature")
    parser.add_argument("--refresh", action="store_true", help="Ignore cached SEC files")
    parser.add_argument("--tickers", default="", help="Comma-separated subset of the universe")
    parser.add_argument(
        "--no-summary",
        action="store_true",
        help="Do not call Grok even if XAI_API_KEY is set",
    )
    args = parser.parse_args(argv)
    if args.top < 1:
        print("--top must be at least 1", file=sys.stderr)
        return 2

    universe = load_universe()
    if args.tickers:
        wanted = [part.strip().upper() for part in args.tickers.split(",") if part.strip()]
        by_ticker = {row["ticker"]: row for row in universe}
        missing = [ticker for ticker in wanted if ticker not in by_ticker]
        if missing:
            print("Not in universe: " + ", ".join(missing), file=sys.stderr)
            return 2
        universe = [by_ticker[ticker] for ticker in wanted]
    if not universe:
        print("Universe is empty.", file=sys.stderr)
        return 2

    print(f"User-Agent: {os.environ.get('SEC_USER_AGENT', DEFAULT_UA)}")
    print(f"{len(universe)} companies. Cache: {args.cache}")
    cache = Path(args.cache)
    try:
        tickers = load_ticker_table(cache, args.refresh)
    except Exception as exc:
        print(f"Could not download the SEC ticker list: {exc}", file=sys.stderr)
        return 1

    rows = collect(universe, tickers, cache, args.refresh)
    ranked = score_universe(rows)
    picks = [row for row in ranked if row.get("score") is not None][: args.top]
    if args.no_summary:
        print("Grok summaries skipped.")
    else:
        add_summaries(picks)

    generated = datetime.now(timezone.utc).isoformat(timespec="seconds")
    payload = make_payload(ranked, generated, args.top)
    output = Path(args.output)
    write_outputs(output, payload)
    failed = [row for row in ranked if row.get("error")]
    if failed:
        print("Unread: " + ", ".join(row["ticker"] for row in failed))
    _print_top(picks)
    print(f"\nWrote {output / 'index.html'}")
    print(f"Wrote {output / 'ranking.json'}")
    print(f"Wrote {output / 'ranking.csv'}")
    if not picks:
        print("No stocks could be scored.", file=sys.stderr)
        return 1
    return 0
