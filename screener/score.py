"""Turn raw fundamentals into a comparable 0–100 score.

Each metric is a percentile of this universe. Ties share the average rank.
When a sector has at least SECTOR_MIN names, half of that percentile comes
from the sector and half from the full list. The score weights whatever
percentiles exist; one metric alone is not enough to score a company.
"""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections import Counter

# Original five-factor defaults for callers of the v1 scoring helpers.
# CLI runs pass Strategy.factors explicitly.
WEIGHTS = {
    "revenue_growth": 0.25,
    "earnings_growth": 0.25,
    "gross_margin": 0.15,
    "fcf_margin": 0.20,
    "net_cash_margin": 0.15,
}

METRIC_LABELS = {
    "revenue_growth": "Revenue growth",
    "earnings_growth": "Earnings growth",
    "gross_margin": "Gross margin",
    "fcf_margin": "Free cash flow margin",
    "net_cash_margin": "Net cash / revenue",
    "revenue_cagr_3y": "3Y revenue CAGR",
    "fcf_floor_3y": "3Y low FCF margin",
    "quarterly_revenue_growth": "Quarterly revenue growth",
    "fcf_yield": "FCF yield",
}

SECTOR_MIN = 4
MIN_METRICS = 3


def percentile_ranks(values: list[float | None]) -> list[float | None]:
    """Map each value to a 0–100 percentile. Missing values stay missing."""
    indexed = [(i, value) for i, value in enumerate(values) if value is not None]
    ordered = sorted(value for _, value in indexed)
    n = len(ordered)
    out: list[float | None] = [None] * len(values)
    if n == 0:
        return out
    for i, value in indexed:
        left = bisect_left(ordered, value)
        right = bisect_right(ordered, value)
        out[i] = 50.0 * (left + right) / n
    return out


def composite(percentiles: dict[str, float | None], weights: dict = WEIGHTS) -> tuple[float | None, dict[str, float]]:
    """Weighted average of the percentiles that exist, with weights rescaled."""
    available = {
        key: weight
        for key, weight in weights.items()
        if percentiles.get(key) is not None
    }
    if len(available) < MIN_METRICS:
        return None, {}
    total = sum(available.values())
    used = {key: weight / total for key, weight in available.items()}
    score = sum(used[key] * float(percentiles[key]) for key in used)
    return score, used


def _grouped_percentiles(rows: list[dict], key: str, by_sector: bool) -> dict[str, float | None]:
    if by_sector:
        groups: dict[str, list[dict]] = {}
        for row in rows:
            groups.setdefault(row["sector"], []).append(row)
    else:
        groups = {"": rows}
    out: dict[str, float | None] = {}
    for group in groups.values():
        values = [row["metrics"].get(key) for row in group]
        for row, rank in zip(group, percentile_ranks(values)):
            out[row["ticker"]] = rank
    return out


def score_universe(rows: list[dict], weights: dict = WEIGHTS) -> list[dict]:
    """Attach score, percentiles, and weights. Returns rows ranked best first."""
    ok = [row for row in rows if not row.get("error")]
    counts = Counter(row["sector"] for row in ok)
    universe = {key: _grouped_percentiles(ok, key, False) for key in weights}
    sector = {key: _grouped_percentiles(ok, key, True) for key in weights}

    for row in ok:
        blend = counts[row["sector"]] >= SECTOR_MIN
        blended: dict[str, float | None] = {}
        for key in weights:
            overall = universe[key].get(row["ticker"])
            peer = sector[key].get(row["ticker"])
            if blend and overall is not None and peer is not None:
                blended[key] = 0.5 * overall + 0.5 * peer
            else:
                blended[key] = overall
        score, used = composite(blended, weights)
        row["score"] = score
        row["percentiles"] = blended
        row["weights"] = used
        row["sector_relative"] = bool(blend and score is not None)
        available = sum(1 for key in weights if row["metrics"].get(key) is not None)
        if score is None:
            row["note"] = f"Not scored: {available} comparable figures, and {MIN_METRICS} are required."
        else:
            row["note"] = None

    for row in rows:
        if row.get("error"):
            row["score"] = None
            row["percentiles"] = {key: None for key in weights}
            row["weights"] = {}
            row["sector_relative"] = False
            row["note"] = None

    rows.sort(key=lambda row: (row.get("score") is None, -(row.get("score") or 0.0), row["ticker"]))
    for rank, row in enumerate(rows, start=1):
        row["rank"] = rank
    return rows
