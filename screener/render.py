"""Write the ranking as JSON, CSV, and a single static HTML page."""

from __future__ import annotations

import csv
import html
import io
import json
import math
import re
from datetime import datetime
from pathlib import Path

from screener.score import METRIC_LABELS, MIN_METRICS, SECTOR_MIN, WEIGHTS

DISCLAIMER = (
    "Not investment advice. This project is an educational example of reading "
    "public filings. A high score is not a recommendation to buy, and a low "
    "score is not a recommendation to sell."
)

CSV_FIELDS = [
    "rank",
    "ticker",
    "name",
    "sector",
    "cik",
    "score",
    "sector_relative",
    "fiscal_year",
    "revenue",
    "revenue_growth",
    "earnings_growth",
    "earnings_basis",
    "gross_margin",
    "fcf_margin",
    "net_cash_margin",
    "summary",
    "error",
]

GROWTH_KEYS = {"revenue_growth", "earnings_growth"}

CSS = """
:root {
  --bg: #f3f0e8;
  --card: #fffcf7;
  --ink: #1c1915;
  --muted: #6b645b;
  --faint: #8a8175;
  --line: #e4ddd0;
  --accent: #1b4d3e;
  --neg: #8d3b32;
}
* { box-sizing: border-box; }
body {
  margin: 0;
  background: var(--bg);
  color: var(--ink);
  font-family: ui-sans-serif, "Segoe UI", Helvetica, Arial, sans-serif;
  line-height: 1.45;
}
.banner { height: 8px; background: var(--accent); }
.wrap { max-width: 1080px; margin: 0 auto; padding: 32px 20px 72px; }
h1, .dek, .blurb, .disclaimer {
  font-family: "Iowan Old Style", Palatino, "Palatino Linotype", Georgia, serif;
}
h1 {
  font-size: 46px;
  line-height: 1.05;
  font-weight: 500;
  letter-spacing: -0.03em;
  margin: 8px 0 12px;
}
h2 {
  margin: 36px 0 8px;
  font-size: 12px;
  letter-spacing: 0.14em;
  text-transform: uppercase;
  color: var(--muted);
  font-weight: 650;
}
.kicker {
  margin: 0;
  color: var(--accent);
  font-size: 12px;
  letter-spacing: 0.16em;
  text-transform: uppercase;
  font-weight: 650;
}
.dek { font-size: 19px; max-width: 38rem; margin: 0; }
.meta, .jump, .note { color: var(--muted); font-size: 13px; }
.meta { margin: 16px 0 0; }
.jump { margin: 10px 0 0; }
.jump a, a { color: var(--accent); }
.lead { margin: 0 0 14px; max-width: 40rem; }
.cards {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 16px;
}
.card {
  background: var(--card);
  border: 1px solid var(--line);
  border-radius: 14px;
  padding: 16px 16px 12px;
}
.card header { display: flex; justify-content: space-between; gap: 12px; }
.rank {
  margin: 0 0 2px;
  color: var(--accent);
  font-size: 12px;
  letter-spacing: 0.08em;
}
.card h3 { margin: 0; font-size: 28px; letter-spacing: 0.02em; }
.sub { margin: 4px 0 0; color: var(--muted); font-size: 13px; }
.scorebox { text-align: right; }
.scorebox strong {
  display: block;
  font-size: 36px;
  line-height: 1;
  color: var(--accent);
  font-variant-numeric: tabular-nums;
  font-weight: 650;
}
.scorebox span {
  color: var(--faint);
  font-size: 11px;
  letter-spacing: 0.08em;
  text-transform: uppercase;
}
.breakdown {
  margin: 14px 0 0;
  font-size: 11px;
  letter-spacing: 0.12em;
  text-transform: uppercase;
  color: var(--faint);
}
.metric {
  display: grid;
  grid-template-columns: minmax(0, 1.45fr) 68px minmax(48px, 1fr) 28px;
  gap: 8px;
  align-items: center;
  padding: 7px 0;
  border-top: 1px solid #eee8dc;
  font-size: 13px;
}
.metric em { font-style: normal; color: var(--faint); margin-left: 4px; }
.val, .pct { text-align: right; font-variant-numeric: tabular-nums; }
.pct { color: var(--muted); }
.val.neg { color: var(--neg); }
.bar {
  display: block;
  height: 6px;
  background: #e7e1d6;
  border-radius: 99px;
  overflow: hidden;
}
.bar span { display: block; height: 100%; background: var(--accent); }
.blurb { font-size: 15.5px; margin: 12px 0 4px; overflow-wrap: break-word; }
.table-wrap {
  background: var(--card);
  border: 1px solid var(--line);
  border-radius: 14px;
  overflow-x: auto;
}
table { width: 100%; border-collapse: collapse; min-width: 920px; }
th {
  text-align: left;
  font-size: 11px;
  letter-spacing: 0.06em;
  text-transform: uppercase;
  color: var(--muted);
  font-weight: 650;
  padding: 12px 10px;
  border-bottom: 1px solid var(--line);
}
td {
  padding: 11px 10px;
  border-bottom: 1px solid #eee8dc;
  font-size: 14px;
  vertical-align: top;
}
th.num, td.num { text-align: right; font-variant-numeric: tabular-nums; }
td.score { color: var(--accent); font-weight: 650; }
td.neg { color: var(--neg); }
.muted { color: var(--faint); }
.ticker { font-weight: 650; letter-spacing: 0.02em; white-space: nowrap; }
.err { color: var(--neg); font-size: 12px; margin-top: 2px; }
.thin { color: var(--faint); font-size: 12px; margin-top: 2px; }
tbody tr:hover td { background: #faf7f1; }
.method {
  display: grid;
  grid-template-columns: 1.4fr 0.8fr;
  gap: 28px;
  align-items: start;
}
.method p { margin: 0 0 10px; }
.weights {
  width: 100%;
  min-width: 0;
  background: var(--card);
  border: 1px solid var(--line);
  border-radius: 14px;
}
.weights td { border-bottom: 1px solid #eee8dc; }
.weights tr:last-child td { border-bottom: 0; }
.disclaimer {
  border: 1px solid var(--line);
  background: #f7f4ee;
  border-radius: 14px;
  padding: 14px 16px;
  font-size: 16px;
  margin: 28px 0 0;
}
.foot { margin-top: 14px; }
.sr-only {
  position: absolute;
  width: 1px;
  height: 1px;
  overflow: hidden;
  clip: rect(0 0 0 0);
}
@media (max-width: 800px) {
  h1 { font-size: 34px; }
  .cards, .method { grid-template-columns: 1fr; }
}
"""


