"""Optional dated USD market capitalizations supplied by the person running the screen."""

from __future__ import annotations

import csv
import math
from datetime import date
from pathlib import Path


def add_valuations(rows: list[dict], path: Path) -> str:
    caps = {}
    dates = set()
    with path.open(encoding="utf-8-sig", newline="") as source:
        reader = csv.DictReader(source)
        if not {"ticker", "market_cap_usd", "as_of"}.issubset(reader.fieldnames or []):
            raise ValueError("Market CSV needs ticker,market_cap_usd,as_of")
        for record in reader:
            ticker = (record["ticker"] or "").strip().upper()
            cap = float(record["market_cap_usd"] or "nan")
            as_of = date.fromisoformat(record["as_of"] or "")
            if not ticker or ticker in caps or not math.isfinite(cap) or cap <= 0 or as_of > date.today():
                raise ValueError(f"Duplicate ticker, invalid cap or future date on line {reader.line_num}")
            caps[ticker] = cap
            dates.add(as_of)
    if len(dates) != 1:
        raise ValueError("Market caps must share one as_of date")
    stamp = dates.pop().isoformat()
    matched = 0
    for row in rows:
        metrics = row["metrics"]
        cap = caps.get(row["ticker"])
        if cap is not None and metrics.get("free_cash_flow") is not None:
            metrics.update(market_cap_usd=cap, market_as_of=stamp,
                           fcf_yield=metrics["free_cash_flow"] / cap)
            matched += 1
    if not matched:
        raise ValueError("No market cap matches a company with verified annual cash flow")
    return stamp
