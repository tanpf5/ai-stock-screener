"""Read annual fundamentals from SEC EDGAR company facts.

Company facts: https://data.sec.gov/api/xbrl/companyfacts/CIK##########.json
Ticker map:    https://www.sec.gov/files/company_tickers.json

The SEC asks clients to send a descriptive User-Agent and to stay under
about 10 requests per second. Set SEC_USER_AGENT to your name and email.
"""

from __future__ import annotations

import gzip
import json
import os
import time
import urllib.error
import urllib.request
from datetime import date
from pathlib import Path

DEFAULT_UA = "ai-stock-screener/1.0 (educational research; contact@example.com)"
TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"
FACTS_URL = "https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010d}.json"
ANNUAL_FORMS = {"10-K", "10-K/A"}
SLEEP_SECONDS = 0.2

REVENUE_TAGS = [
    "RevenueFromContractWithCustomerExcludingAssessedTax",
    "Revenues",
    "SalesRevenueNet",
    "RevenueFromContractWithCustomerIncludingAssessedTax",
    "RegulatedAndUnregulatedOperatingRevenue",
    "RevenuesNetOfInterestExpense",
]
COGS_TAGS = ["CostOfRevenue", "CostOfGoodsAndServicesSold", "CostOfGoodsSold"]
CASH_TAGS = [
    "CashCashEquivalentsAndShortTermInvestments",
    "CashAndCashEquivalentsAtCarryingValue",
]


def empty_metrics() -> dict:
    return {
        "fiscal_year": None,
        "revenue": None,
        "revenue_growth": None,
        "earnings_growth": None,
        "earnings_basis": None,
        "gross_margin": None,
        "fcf_margin": None,
        "net_cash_margin": None,
    }


def entity_name(facts: dict) -> str:
    return str(facts.get("entityName") or "").strip()


def _headers() -> dict[str, str]:
    return {
        "User-Agent": os.environ.get("SEC_USER_AGENT", DEFAULT_UA),
        "Accept": "application/json",
        "Accept-Encoding": "gzip, deflate",
    }


def fetch_bytes(url: str) -> bytes:
    """GET url and return the body. Retries transient SEC errors."""
    last_error: Exception | None = None
    try:
        for attempt in range(3):
            request = urllib.request.Request(url, headers=_headers())
            try:
                with urllib.request.urlopen(request, timeout=60) as response:
                    raw = response.read()
                if raw[:2] == b"\x1f\x8b":
                    raw = gzip.decompress(raw)
                return raw
            except urllib.error.HTTPError as exc:
                last_error = exc
                if exc.code not in {429, 500, 502, 503, 504} or attempt == 2:
                    raise RuntimeError(f"HTTP {exc.code} from {url}") from exc
                time.sleep(1.2 * (attempt + 1))
            except urllib.error.URLError as exc:
                last_error = exc
                if attempt == 2:
                    raise RuntimeError(f"Could not reach {url}") from exc
                time.sleep(1.2 * (attempt + 1))
        raise RuntimeError(f"Could not fetch {url}: {last_error}")
    finally:
        time.sleep(SLEEP_SECONDS)


def load_cached(url: str, path: Path, refresh: bool) -> dict:
    if path.exists() and not refresh:
        try:
            return json.loads(path.read_bytes())
        except json.JSONDecodeError:
            pass
    raw = fetch_bytes(url)
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"Expected JSON from {url}") from exc
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(raw)
    return data


def load_cik_map(cache: Path, refresh: bool) -> dict[str, int]:
    data = load_cached(TICKERS_URL, cache / "company_tickers.json", refresh)
    mapping: dict[str, int] = {}
    for row in data.values():
        ticker = str(row.get("ticker", "")).upper()
        if ticker:
            mapping[ticker] = int(row["cik_str"])
    return mapping


def load_company_facts(cik: int, cache: Path, refresh: bool) -> dict:
    path = cache / "facts" / f"CIK{cik:010d}.json"
    return load_cached(FACTS_URL.format(cik=cik), path, refresh)


def _concept_series(concept: dict | None, kind: str) -> list[tuple[int, float]]:
    """Annual 10-K values keyed by fiscal year. Later filings replace earlier ones."""
    if not concept:
        return []
    best: dict[int, tuple[str, float]] = {}
    for item in concept.get("units", {}).get("USD", []):
        if not isinstance(item, dict):
            continue
        if item.get("fp") != "FY" or item.get("form") not in ANNUAL_FORMS:
            continue
        try:
            fiscal_year = int(item["fy"])
            value = float(item["val"])
        except (KeyError, TypeError, ValueError):
            continue
        filed = str(item.get("filed") or "")
        if kind == "duration":
            start, end = item.get("start"), item.get("end")
            if not start or not end:
                continue
            try:
                days = (date.fromisoformat(end) - date.fromisoformat(start)).days
            except ValueError:
                continue
            if not 300 <= days <= 380:
                continue
        else:
            # Point-in-time balance sheet. Skip averages that carry a start date.
            if item.get("start") or not item.get("end"):
                continue
        previous = best.get(fiscal_year)
        if previous is None or filed >= previous[0]:
            best[fiscal_year] = (filed, value)
    return [(year, pair[1]) for year, pair in sorted(best.items())]