def _esc(value: object) -> str:
    return html.escape("" if value is None else str(value), quote=True)


_SMALL_WORDS = {"and", "of", "the", "for"}


def _pretty_name(name: str) -> str:
    """Soften all-caps SEC legal names for the page. Mixed-case names stay as filed."""
    name = name.replace("\u00a0", " ").replace("\u202f", " ")
    name = " ".join(name.split())
    name = re.sub(r"\s*/\s*[A-Za-z]{2,}\s*$", "", name).strip(" /")
    letters = [char for char in name if char.isalpha()]
    if not letters or any(char.islower() for char in letters):
        return name
    words = []
    for index, word in enumerate(name.title().split(" ")):
        core = word.strip(",.&").lower()
        if index and core in _SMALL_WORDS:
            words.append(word.lower())
        else:
            words.append(word)
    return " ".join(words)


def _shown_percentile(value: float) -> int:
    return int(math.floor(value + 0.5))


def _ordinal(n: int) -> str:
    if 10 <= (n % 100) <= 20:
        suffix = "th"
    else:
        suffix = {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suffix}"


def _fmt_metric(key: str, value: float | None) -> str:
    if value is None:
        return "—"
    pct = value * 100
    if key in GROWTH_KEYS:
        return f"{pct:+.1f}%"
    return f"{pct:.1f}%"


def _fmt_score(value: float | None) -> str:
    return "—" if value is None else f"{value:.1f}"


def _fmt_money(value: float | None) -> str | None:
    if value is None:
        return None
    sign = "-" if value < 0 else ""
    amount = abs(value)
    for suffix, scale in (("T", 1e12), ("B", 1e9), ("M", 1e6)):
        if amount >= scale:
            return f"{sign}${amount / scale:.1f}{suffix}"
    return f"{sign}${amount:,.0f}"


def _display_date(iso: str) -> str:
    try:
        parsed = datetime.fromisoformat(iso)
    except ValueError:
        return iso
    return f"{parsed.day} {parsed.strftime('%B %Y')}"


def _earnings_label(stock: dict) -> str:
    basis = (stock.get("metrics") or {}).get("earnings_basis")
    if basis == "net_income":
        return "Net income growth"
    if basis == "operating_income":
        return "Operating income growth"
    return METRIC_LABELS["earnings_growth"]


def _metric_label(stock: dict, key: str) -> str:
    if key == "earnings_growth":
        return _earnings_label(stock)
    return METRIC_LABELS[key]


