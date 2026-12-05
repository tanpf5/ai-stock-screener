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
import re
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
# Insurer claim costs are not cost of goods. A COGS-only margin is not a gross margin.
BENEFIT_TAGS = [
    "PolicyholderBenefitsAndClaimsIncurredNet",
    "BenefitsLossesAndExpenses",
]
CAPEX_TAGS = [
    "PaymentsToAcquirePropertyPlantAndEquipment",
    "PaymentsToAcquireProductiveAssets",
    "PaymentsToAcquireOtherPropertyPlantAndEquipment",
]
CASH_TAGS = [
    "CashCashEquivalentsAndShortTermInvestments",
    "CashAndCashEquivalentsAtCarryingValue",
]
SHORT_TERM_INVESTMENT_TAGS = [
    "MarketableSecuritiesCurrent",
    "ShortTermInvestments",
]
# A ratio from a much older year is not the latest annual figure.
MAX_STALE_YEARS = 1
_NAME_SKIP = {
    "inc",
    "incorporated",
    "corp",
    "corporation",
    "co",
    "company",
    "llc",
    "plc",
    "ltd",
    "the",
    "and",
    "of",
    "group",
}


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


def load_ticker_table(cache: Path, refresh: bool) -> dict[str, tuple[int, str]]:
    """Ticker to (CIK, SEC title). The title is the name the SEC lists for that ticker."""
    data = load_cached(TICKERS_URL, cache / "company_tickers.json", refresh)
    mapping: dict[str, tuple[int, str]] = {}
    for row in data.values():
        ticker = str(row.get("ticker", "")).upper()
        if ticker:
            mapping[ticker] = (int(row["cik_str"]), str(row.get("title") or "").strip())
    return mapping


def load_cik_map(cache: Path, refresh: bool) -> dict[str, int]:
    return {ticker: cik for ticker, (cik, _title) in load_ticker_table(cache, refresh).items()}


def preferred_name(entity: str, title: str) -> str:
    """Use the filing name, unless it does not match the SEC ticker title.

    Company facts sometimes carry a co-registrant's name (BAC is filed under
    CIK 70858 but the facts header can read "BofA Finance LLC").
    """
    entity = " ".join((entity or "").split())
    title = " ".join((title or "").split())
    if not entity:
        return title
    if not title:
        return entity

    def words(text: str) -> set[str]:
        return {
            word
            for word in re.findall(r"[a-z0-9]+", text.lower())
            if word not in _NAME_SKIP and len(word) > 1
        }

    if words(entity) & words(title):
        return entity
    return title


def load_company_facts(cik: int, cache: Path, refresh: bool) -> dict:
    path = cache / "facts" / f"CIK{cik:010d}.json"
    return load_cached(FACTS_URL.format(cik=cik), path, refresh)


def _concept_series(concept: dict | None, kind: str) -> list[tuple[int, float]]:
    """Annual 10-K values keyed by the year the period ends.

    Company facts stamp `fy` with the filing's fiscal year, including on
    prior-year columns. Two columns in one 10-K can share `fy` and different
    end dates. The end date is the year the number describes. A later filing
    replaces an earlier one for that same year.
    """
    if not concept:
        return []
    best: dict[int, tuple[str, int, float]] = {}
    for item in concept.get("units", {}).get("USD", []):
        if not isinstance(item, dict):
            continue
        if item.get("fp") != "FY" or item.get("form") not in ANNUAL_FORMS:
            continue
        end = item.get("end")
        if not end:
            continue
        try:
            end_date = date.fromisoformat(end)
            value = float(item["val"])
            filed_fy = int(item["fy"]) if item.get("fy") is not None else end_date.year
        except (TypeError, ValueError):
            continue
        if kind == "duration":
            start = item.get("start")
            if not start:
                continue
            try:
                days = (end_date - date.fromisoformat(start)).days
            except ValueError:
                continue
            if not 300 <= days <= 380:
                continue
        elif item.get("start"):
            # Point-in-time balance sheet. Skip averages that carry a start date.
            continue
        year = end_date.year
        filed = str(item.get("filed") or "")
        # Company's own fiscal-year label when it belongs to this period.
        # A comparative column often carries the later filing's fy instead.
        label = filed_fy if filed_fy in {year, year - 1} else year
        previous = best.get(year)
        rank = 1 if label == filed_fy else 0
        if previous is None or (filed, rank) >= (previous[0], previous[1]):
            best[year] = (filed, rank, value, label)
    return [(year, pair[2], pair[3]) for year, pair in sorted(best.items())]