def _best_series(gaap: dict, tags: list[str], kind: str) -> list[tuple[int, float]]:
    """Prefer the tag whose series reaches the most recent fiscal year."""
    candidates: list[tuple[int, int, list[tuple[int, float]]]] = []
    for index, tag in enumerate(tags):
        series = _concept_series(gaap.get(tag), kind)
        if series:
            candidates.append((series[-1][0], -index, series))
    if not candidates:
        return []
    candidates.sort(key=lambda item: (item[0], item[1]))
    return candidates[-1][2]


def _yoy(series: list[tuple[int, float]]) -> float | None:
    if len(series) < 2:
        return None
    year_1, value_1 = series[-2]
    year_2, value_2 = series[-1]
    if year_2 - year_1 > 2 or value_1 == 0:
        return None
    return (value_2 - value_1) / abs(value_1)


def _latest_ratio(numerator: list[tuple[int, float]], denominator: list[tuple[int, float]]) -> float | None:
    num = dict(numerator)
    den = dict(denominator)
    years = sorted(set(num) & set(den))
    if not years or den[years[-1]] == 0:
        return None
    return num[years[-1]] / den[years[-1]]


def _clamp(value: float | None, low: float, high: float) -> float | None:
    if value is None or value < low or value > high:
        return None
    return value


def _debt_series(gaap: dict) -> list[tuple[int, float]]:
    """Long-term debt plus the current portion when both tags share a year.

    A single LongTermDebt tag is used when it is more recent, so the parts are
    not double-counted and a stale pair does not hide a newer total.
    """
    noncurrent = dict(_best_series(gaap, ["LongTermDebtNoncurrent"], "instant"))
    current = dict(_best_series(gaap, ["LongTermDebtCurrent"], "instant"))
    combined = [
        (year, noncurrent[year] + current[year])
        for year in sorted(set(noncurrent) & set(current))
    ]
    single = _best_series(gaap, ["LongTermDebt"], "instant")
    if combined and single:
        return combined if combined[-1][0] >= single[-1][0] else single
    if combined or single:
        return combined or single
    return sorted(noncurrent.items())


def _fcf_margin(gaap: dict, revenue: list[tuple[int, float]]) -> float | None:
    operating_cash = dict(
        _best_series(gaap, ["NetCashProvidedByUsedInOperatingActivities"], "duration")
    )
    capex = dict(_best_series(gaap, ["PaymentsToAcquirePropertyPlantAndEquipment"], "duration"))
    sales = dict(revenue)
    years = sorted(set(operating_cash) & set(capex) & set(sales))
    if not years or sales[years[-1]] == 0:
        return None
    year = years[-1]
    spent = capex[year]
    # Some filers store capex as a signed outflow.
    free_cash = operating_cash[year] + spent if spent < 0 else operating_cash[year] - spent
    return free_cash / sales[year]


def _net_cash_margin(gaap: dict, revenue: list[tuple[int, float]]) -> float | None:
    cash = dict(_best_series(gaap, CASH_TAGS, "instant"))
    debt = dict(_debt_series(gaap))
    sales = dict(revenue)
    years = sorted(set(cash) & set(debt) & set(sales))
    if not years or sales[years[-1]] == 0:
        return None
    year = years[-1]
    return (cash[year] - debt[year]) / sales[year]


def _gross_margin(gaap: dict, revenue: list[tuple[int, float]]) -> float | None:
    gross = _latest_ratio(_best_series(gaap, ["GrossProfit"], "duration"), revenue)
    if gross is not None:
        return gross
    cogs = dict(_best_series(gaap, COGS_TAGS, "duration"))
    sales = dict(revenue)
    years = sorted(set(cogs) & set(sales))
    if not years or sales[years[-1]] == 0:
        return None
    year = years[-1]
    return (sales[year] - cogs[year]) / sales[year]


def extract_metrics(facts: dict) -> dict:
    """Pull the latest annual growth, margin, and net-cash figures."""
    gaap = (facts.get("facts") or {}).get("us-gaap") or {}
    metrics = empty_metrics()
    revenue = _best_series(gaap, REVENUE_TAGS, "duration")
    if revenue:
        metrics["fiscal_year"] = revenue[-1][0]
        metrics["revenue"] = revenue[-1][1]
        metrics["revenue_growth"] = _yoy(revenue)

    operating = _best_series(gaap, ["OperatingIncomeLoss"], "duration")
    net_income = _best_series(gaap, ["NetIncomeLoss"], "duration")
    if len(operating) >= 2:
        metrics["earnings_growth"] = _yoy(operating)
        metrics["earnings_basis"] = "operating_income"
    elif len(net_income) >= 2:
        metrics["earnings_growth"] = _yoy(net_income)
        metrics["earnings_basis"] = "net_income"

    metrics["gross_margin"] = _clamp(_gross_margin(gaap, revenue), -0.05, 0.98)
    metrics["fcf_margin"] = _clamp(_fcf_margin(gaap, revenue), -0.5, 0.8)
    metrics["net_cash_margin"] = _clamp(_net_cash_margin(gaap, revenue), -2.0, 2.0)
    return metrics