def _blank(value: object) -> object:
    return "" if value is None else value


def public_stock(stock: dict) -> dict:
    metrics = dict(stock.get("metrics") or {})
    return {
        "rank": stock.get("rank"),
        "ticker": stock.get("ticker"),
        "name": stock.get("name"),
        "sector": stock.get("sector"),
        "cik": stock.get("cik"),
        "score": stock.get("score"),
        "sector_relative": bool(stock.get("sector_relative")),
        "metrics": metrics,
        "percentiles": dict(stock.get("percentiles") or {}),
        "weights": dict(stock.get("weights") or {}),
        "summary": stock.get("summary"),
        "note": stock.get("note"),
        "error": stock.get("error"),
    }


def make_payload(stocks: list[dict], generated_at: str, top_n: int) -> dict:
    clean = [public_stock(stock) for stock in stocks]
    return {
        "generated_at": generated_at,
        "top_n": top_n,
        "universe_size": len(clean),
        "scored": sum(1 for stock in clean if stock.get("score") is not None),
        "source": "SEC EDGAR XBRL company facts",
        "weights": WEIGHTS,
        "sector_minimum": SECTOR_MIN,
        "stocks": clean,
    }


def _round_numbers(value: object) -> object:
    if isinstance(value, float):
        return round(value, 4)
    if isinstance(value, dict):
        return {key: _round_numbers(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_round_numbers(item) for item in value]
    return value


def render_csv(stocks: list[dict]) -> str:
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=CSV_FIELDS, lineterminator="\n")
    writer.writeheader()
    for stock in stocks:
        metrics = stock.get("metrics") or {}
        writer.writerow(
            {
                "rank": _blank(stock.get("rank")),
                "ticker": _blank(stock.get("ticker")),
                "name": _blank(stock.get("name")),
                "sector": _blank(stock.get("sector")),
                "cik": _blank(stock.get("cik")),
                "score": _blank(None if stock.get("score") is None else round(stock["score"], 4)),
                "sector_relative": stock.get("sector_relative", False),
                "fiscal_year": _blank(metrics.get("fiscal_year")),
                "revenue": _blank(metrics.get("revenue")),
                "revenue_growth": _blank(metrics.get("revenue_growth")),
                "earnings_growth": _blank(metrics.get("earnings_growth")),
                "earnings_basis": _blank(metrics.get("earnings_basis")),
                "gross_margin": _blank(metrics.get("gross_margin")),
                "fcf_margin": _blank(metrics.get("fcf_margin")),
                "net_cash_margin": _blank(metrics.get("net_cash_margin")),
                "summary": _blank(stock.get("summary")),
                "error": _blank(stock.get("error")),
            }
        )
    return buffer.getvalue()


def _render_metric(stock: dict, key: str) -> str:
    metrics = stock.get("metrics") or {}
    value = metrics.get(key)
    percentile = (stock.get("percentiles") or {}).get(key)
    used = stock.get("weights") or {}
    weight = f"{used[key] * 100:.0f}%" if key in used else "—"
    label = _esc(_metric_label(stock, key))
    value_class = "val neg" if value is not None and value < 0 else "val"
    if percentile is None:
        bar = '<span class="bar"><span style="width:0%"></span></span>'
        pct = '<span class="pct">—</span>'
    else:
        shown = _shown_percentile(percentile)
        width = max(0.0, min(100.0, percentile))
        title = _esc(f"{_ordinal(shown)} percentile")
        bar = f'<span class="bar" title="{title}"><span style="width:{width:.1f}%"></span></span>'
        pct = f'<span class="pct" title="{title}">{shown}</span>'
    return (
        '<div class="metric">'
        f'<span class="label">{label} <em>{weight}</em></span>'
        f'<span class="{value_class}">{_fmt_metric(key, value)}</span>'
        f"{bar}{pct}</div>"
    )


