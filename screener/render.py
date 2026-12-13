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

from screener.i18n import GUIDANCE_ZH, HTML_LANG, METHOD_ZH, translate
from screener.score import METRIC_LABELS, MIN_METRICS, SECTOR_MIN, WEIGHTS
from screener.strategy import Strategy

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
    "revenue_cagr_3y", "fcf_floor_3y", "quarterly_revenue_growth", "quarter_end",
    "free_cash_flow", "market_cap_usd", "market_as_of", "fcf_yield",
    "eligible", "exclusions", "pick_rank", "summary", "risk",
    "strength_metric", "risk_metric", "error",
]

GROWTH_KEYS = {"revenue_growth", "earnings_growth", "revenue_cagr_3y", "quarterly_revenue_growth"}

CSS = """
:root {
  --bg: #f6f6f1;
  --card: #ffffff;
  --ink: #1c1915;
  --muted: #6b645b;
  --faint: #69695f;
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
  font-size: clamp(34px, 6vw, 56px);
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
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 16px;
}
.card {
  background: var(--card);
  border: 1px solid var(--line);
  border-radius: 14px;
  padding: 20px;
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
  grid-template-columns: 1.25fr 1fr;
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
html:lang(zh) body { font-family: system-ui, "PingFang SC", "Microsoft YaHei", sans-serif; }
html:lang(zh) h1, html:lang(zh) .dek, html:lang(zh) .disclaimer { font-family: inherit; }
html:lang(zh) h2 { font-size:14px; letter-spacing:0.04em; }
html:lang(zh) .case, html:lang(zh) .lead, html:lang(zh) .method p { line-height:1.75; }
.mast .language { color:var(--accent); border-left:1px solid var(--line); padding-left:12px; }
nav, .mast { display:flex; flex-wrap:wrap; align-items:center; gap:18px; }
.mast { justify-content:space-between; padding-bottom:16px; border-bottom:1px solid var(--line); }
.mast strong { color:var(--accent); font-size:17px; letter-spacing:-.02em; }
nav { font-size:14px; }
a { text-underline-offset:3px; }
.mast a[aria-current] { color:var(--ink); font-weight:700; text-decoration:none; }
.mast nav[aria-label] { gap:14px; }
@media (max-width: 600px) {
  .mast { gap:12px; }
  .mast nav { width:100%; }
}
.hero { padding:30px 0 16px; }
.flag { background:#e0ede5; color:#164935; font-size:12px; padding:5px 10px; border-radius:4px; }
.context { display:flex; flex-wrap:wrap; align-items:center; gap:10px; color:var(--muted); font-size:13px; }
.overview { display:grid; grid-template-columns:repeat(4,1fr); border-block:1px solid #d7dbd3; padding:16px 0; }
.overview div { font-size:13px; color:#535c55; }
.overview b { display:block; font-size:26px; font-weight:500; color:var(--accent); }
.card .rank { color:var(--accent); font-weight:650; margin-bottom:8px; }
.card header { margin-bottom:18px; }
.card .scorebox strong { font-size:27px; }
.card .scorebox { flex-shrink:0; }
.card h3 { line-height:1.1; }
.case { margin:12px 0; overflow-wrap:anywhere; font-size:15px; }
.case b { font-size:13px; display:block; color:var(--accent); margin-bottom:2px; }
.case.caution b { color:#8b5024; }
summary { color:var(--accent); font-size:13px; font-weight:600; padding:10px 0; cursor:pointer; }
details { border-top:1px solid var(--line); margin-top:14px; }
.lead { color:#534e46; max-width:54rem; font-size:15px; overflow-wrap:anywhere; }
.card .sub { overflow-wrap:anywhere; }
.picked td { background:#f1f8f3; }
td .thin { min-width:145px; }
.table-wrap table { min-width:100%; }
.table-wrap th { white-space:nowrap; }
.table-wrap .co { min-width:135px; }
.table-wrap { max-height:70vh; }
.table-wrap th { position:sticky; top:0; background:#edece4; }
.method { font-size:15px; }
.method table td { font-size:13px; }
.method p { line-height:1.6; }
@media (max-width: 480px) {
  .wrap { padding:18px 14px 36px; }
  .metric { grid-template-columns:minmax(0,1fr) 62px 42px 22px; gap:4px; }
  .card { padding:16px; }
  .overview { grid-template-columns:1fr 1fr; gap:10px; }
  .overview b { font-size:22px; }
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


def _display_date(iso: str, lang: str) -> str:
    try:
        parsed = datetime.fromisoformat(iso)
    except ValueError:
        return iso
    if lang == "zh":
        return f"{parsed.year} 年 {parsed.month} 月 {parsed.day} 日"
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
        "eligible": stock.get("eligible", stock.get("score") is not None),
        "exclusions": stock.get("exclusions", []),
        "pick_rank": stock.get("pick_rank"),
        "summary": stock.get("summary"),
        "risk": stock.get("risk"),
        "strength_metric": stock.get("strength_metric"),
        "risk_metric": stock.get("risk_metric"),
        "note": stock.get("note"),
        "error": stock.get("error"),
    }


def make_payload(stocks: list[dict], generated_at: str, top_n: int, *,
                 strategy: Strategy | None = None, selection: dict | None = None,
                 snapshot: str | None = None, market_date: str | None = None,
                 lang: str = "en") -> dict:
    tr = translate(lang)
    clean = [public_stock(stock) for stock in stocks]
    description = (strategy or Strategy()).describe()
    if lang == "zh":
        description.update(method=METHOD_ZH, guidance=GUIDANCE_ZH[description["risk"]])
        for stock in clean:
            if strategy and stock["exclusions"]:
                stock["exclusions"] = strategy.violations(stock, lang)
            if stock["note"] and stock["score"] is None:
                count = sum(v is not None for v in stock["percentiles"].values())
                stock["note"] = f"仅有 {count} 项可比指标，至少需要 {MIN_METRICS} 项，未评分。"
            if stock["error"]:
                stock["error"] = tr(stock["error"])
    if selection is None:
        for i, stock in enumerate([r for r in clean if r["eligible"]][:top_n], 1):
            stock["pick_rank"] = i
        selection = {"mode": "quantitative", "limitations": tr("Ranked by available fundamentals.")}
    selected = sorted((r for r in clean if r["pick_rank"]), key=lambda r: r["pick_rank"])
    return {
        "generated_at": generated_at,
        "top_n": top_n,
        "universe_size": len(clean),
        "scored": sum(1 for stock in clean if stock.get("score") is not None),
        "source": "SEC EDGAR XBRL company facts",
        "weights": strategy.factors if strategy else WEIGHTS,
        "language": lang,
        "strategy": description,
        "selection": selection,
        "eligible": sum(row["eligible"] for row in clean),
        "picks": [row["ticker"] for row in selected],
        "quant_picks": [row["ticker"] for row in clean if row["eligible"]][:top_n],
        "snapshot": snapshot,
        "market_date": market_date,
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
        values = {**stock, **(stock.get("metrics") or {})}
        values["exclusions"] = " | ".join(stock.get("exclusions", []))
        if values.get("score") is not None:
            values["score"] = round(values["score"], 4)
        # Keep spreadsheet applications from executing model or company text.
        record = {}
        for key in CSV_FIELDS:
            value = _blank(values.get(key))
            if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")):
                value = "'" + value
            record[key] = value
        writer.writerow(record)
    return buffer.getvalue()


def _render_metric(stock: dict, key: str, lang: str) -> str:
    tr = translate(lang)
    metrics = stock.get("metrics") or {}
    value = metrics.get(key)
    percentile = (stock.get("percentiles") or {}).get(key)
    used = stock.get("weights") or {}
    weight = f"{used[key] * 100:.0f}%" if key in used else "—"
    label = _esc(tr(_metric_label(stock, key)))
    value_class = "val neg" if value is not None and value < 0 else "val"
    if percentile is None:
        bar = '<span class="bar"><span style="width:0%"></span></span>'
        pct = '<span class="pct">—</span>'
    else:
        shown = _shown_percentile(percentile)
        width = max(0.0, min(100.0, percentile))
        title = f"第 {shown} 百分位" if lang == "zh" else f"{_ordinal(shown)} percentile"
        bar = f'<span class="bar" title="{title}"><span style="width:{width:.1f}%"></span></span>'
        pct = f'<span class="pct" title="{title}">{shown}</span>'
    return (
        '<div class="metric">'
        f'<span class="label">{label} <em>{weight}</em></span>'
        f'<span class="{value_class}">{_fmt_metric(key, value)}</span>'
        f"{bar}{pct}</div>"
    )


def _render_card(stock: dict, factors: dict, lang: str) -> str:
    tr = translate(lang)
    metrics = stock["metrics"]
    bits = [_pretty_name(stock["name"]), tr(stock["sector"])]
    if metrics.get("fiscal_year"):
        year = int(metrics["fiscal_year"])
        bits.append(f"{year} 财年" if lang == "zh" else f"FY{year}")
    if metrics.get("quarter_end"):
        bits.append(f"{tr('Quarter to')} {metrics['quarter_end']}")
    money = _fmt_money(metrics.get("revenue"))
    if money:
        bits.append(f"{tr('Revenue')} {money}")
    used = stock["weights"]
    rows = "".join(_render_metric(stock, key, lang) for key in factors if key in used)
    skipped = [tr(METRIC_LABELS[key]) for key in factors if key not in used]
    if skipped:
        labels = ("、" if lang == "zh" else ", ").join(skipped)
        notice = tr("Weights rescaled. Unavailable: {metrics}.").format(metrics=labels)
        rows += f'<p class="note">{_esc(notice)}</p>'
    cases = []
    for field, evidence, title in (("summary", "strength_metric", "Why it fits"),
                                   ("risk", "risk_metric", "What to check")):
        if not stock.get(field):
            continue
        title = tr(title)
        key = stock.get(evidence)
        if key:
            title += f" · {tr(_metric_label(stock, key))} {_fmt_metric(key, metrics[key])}"
        style = "case" if field == "summary" else "case caution"
        cases.append(f'<p class="{style}"><b>{_esc(title)}</b>{_esc(stock[field])}</p>')
    expanded = "" if cases else " open"
    position = f"入选第 {stock['pick_rank']} 名" if lang == "zh" else f"Pick {stock['pick_rank']:02d}"
    return (
        f'<article class="card" id="pick-{stock["pick_rank"]}">'
        "<header><div>"
        f'<p class="rank">{position} &nbsp;·&nbsp; {tr("Quant")} #{stock["rank"]}</p>'
        f'<h3>{_esc(stock["ticker"])}</h3><p class="sub">{_esc(" · ".join(bits))}</p>'
        '</div><div class="scorebox">'
        f'<strong>{_fmt_score(stock["score"])}</strong><span>{tr("Quant score")}</span>'
        "</div></header>" + "".join(cases) +
        f'<details{expanded}><summary>{tr("Score breakdown")}</summary>'
        f'<p class="note">{tr("Factor and weight · Value · Percentile")}</p>{rows}</details></article>'
    )


def _render_row(stock: dict, factors: list[str], lang: str) -> str:
    tr = translate(lang)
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
    if stock["exclusions"]:
        error_html += f'<div class="thin">{_esc(" · ".join(stock["exclusions"]))}</div>'
    position = stock["pick_rank"]
    pick = f'<a href="#pick-{position}">#{position}</a>' if position else "—"
    cells = [
        f'<td class="num">{pick}</td>',
        f'<td class="num">{stock["rank"] if stock["score"] is not None else "—"}</td>',
        f'<td class="ticker">{ticker_html}</td>',
        f'<td><div class="co">{_esc(_pretty_name(str(stock.get("name") or "")))}</div>{error_html}</td>',
        f'<td>{_esc(tr(stock.get("sector")))}</td>',
    ]
    if stock.get("score") is None:
        cells.append('<td class="num muted">—</td>')
    else:
        cells.append(f'<td class="num score">{_fmt_score(stock.get("score"))}</td>')
    for key in factors:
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
    return ('<tr class="picked">' if position else "<tr>") + "".join(cells) + "</tr>"


def _rules(strategy: dict, lang: str) -> str:
    tr = translate(lang)
    rules = []
    for key, label in (("include_sectors", "Only"), ("exclude_sectors", "Exclude"),
                       ("exclude_tickers", "Exclude")):
        if strategy[key]:
            names = strategy[key] if key == "exclude_tickers" else list(map(tr, strategy[key]))
            rules.append(tr(label) + " " + ("、" if lang == "zh" else ", ").join(names))
    for key, op in (("minimums", "≥"), ("maximums", "≤")):
        for factor, value in strategy[key].items():
            rules.append(f"{tr(METRIC_LABELS[factor])} {op} {value:.2%}")
    return " · ".join(rules)


def _example_links(risk: str, lang: str, primary: str) -> str:
    tr = translate(lang)
    other = "en" if lang == "zh" else "zh"

    def url(name, code):
        return f"{name}.html" if code == primary else f"{name}.{code}.html"

    pages = {"balanced": ("index", "Balanced"), "conservative": ("defensive", "Defensive"),
             "aggressive": ("growth", "Growth")}
    links = []
    for key, (name, label) in pages.items():
        current = ' aria-current="page"' if key == risk else ""
        links.append(f'<a href="{url(name, lang)}"{current}>{tr(label)}</a>')
    alternate = url(pages[risk][0], other)
    language = "中文" if other == "zh" else "English"
    links.append(f'<a class="language" href="{alternate}" hreflang="{HTML_LANG[other]}">{language}</a>')
    return f'<nav aria-label="{tr("Sample strategies")}">' + "".join(links) + '</nav>'


def _method_text(lang: str, valuation: str) -> str:
    if lang == "zh":
        return f"""<p>每项指标按有数据的公司计算百分位。若同一行业至少有 {SECTOR_MIN} 家公司成功读取财报，行业内和全股票池的百分位各占一半。至少有 {MIN_METRICS} 项加权指标才会评分。缺失指标的权重按比例分配给其他可用指标。</p>
      <p>评分后再执行硬性筛选。若缺少门槛要求的数据，该公司无法通过筛选。在 AI 模式下，模型会从所有合格公司中选股并决定研究顺序，量化评分保持不变。AI 判断可能有误。</p>
      <p>年度数据来自 10-K 年报。利润增长优先采用营业利润，无法计算时改用净利润。自由现金流为经营现金流减去资本开支。净现金包括短期投资，并扣除财报列示的长期债务。</p>
      <p>季度营收增速取年报期末之后最近一个 10-Q 单季数据，与上年同期比较。近三年最低自由现金流率需要连续三年数据。{_esc(valuation)}</p>"""
    return f"""<p>Each factor gets a percentile among all companies with data. For sectors with at least
      {SECTOR_MIN} readable companies, sector and overall percentiles count equally.
      The score averages available factors with weights rescaled to 100%.
      A company needs at least {MIN_METRICS} weighted factors.</p>
      <p>Hard filters apply after scoring. Missing required values fail the filter.
      In AI mode the reviewer can select from every eligible company and reorder the shortlist.
      Research judgments can be wrong. The numerical score stays independent.</p>
      <p>Annual figures use 10-K filings. Earnings growth uses operating income or, if unavailable,
      net income. Free cash flow is operating cash flow less capital spending.
      Net cash includes short-term investments and deducts tagged long-term debt.</p>
      <p>Quarterly growth uses a newer standalone 10-Q quarter compared with the prior year.
      The three-year cash margin floor requires all three years. {_esc(valuation)}</p>"""


def render_html(payload: dict) -> str:
    lang = payload.get("language", "en")
    tr = translate(lang)
    stocks = payload["stocks"]
    strategy = payload["strategy"]
    selection = payload["selection"]
    source = {"live": "AI review", "imported": "Imported review", "demo": "Saved AI example",
              "quantitative": "Quantitative only", "empty": "No eligible companies"}[selection["mode"]]
    source = tr(source)
    if selection.get("model"):
        source += " · " + selection["model"]
    if strategy["has_philosophy"]:
        source += " · " + tr("Custom philosophy")
    as_of = payload["snapshot"] or payload["generated_at"]
    stamp = tr("Sample data" if payload["snapshot"] else "Generated") + " · " + _display_date(as_of, lang)
    weights = payload["weights"]
    coverage = {k: sum(s["metrics"].get(k) is not None for s in stocks) for k in weights}
    columns = [k for k in weights if coverage[k]]
    heads = "".join(f'<th class="num">{_esc(tr(METRIC_LABELS[k]))}</th>' for k in columns)
    weight_rows = "".join(
        f'<tr><td>{_esc(tr(METRIC_LABELS[k]))}</td><td class="num">{weight:.1%}</td>'
        f'<td class="num">{coverage[k]}</td></tr>' for k, weight in weights.items()
    )
    top = sorted((s for s in stocks if s["pick_rank"]), key=lambda s: s["pick_rank"])
    cards = "".join(_render_card(stock, weights, lang) for stock in top)
    if not payload["scored"]:
        cards = "<p>" + tr("No company had enough annual data to score.") + "</p>"
    stats = ((len(stocks), "Companies"), (payload["scored"], "Scored"),
             (payload["eligible"], "Eligible"), (len(top), "Selected"))
    summary = "".join(f"<div><b>{count}</b>{tr(label)}</div>" for count, label in stats)
    names = {"balanced": "Balanced growth", "conservative": "Financial resilience",
             "aggressive": "High growth"}
    title = tr(names[strategy["risk"]])
    rules = _rules(strategy, lang)
    active = f'<p class="meta">{_esc(rules)}</p>' if rules else ""
    if strategy["custom_weights"]:
        active += f'<p class="meta">{tr("Custom factor weights")}</p>'
    if payload["market_date"]:
        valuation = tr("Annual FCF yield uses the supplied market caps dated {date}.").format(
            date=payload["market_date"])
    else:
        valuation = tr("Market values unavailable. Valuation was not scored.")
    additions = [t for t in payload["picks"] if t not in payload["quant_picks"]]
    omissions = [t for t in payload["quant_picks"] if t not in payload["picks"]]
    changes = []
    separator = "、" if lang == "zh" else ", "
    if additions:
        changes.append(tr("Added") + " " + separator.join(additions))
    if omissions:
        changes.append(tr("Left out") + " " + separator.join(omissions))
    relative = ""
    if changes:
        intro = tr("Compared with the top eligible quantitative scores")
        relative = f'<p class="note">{intro} · {_esc(" · ".join(changes))}</p>'
    comparison = ""
    if payload.get("examples"):
        comparison = _example_links(strategy["risk"], lang, payload.get("primary_lang", lang))
    if lang == "zh":
        table_hint = "入选名次显示最终顺序。点击股票代码可查看 SEC 财报，公司名称下方会注明未通过筛选或未评分的原因。"
        disclaimer = "本项目仅用于演示如何分析公开财报，不构成投资建议。评分高低不代表买卖建议。"
    else:
        table_hint = ("The pick column shows the final order. Tickers link to SEC filings. "
                      "Exclusions and scoring gaps appear below the company name.")
        disclaimer = DISCLAIMER
    return f"""<!DOCTYPE html>