def _year_map(series: list[tuple]) -> dict[int, float]:
    return {item[0]: item[1] for item in series}


def _best_series(gaap: dict, tags: list[str], kind: str) -> list[tuple[int, float]]:
    """Prefer the tag whose series reaches the most recent year."""
    candidates: list[tuple[int, int, list[tuple[int, float]]]] = []
    for index, tag in enumerate(tags):
        series = _concept_series(gaap.get(tag), kind)
        if series:
            candidates.append((series[-1][0], -index, series))
    if not candidates:
        return []
    candidates.sort(key=lambda item: (item[0], item[1]))
    return candidates[-1][2]


def _merge_prefer(series_list: list[list[tuple[int, float]]]) -> list[tuple[int, float]]:
    """Per year, keep the first series that has a value. Later tags fill gaps only."""
    maps = [_year_map(series) for series in series_list]
    years: set[int] = set()
    for mapping in maps:
        years.update(mapping)
    merged = []
    for year in sorted(years):
        for mapping in maps:
            if year in mapping:
                merged.append((year, mapping[year]))
                break
    return merged


def _yoy(series: list[tuple[int, float]]) -> float | None:
    if len(series) < 2:
        return None
    by_year = _year_map(series)
    year_2, value_2 = series[-1][0], series[-1][1]
    value_1 = by_year.get(year_2 - 1)
    if value_1 is None or value_1 == 0:
        return None
    return (value_2 - value_1) / abs(value_1)


def _anchor_year(revenue: list[tuple[int, float]]) -> int | None:
    if not revenue:
        return None
    return revenue[-1][0]


def _fresh_years(years: list[int], revenue: list[tuple[int, float]]) -> list[int]:
    anchor = _anchor_year(revenue)
    if anchor is None:
        return []
    return [year for year in years if year >= anchor - MAX_STALE_YEARS]


def _clamp(value: float | None, low: float, high: float) -> float | None:
    if value is None or value < low or value > high:
        return None
    return value


def _debt_series(gaap: dict) -> list[tuple[int, float]]:
    """Long-term debt for each year.

    Current plus noncurrent when both exist that year. Otherwise the single
    long-term debt total. A newer noncurrent figure is kept when the total
    tag stopped a year earlier; an old current-portion fact does not hide it.
    """
    noncurrent = _year_map(_concept_series(gaap.get("LongTermDebtNoncurrent"), "instant"))
    current = _year_map(_concept_series(gaap.get("LongTermDebtCurrent"), "instant"))
    single = _year_map(_concept_series(gaap.get("LongTermDebt"), "instant"))
    # Some filers (Broadcom among them) put the total here instead of LongTermDebt.
    with_leases = _year_map(
        _concept_series(gaap.get("LongTermDebtAndCapitalLeaseObligations"), "instant")
    )
    years = set(noncurrent) | set(current) | set(single) | set(with_leases)
    series = []
    for year in sorted(years):
        if year in noncurrent and year in current:
            series.append((year, noncurrent[year] + current[year]))
        elif year in single:
            series.append((year, single[year]))
        elif year in with_leases:
            series.append((year, with_leases[year]))
        elif year in noncurrent:
            series.append((year, noncurrent[year]))
    return series


def _cash_series(gaap: dict) -> list[tuple[int, float]]:
    """Cash and short-term investments.

    The combined tag wins for a year. Otherwise cash equivalents and current
    marketable securities are added when both are filed separately.
    """
    combined = _year_map(_concept_series(gaap.get(CASH_TAGS[0]), "instant"))
    cash = _year_map(_concept_series(gaap.get(CASH_TAGS[1]), "instant"))
    short: dict[int, float] = {}
    for tag in SHORT_TERM_INVESTMENT_TAGS:
        for year, value in _year_map(_concept_series(gaap.get(tag), "instant")).items():
            short.setdefault(year, value)
    series = []
    for year in sorted(set(combined) | set(cash) | set(short)):
        if year in combined:
            series.append((year, combined[year]))
        elif year in cash and year in short:
            series.append((year, cash[year] + short[year]))
        elif year in cash:
            series.append((year, cash[year]))
        else:
            series.append((year, short[year]))
    return series


