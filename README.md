# AI Stock Screener

用公开财报做美股初筛，再由 AI 根据投资理念比较**所有合格公司**，给出研究顺序、入选依据和待核实风险。默认策略看重有现金流支撑的增长。可以只选择风险偏好，也可以自定义行业范围、财务门槛、因子权重和投资理念。

**直接看示例**　[均衡](docs/index.zh.html) · [防守](docs/defensive.zh.html) · [成长](docs/growth.zh.html) · [English](docs/index.html)

## Try it offline

Python 3.11+ is recommended. The implementation uses the standard library.

```bash
python3 -m screener --demo
open reports/latest/index.html  # macOS
```

报告默认使用英文。加上 `--lang zh` 可生成简体中文报告，完整 Demo 也可以在页面顶部直接切换语言。

```bash
python3 -m screener --demo --lang zh
open reports/latest/index.html
```

Use `--lang en` (default) or `--lang zh` for the report and AI review. The full demo has a language switch that preserves the selected strategy. For a fresh screen, select the language at run time. Ticker symbols, company names and CSV/JSON field names stay unchanged. Use the same language for `--request` and `--review`. Imported prose displays as supplied. If you exported a review request before language support was added, export it again.

The sample uses a frozen SEC snapshot from 5 December 2026 UTC. The three examples use saved reviews prepared with Codex on the same data. The demo never contacts a provider unless you explicitly use `--ai required`. You can compare the three strategies using the links at the top of the default report.

| Example | Hard screens | Eligible | First three from the saved review |
| --- | --- | ---: | --- |
| Balanced | At least three scored factors | 68 | NVDA, META, AMD |
| [Defensive](profiles/defensive.json) | Exclude financials, FCF margin ≥ 10%, net cash / sales ≥ −25% | 18 | META, GOOGL, MSFT |
| [Growth](profiles/growth.json) | Sales growth ≥ 15%, FCF margin ≥ 0%, plus a Chinese investment philosophy | 12 | NVDA, AMD, LLY |

The original snapshot covers 73 companies and five annual factors. The three-year, quarterly and valuation fields are absent in this sample. The scores use the available factors only. These examples illustrate how a preference changes the shortlist. Performance has not been tested.

## Run a fresh screen