def _render_card(stock: dict) -> str:
    metrics = stock.get("metrics") or {}
    bits = [_esc(_pretty_name(str(stock.get("name") or ""))), _esc(stock.get("sector"))]
    if metrics.get("fiscal_year"):
        bits.append(f"FY{int(metrics['fiscal_year'])}")
    money = _fmt_money(metrics.get("revenue"))
    if money:
        bits.append(f"Revenue {money}")
    rows = "".join(_render_metric(stock, key) for key in WEIGHTS)
    used = stock.get("weights") or {}
    rescaled = any(abs(used[key] - WEIGHTS[key]) > 0.011 for key in used)
    note = '<p class="note">Weights rescaled because a figure is missing.</p>' if rescaled else ""
    summary = (stock.get("summary") or "").strip()
    blurb = f'<p class="blurb">{_esc(summary)}</p>' if summary else ""
    return (
        '<article class="card">'
        "<header><div>"
        f'<p class="rank">{int(stock["rank"]):02d}</p>'
        f'<h3>{_esc(stock.get("ticker"))}</h3>'
        f'<p class="sub">{" · ".join(bits)}</p>'
        "</div>"
        '<div class="scorebox">'
        f'<strong>{_fmt_score(stock.get("score"))}</strong><span>score</span>'
        "</div></header>"
        '<p class="breakdown">Score breakdown</p>'
        f"{rows}{note}{blurb}</article>"
    )


def _render_row(stock: dict) -> str:
    metrics = stock.get("metrics") or {}
    ticker = _esc(stock.get("ticker"))
    if stock.get("cik"):
        href = f"https://www.sec.gov/edgar/browse/?CIK={int(stock['cik'])}"
        ticker_html = f'<a href="{href}" target="_blank" rel="noopener">{ticker}</a>'
    else:
        ticker_html = ticker
    error = stock.get("error")
    error_html = f'<div class="err">{_esc(error)}</div>' if error else ""
    note = stock.get("note")
    if note and not error:
        error_html = f'<div class="thin">{_esc(note)}</div>'
    cells = [
        f'<td class="num">{_esc(stock.get("rank"))}</td>',
        f'<td class="ticker">{ticker_html}</td>',
        f'<td><div class="co">{_esc(_pretty_name(str(stock.get("name") or "")))}</div>{error_html}</td>',
        f'<td>{_esc(stock.get("sector"))}</td>',
    ]
    if stock.get("score") is None:
        cells.append('<td class="num muted">—</td>')
    else:
        cells.append(f'<td class="num score">{_fmt_score(stock.get("score"))}</td>')
    for key in WEIGHTS:
        value = metrics.get(key)
        text = _fmt_metric(key, value)
        if value is None:
            cells.append('<td class="num muted">—</td>')
        elif value < 0:
            cells.append(f'<td class="num neg">{text}</td>')
        else:
            cells.append(f'<td class="num">{text}</td>')
    fiscal_year = metrics.get("fiscal_year")
    year = "—" if not fiscal_year else str(int(fiscal_year))
    year_class = "num muted" if year == "—" else "num"
    cells.append(f'<td class="{year_class}">{year}</td>')
    return "<tr>" + "".join(cells) + "</tr>"


def _coverage_line(stocks: list[dict]) -> str:
    readable = [stock for stock in stocks if not stock.get("error")]
    parts = []
    for key in WEIGHTS:
        count = sum(1 for stock in readable if (stock.get("metrics") or {}).get(key) is not None)
        parts.append(f"{METRIC_LABELS[key].lower()} {count}")
    return "Available this run: " + ", ".join(parts) + f", out of {len(readable)} filings read."