def _capex_series(gaap: dict) -> list[tuple[int, float]]:
    return _merge_prefer([_concept_series(gaap.get(tag), "duration") for tag in CAPEX_TAGS])


def _benefit_cost(gaap: dict, year: int) -> float:
    best = 0.0
    for tag in BENEFIT_TAGS:
        value = _year_map(_concept_series(gaap.get(tag), "duration")).get(year)
        if value is not None and value > best:
            best = value
    return best


def _fcf_margin(gaap: dict, revenue: list[tuple[int, float]]) -> float | None:
    operating_cash = _year_map(
        _best_series(gaap, ["NetCashProvidedByUsedInOperatingActivities"], "duration")
    )
    capex = _year_map(_capex_series(gaap))
    sales = _year_map(revenue)
    years = _fresh_years(sorted(set(operating_cash) & set(capex) & set(sales)), revenue)
    if not years or sales[years[-1]] == 0:
        return None
    year = years[-1]
    spent = capex[year]
    # Some filers store capex as a signed outflow.
    free_cash = operating_cash[year] + spent if spent < 0 else operating_cash[year] - spent
    return free_cash / sales[year]


def _net_cash_margin(gaap: dict, revenue: list[tuple[int, float]]) -> float | None:
    cash = _year_map(_cash_series(gaap))
    debt = _year_map(_debt_series(gaap))
    sales = _year_map(revenue)
    years = _fresh_years(sorted(set(cash) & set(debt) & set(sales)), revenue)
    if not years or sales[years[-1]] == 0:
        return None
    year = years[-1]
    return (cash[year] - debt[year]) / sales[year]


def _gross_margin(gaap: dict, revenue: list[tuple[int, float]]) -> float | None:
    sales = _year_map(revenue)
    gross_profit = _year_map(_best_series(gaap, ["GrossProfit"], "duration"))
    gross_years = _fresh_years(sorted(set(gross_profit) & set(sales)), revenue)
    if gross_years and sales[gross_years[-1]] != 0:
        year = gross_years[-1]
        margin = gross_profit[year] / sales[year]
        if _benefit_cost(gaap, year) <= 0.3 * abs(sales[year]) or margin <= 0.5:
            return margin
        return None
    cogs = _year_map(_best_series(gaap, COGS_TAGS, "duration"))
    years = _fresh_years(sorted(set(cogs) & set(sales)), revenue)
    if not years or sales[years[-1]] == 0:
        return None
    year = years[-1]
    margin = (sales[year] - cogs[year]) / sales[year]
    # Claim costs dwarf product COGS at an insurer. That ratio is not a gross margin.
    if _benefit_cost(gaap, year) > cogs[year] and margin > 0.5:
        return None
    return margin


def extract_metrics(facts: dict) -> dict:
    """Pull the latest annual growth, margin, and net-cash figures."""
    gaap = (facts.get("facts") or {}).get("us-gaap") or {}
    metrics = empty_metrics()
    revenue = _best_series(gaap, REVENUE_TAGS, "duration")
    if revenue:
        metrics["fiscal_year"] = revenue[-1][2]
        metrics["revenue"] = revenue[-1][1]
        metrics["revenue_growth"] = _yoy(revenue)

    operating = _best_series(gaap, ["OperatingIncomeLoss"], "duration")
    net_income = _best_series(gaap, ["NetIncomeLoss"], "duration")
    operating_growth = _yoy(operating)
    net_growth = _yoy(net_income)
    if operating_growth is not None:
        metrics["earnings_growth"] = operating_growth
        metrics["earnings_basis"] = "operating_income"
    elif net_growth is not None:
        metrics["earnings_growth"] = net_growth
        metrics["earnings_basis"] = "net_income"

    metrics["gross_margin"] = _clamp(_gross_margin(gaap, revenue), -0.05, 0.98)
    metrics["fcf_margin"] = _clamp(_fcf_margin(gaap, revenue), -0.5, 0.8)
    metrics["net_cash_margin"] = _clamp(_net_cash_margin(gaap, revenue), -2.0, 2.0)
    return metrics
