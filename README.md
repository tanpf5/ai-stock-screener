美股基本面选股器（教学示例，非投资建议）

# Fundamental Stock Screener

A small, public ranking of US large and mid caps built only from free SEC EDGAR filings. It reads annual XBRL facts, scores each company on growth, margins, and the balance sheet, and writes a static page you can open locally or publish with GitHub Pages.

Not investment advice.

## What it does

- Downloads [SEC company facts](https://data.sec.gov/api/xbrl/companyfacts) for a fixed list of 73 US large and mid caps in `data/universe.json`.
- Keeps annual 10-K figures: revenue growth, operating-income growth (net income if operating income is missing), gross margin, free-cash-flow margin, and net cash divided by revenue.
- Turns those figures into percentiles so a margin and a growth rate can sit on one scale. Sectors with at least four names are scored half against their sector and half against the full list.
- Writes `docs/index.html`, `docs/ranking.json`, and `docs/ranking.csv`.
- Optionally asks the Grok API for a two- or three-sentence note on each top pick. That step stays off unless `XAI_API_KEY` is set, and the notes never change the rank.

No API key, paid feed, or price source is required to produce the ranking.

## Method and scoring

| Piece | Weight | Definition |
| --- | ---: | --- |
| Revenue growth | 25% | Change from the prior fiscal year to the latest |
| Earnings growth | 25% | Same change in operating income, or net income if that one-year change is missing |
| Gross margin | 15% | Gross profit divided by revenue. If gross profit is missing, revenue minus cost of revenue |
| Free cash flow margin | 20% | Cash from operations minus capital expenditures, divided by revenue |
| Net cash / revenue | 15% | Cash minus long-term debt, divided by revenue |

Cash is cash and equivalents plus short-term investments. When a company files those as separate tags, they are added. Debt is the current portion of long-term debt plus the noncurrent portion when both are reported for the same year; otherwise it is the single long-term debt tag. If that total stops a year before the noncurrent tag, the newer noncurrent figure is used. If neither tag is filed, the long-term debt and lease-obligations total is used. Other borrowings can be missed. Capital spending is the property-and-equipment line, or the productive-assets line when that is the capex tag the company files. A figure’s year is the year its reporting period ends, so a prior-year column in the latest 10-K is kept, and a later filing replaces an earlier one for that same year. Growth is blank unless the latest year and the year before it are both present. A ratio more than a year older than revenue is dropped. Quarterly rows and periods that are not about a year long are ignored. Claim costs at an insurer are not treated as a gross margin.

Each available figure is a percentile from 0 to 100. Ties share an average rank. If the company’s sector has at least four names in this list, the percentile is the average of the within-sector rank and the full-list rank. The score is the weighted sum of the percentiles that exist. Missing figures are dropped and the remaining weights are rescaled. A company needs at least three figures to receive a score. A ratio that is far outside a plausible margin is treated as missing rather than allowed to dominate the rank.

A score near 80 means the company sits near the top of **this** list after those weights. It is a rank inside the universe, not a standalone measure of quality.

Sectors in the config file are approximate buckets for that peer rank, not an official classification.

## How to run

Python 3.11 or newer. The standard library is enough.

```bash
python3 -m unittest discover
python3 -m screener
```

If the `python` command on your machine is Python 3.11 or newer, you can use that name instead of `python3`.

The first run downloads one company-facts file per ticker and caches it in `cache/`. Expect a few minutes. Later runs reuse the cache. Open `docs/index.html` when it finishes.

Set a proper SEC user agent before a real run. The SEC asks for an application name and a contact email:

```bash
SEC_USER_AGENT="Your Name you@email.com" python3 -m screener
```

The script waits between requests so it stays under the SEC’s published rate guidance.

Optional written notes for the top 10, using the xAI chat-completions API (`grok-3` by default):

```bash
XAI_API_KEY=your_key python3 -m screener
```

Override the model with `XAI_MODEL` if you want a different one. `--no-summary` skips the call even when the key is present. `--tickers AAPL,MSFT` scores a subset. `--refresh` ignores the cache.

To publish the page, enable GitHub Pages on the `docs/` folder of the main branch. The page is one HTML file with no backend.

## Sample output

Generated page: [docs/index.html](docs/index.html). Machine-readable copies: [docs/ranking.json](docs/ranking.json) and [docs/ranking.csv](docs/ranking.csv).

Top 10 from the committed run (5 December 2026). A dash means that figure was missing, so its weight was rescaled across the figures that exist.

| Rank | Ticker | Company | Sector | Score | Rev growth | Earn growth | Gross margin | FCF margin | Net cash | FY |
|------|--------|---------|--------|------:|-----------:|------------:|-------------:|-----------:|---------:|---:|
| 1 | NVDA | Nvidia Corp | Technology | 88.0 | +65.5% | +60.1% | 71.1% | 44.8% | 1.0% | 2026 |
| 2 | META | Meta Platforms, Inc. | Communication | 84.4 | +22.2% | +20.0% | 82.0% | 22.9% | 11.4% | 2025 |
| 3 | NOW | Servicenow, Inc. | Technology | 81.5 | +20.9% | +33.7% | 77.5% | 34.5% | — | 2025 |
| 4 | BKNG | Booking Holdings Inc. | Consumer Discretionary | 80.3 | +13.4% | +16.8% | — | 33.8% | -5.7% | 2025 |
| 5 | AVGO | Broadcom Inc. | Technology | 76.0 | +23.9% | +89.3% | 67.8% | 42.1% | -71.7% | 2025 |
| 6 | AMD | Advanced Micro Devices Inc | Technology | 76.0 | +34.3% | +94.4% | 49.5% | 19.4% | 21.2% | 2025 |
| 7 | ADBE | Adobe Inc. | Technology | 74.9 | +10.5% | +29.1% | 89.3% | 41.4% | 1.6% | 2025 |
| 8 | LLY | Eli Lilly and Company | Healthcare | 74.6 | +44.7% | +94.9% | 83.0% | 13.8% | -51.6% | 2025 |
| 9 | GE | General Electric Company | Industrials | 72.5 | +18.5% | +10.8% | — | 15.8% | — | 2025 |
| 10 | MSFT | Microsoft Corp | Technology | 72.4 | +17.8% | +20.8% | 67.9% | 20.2% | 11.0% | 2026 |

Regenerate the files with `python3 -m screener` after new 10-Ks are filed. The committed page is a snapshot.

## Limitations

- The universe is a fixed list of 73 names, not the whole US market.
- Scores use the latest annual report, so they lag the calendar and ignore quarters.
- XBRL tags differ by company. Several large banks report revenue and earnings growth but not a gross margin or a free-cash-flow margin in the tags this screen uses, so they stay in the list and are left unscored. A financial company that does clear the three-figure bar is best read against other financials.
- Debt is long-term debt as tagged. It is not a full credit analysis.
- This version has no price feed, so it has no valuation multiple and no technical score. The rank is fundamentals only.
- Percentiles describe this small list. A leader here can be ordinary in a larger universe.
- Implausible ratios are dropped. A real but extreme figure can be dropped with them.
- Optional Grok notes are commentary on the extracted figures. They are not a separate valuation.

## Planned v2

v2 is a backtest. The plan is to freeze historical scores and compare them with subsequent returns, so the ranking can be judged by evidence rather than by how reasonable it looks.

## Disclaimer

Not investment advice. This project is an educational example of reading public filings. A high score is not a recommendation to buy, and a low score is not a recommendation to sell. Do your own research.

MIT license. SEC data is used under the SEC’s fair-access policy: identify your client with `SEC_USER_AGENT` and keep the request rate modest.

## Author

Built by Pengfei Tan, ex-Amazon Senior SDE. [LinkedIn](https://www.linkedin.com/in/pengfei-tan/)