def render_html(payload: dict) -> str:
    stocks = payload["stocks"]
    top_n = payload.get("top_n") or 10
    top = [stock for stock in stocks if stock.get("score") is not None][:top_n]
    has_summary = any((stock.get("summary") or "").strip() for stock in top)
    if top:
        if has_summary:
            extra = (
                "Notes under the names are model-written comments on these figures. "
                "They are not a recommendation."
            )
        else:
            extra = (
                "Scores are mechanical. Written comments stay off unless a language-model "
                "key is configured, and they never change the rank."
            )
        cards = "".join(_render_card(stock) for stock in top)
        top_html = f'<p class="lead">{extra}</p><div class="cards">{cards}</div>'
    else:
        top_html = '<p class="lead">No company had enough annual data to score.</p>'

    errors = [stock for stock in stocks if stock.get("error")]
    if errors:
        listed = ", ".join(
            f"{_esc(stock.get('ticker'))} ({_esc(stock.get('error'))})" for stock in errors
        )
        error_html = f'<p class="note">Unread filings: {listed}.</p>'
    else:
        error_html = ""

    weight_rows = "".join(
        "<tr>"
        f"<td>{_esc(METRIC_LABELS[key])}</td>"
        f'<td class="num">{weight * 100:.0f}%</td>'
        "</tr>"
        for key, weight in WEIGHTS.items()
    )
    scored = sum(1 for stock in stocks if stock.get("score") is not None)
    unread = len(errors)
    meta = f"{len(stocks)} companies · {scored} scored · {_esc(_display_date(payload['generated_at']))}"
    if unread:
        meta += f" · {unread} unread"
    title = "Fundamental Stock Screener"
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="description" content="A fundamental ranking of US large and mid caps from SEC EDGAR annual filings.">
<meta name="theme-color" content="#1b4d3e">
<title>{title}</title>
<style>{CSS}</style>
</head>
<body>
<div class="banner"></div>
<div class="wrap">
  <p class="kicker">SEC EDGAR · Annual fundamentals</p>
  <h1>{title}</h1>
  <p class="dek">US large and mid caps ranked from public filings. Growth, margins, and balance-sheet strength, scored as percentiles so the numbers can be compared.</p>
  <p class="meta">{meta}</p>
  <p class="jump"><a href="#top">Top picks</a> · <a href="#ranking">Full list</a> · <a href="#method">Method</a></p>

  <h2 id="top">Top picks</h2>
  {top_html}

  <h2 id="ranking">Full ranking</h2>
  <p class="lead">Every name in the fixed universe. Tickers link to the company’s EDGAR page.</p>
  <div class="table-wrap">
    <table>
      <caption class="sr-only">Full fundamental ranking</caption>
      <thead>
        <tr>
          <th class="num">Rank</th>
          <th>Ticker</th>
          <th>Company</th>
          <th>Sector</th>
          <th class="num" title="Weighted percentile score, 0 to 100">Score</th>
          <th class="num" title="Year-over-year revenue growth">Rev growth</th>
          <th class="num" title="Year-over-year operating income, or net income when operating income is missing">Earn growth</th>
          <th class="num">Gross margin</th>
          <th class="num" title="Cash from operations minus capital expenditures, divided by revenue">FCF margin</th>
          <th class="num" title="Cash minus long-term debt, divided by revenue">Net cash</th>
          <th class="num" title="Fiscal year of the latest annual revenue figure">FY</th>
        </tr>
      </thead>
      <tbody>
        {''.join(_render_row(stock) for stock in stocks)}
      </tbody>
    </table>
  </div>
  {error_html}
  <p class="note">Growth is the change from the prior fiscal year. Margins use the latest year those line items overlap. FY is the year of the latest revenue figure.</p>

  <h2 id="method">Method</h2>
  <div class="method">
    <div>
      <p>Figures come from each company’s latest annual report in the SEC company-facts feed. Quarterly facts and stub periods are ignored. A figure’s year is the year its reporting period ends, and when that year is restated the later filing is kept. Growth is blank unless the latest year and the year before it are both present.</p>
      <p>Each figure becomes a percentile against this universe. Ties share an average rank. When a sector has at least {SECTOR_MIN} companies here, the percentile is half the sector rank and half the universe rank, so a bank is judged partly against banks.</p>
      <p>The score is the weighted sum of the percentiles that exist. A missing figure is dropped and the other weights are rescaled. A company needs at least {MIN_METRICS} figures to receive a score. Ratios that are too far from a plausible margin are treated as missing.</p>
      <p>{_esc(_coverage_line(stocks))}</p>
      <p>Source: SEC EDGAR XBRL company facts. No paid data and no price feed in this version.</p>
    </div>
    <table class="weights">
      <caption class="sr-only">Score weights</caption>
      <tbody>
        {weight_rows}
      </tbody>
    </table>
  </div>
  <p class="note">Earnings growth uses operating income. If that series has no one-year change, it uses net income. Free cash flow is cash from operations minus capital spending (the productive-assets line when that is the capex tag the company files). Net cash is cash plus short-term investments, minus long-term debt. The current portion is added when it is filed for that same year. A newer noncurrent figure is kept when the total debt tag is a year behind. If those tags are missing, debt including lease obligations is used. A ratio more than a year older than revenue is left blank.</p>

  <p class="disclaimer">{_esc(DISCLAIMER)}</p>
  <p class="note foot">Static page generated {_esc(payload.get("generated_at"))}. Regenerated by <code>python3 -m screener</code>.</p>
</div>
</body>
</html>
"""


def write_outputs(directory: Path, payload: dict) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "index.html").write_text(render_html(payload), encoding="utf-8")
    (directory / "ranking.json").write_text(
        json.dumps(_round_numbers(payload), indent=2) + "\n",
        encoding="utf-8",
    )
    (directory / "ranking.csv").write_text(render_csv(payload["stocks"]), encoding="utf-8")
    nojekyll = directory / ".nojekyll"
    if not nojekyll.exists():
        nojekyll.write_text("", encoding="utf-8")