Set `SEC_USER_AGENT` to an application name and your contact email for [SEC EDGAR](https://www.sec.gov/search-filings/edgar-application-programming-interfaces). Set `XAI_API_KEY` in the environment to enable automatic AI selection. Keep credentials outside this repository.

```bash
export SEC_USER_AGENT="MyScreener me@example.com"
python3 -m screener
python3 -m screener --risk aggressive --top 5 --ai required --lang zh \
  --philosophy "我能接受短期盈利波动，更看重增长能否由自身现金流支撑。"
python3 -m screener --profile profiles/defensive.json --output reports/defensive
```

The live AI path makes one [xAI Responses API](https://docs.x.ai/developers/quickstart) request with a [structured response](https://docs.x.ai/developers/model-capabilities/text/structured-outputs). The default model is `grok-4.7`. Override it with `XAI_MODEL`. Your provider may charge for this call. The request contains financial data for all eligible companies, the strategy settings and the free-text philosophy. Keep personal account details out of the prompt.

| Setting | Behavior |
| --- | --- |
| `--ai auto` (default) | A live screen uses the configured key. Without a key it produces a clearly labeled quantitative screen if no free text needs interpreting. |
| `--ai required` | Require a new model review. Missing credentials, API errors and invalid responses fail the run. |
| `--ai off` or `--no-summary` | Quantitative selection only. Free-text philosophies require an AI review. |
| `--demo` | Use local facts. The three bundled profiles can replay their saved reviews for up to 10 picks. Other profiles follow the keyless rules unless you explicitly request a new review. |
| `--request FILE` / `--review FILE` | Export a review request or import a matching response without calling xAI. |

A failed model call never falls back to a list labeled as AI. A valid review may leave slots empty if the evidence does not support the mandate. If no stocks pass the hard filters, the report lists the exclusions and skips the model.

### Use Codex or ChatGPT without an API key

You can ask an agent in this repository to handle the full workflow. For example:

> 使用 profiles/growth.json 选股。用 --request 导出候选，按请求中的投资理念和财务数据独立评审全部合格公司，按 response_schema 保存 JSON，再用 --review 导入并生成报告。不要调用外部模型 API。

To run each step manually, export the request, give the file to a model, and save only its JSON response as `reports/review.json`.

```bash
python3 -m screener --demo --profile profiles/growth.json --request reports/request.json
# Ask the model to follow instructions in request.json and return only the specified JSON.
python3 -m screener --demo --profile profiles/growth.json --review reports/review.json
```

Omit `--demo` from both commands to use SEC downloads. Keep data and profile options unchanged. A matching request ID prevents accidental reuse after a change to the inputs. The ID checks consistency. It cannot authenticate the reviewer. Imported and live results undergo the same checks for eligible tickers, duplicates, count, explanations and cited metric availability. These checks cannot verify every claim in prose.

## Customize your investment approach

Copy a profile to `profiles/local.json`, which is ignored by Git. All fields are optional. Use decimal ratios, so `0.15` means 15%. Reserve hard requirements for structured filters. Free text guides comparative judgment and can express preferences in Chinese or English.

```json
{
  "risk": "balanced",
  "philosophy": "优先选择高毛利、现金流充足的长期复利企业。区分收入驱动的增长和低基数带来的利润反弹。",
  "include_sectors": ["Technology", "Healthcare", "Communication"],
  "exclude_tickers": ["EXAMPLE"],
  "minimums": {"fcf_margin": 0.1, "net_cash_margin": -0.3},
  "maximums": {"revenue_growth": 1.5}
}
```

- `--risk` and `--philosophy` override their corresponding JSON fields. Risk sets a factor mix and review guidance about business risk. It does not estimate stock volatility or maximum drawdown.
- `include_sectors`, `exclude_sectors` and `exclude_tickers` narrow eligibility. Use sector names from your universe. A missing value fails a required minimum or maximum. Thresholds include equality.
- Optional `weights` **replaces** the preset mix. Supply at least three positive weights using the keys below, for example `{"revenue_growth": 3, "fcf_margin": 5, "net_cash_margin": 2}`. Weights are normalized. Omitted factors do not contribute to the quantitative score but can still inform review and filters.
- `--universe my-list.json` accepts a list of ticker and sector objects in the format of [data/universe.json](data/universe.json). `--tickers AAPL,MSFT,NVDA` restricts that list before ranking and changes the comparison set. Profile exclusions apply **after** quantitative ranking so that peer scores remain comparable.
- `--top N` caps the shortlist, with a default of 10. `--cache PATH` changes the 24-hour cache location. `--refresh` bypasses cached SEC responses.

## How the screen works

The default method looks for companies whose sales growth translates into cash, checks for weak years, and considers funding risk. Higher values rank better for every factor. The following percentages are research assumptions and have not been optimized or backtested.

| Factor | Conservative | Balanced | Aggressive | Definition |
| --- | ---: | ---: | ---: | --- |
| `revenue_growth` | 5 | 15 | 20 | Latest annual sales growth |
| `earnings_growth` | 5 | 10 | 20 | Operating income growth, with net income as a fallback |
| `gross_margin` | 10 | 10 | 10 | Gross profit / sales, with cost of revenue as a fallback |
| `fcf_margin` | 25 | 20 | 10 | Operating cash flow less capital spending, divided by sales |
| `net_cash_margin` | 20 | 10 | 5 | Cash and short-term investments less tagged long-term debt, divided by sales |
| `revenue_cagr_3y` | 5 | 10 | 10 | Annualized revenue growth over three years, requiring positive endpoints |
| `fcf_floor_3y` | 15 | 10 | 5 | Lowest FCF margin over three consecutive years |
| `quarterly_revenue_growth` | 5 | 5 | 10 | Most recent standalone 10-Q quarter after the annual period, versus a comparable prior-year quarter |
| `fcf_yield` | 10 | 10 | 10 | Latest annual free cash flow / user-supplied market capitalization |

The program reads US GAAP facts in USD. Annual observations use 10-K and 10-K/A filings. The period end identifies the financial year for comparisons, and the revenue filing supplies the displayed fiscal label. Restatements take precedence within each tag. Live annual margins and profit growth must align with the latest revenue year. Growth uses the absolute prior value as the denominator, so a recovery from losses can look unusually strong.

Each factor is a percentile of available observations. Ties share their average position. For sectors with at least four readable companies, the sector and universe percentiles count equally. A score needs at least three available weighted factors. Missing factors drop out and the remaining weights scale to 100% for that company.

The model compares **all eligible companies**, including those below the top quantitative scores. It chooses the research order, gives the case for each company, and specifies a risk or follow-up question. The report shows the exact financial figures beside the model's reasoning and highlights additions to and omissions from the quantitative shortlist.

### Include valuation

Pass `--market-caps caps.csv` with one date and positive USD equity market caps. The following row is illustrative.

```csv
ticker,market_cap_usd,as_of
EXAMPLE,10000000000,2026-12-01
```

The report shows the input date. Use current, comparable values across the universe. No price feed is bundled. Without a matching cap and verified annual FCF, yield is unavailable. Make yield a required minimum if every pick must have valuation data. This is a single valuation metric and does not replace a forward model.

## Reports and tests

Reports default to `reports/latest/` to keep personal runs out of the public demo. `index.html` opens locally. `ranking.json` includes the strategy, review mode, ordered `picks`, `quant_picks`, financial observations, percentiles and effective weights. The full `stocks` array and `ranking.csv` remain in quantitative `rank` order. Sort by `pick_rank` to see the shortlist. The reports omit the raw philosophy, but filters and model commentary can reveal preferences. Review before sharing. Exported requests contain the raw text.

```bash
python3 -m unittest discover
python3 -m screener --demo --output docs
```

The second command rebuilds the static examples for GitHub Pages. No backend or browser API key is needed.

## Limitations

The included universe is a hand-picked sample. Companies use different filing tags, fiscal calendars and definitions of debt. Banks often lack comparable cash-flow and gross-margin fields. Extreme margins are discarded. One year of profit growth can reflect a loss recovery. Quarterly data is an additional signal with gaps around year-end. This version has no trailing-twelve-month reconstruction, price history, consensus forecasts, news feed, backtest or automatic schedule. A full universe must fit in a single model request. Scores and AI judgments are intended for research only. This project does not provide investment advice.

MIT license.

## Author

Built by Pengfei Tan, ex-Amazon Senior SDE. [LinkedIn](https://www.linkedin.com/in/pengfei-tan/)