<html lang="{HTML_LANG[lang]}">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="theme-color" content="#1b4d3e">
<title>{title} · {tr("AI Stock Screener")}</title>
<style>{CSS}</style>
</head>
<body>
<div class="banner"></div>
<main class="wrap">
  <div class="mast"><strong>{tr("AI Stock Screener")}</strong>{comparison}
    <nav><a href="#top">{tr("Shortlist")}</a><a href="#ranking">{tr("All companies")}</a><a href="#method">{tr("Method")}</a></nav>
  </div>
  <header class="hero">
    <div class="context"><span class="flag">{_esc(source)}</span> {_esc(stamp)} · SEC EDGAR</div>
    <h1>{title}</h1>
    <p class="dek">{_esc(strategy["guidance"])}</p>
{active}
  </header>
  <div class="overview">{summary}</div>
  <h2 id="top">{tr("Research shortlist")}</h2>
  <p class="lead">{_esc(selection["limitations"])}</p>
{relative}
  <div class="cards">{cards}</div>
  <h2 id="ranking">{tr("All companies · Quantitative rank")}</h2>
  <p class="lead">{table_hint}</p>
  <div class="table-wrap" tabindex="0">
    <table>
      <caption class="sr-only">{tr("Quantitative ranking and final selection")}</caption>
      <thead><tr>
        <th>{tr("Pick")}</th><th>{tr("Rank")}</th><th>{tr("Ticker")}</th><th>{tr("Company")}</th><th>{tr("Sector")}</th>
        <th class="num">{tr("Score")}</th>{heads}<th>{tr("FY")}</th>
      </tr></thead>
      <tbody>{''.join(_render_row(stock, columns, lang) for stock in stocks)}</tbody>
    </table>
  </div>
  <h2 id="method">{tr("Selection method")}</h2>
  <div class="method">
    <div>
      <p>{_esc(strategy["method"])}</p>
      {_method_text(lang, valuation)}
    </div>
    <table class="weights">
      <thead><tr><th>{tr("Factor")}</th><th class="num">{tr("Target")}</th><th class="num">{tr("Available")}</th></tr></thead>
      <tbody>{weight_rows}</tbody>
    </table>
  </div>
  <p class="disclaimer">{_esc(disclaimer)}</p>
  <p class="note foot">{tr("Report generated")} {_esc(payload["generated_at"])} · {tr("Research use only")}</p>
</main>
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
