"""Optional 2–3 sentence notes from the Grok API.

Off unless XAI_API_KEY is set. A failure to summarize never changes the rank.
"""

from __future__ import annotations

import json
import os
import sys
import urllib.request

API_URL = "https://api.x.ai/v1/chat/completions"
DEFAULT_MODEL = "grok-3"


def _fmt(value: float | None, money: bool = False) -> str:
    if value is None:
        return "n/a"
    if money:
        return f"{value:.0f}"
    return f"{value:.3f}"


def _prompt(stock: dict) -> str:
    metrics = stock.get("metrics") or {}
    basis = metrics.get("earnings_basis") or "n/a"
    return "\n".join(
        [
            f"{stock.get('name')} ({stock.get('ticker')}), sector {stock.get('sector')}.",
            f"Composite fundamental score: {stock.get('score'):.1f} out of 100.",
            f"Fiscal year: {metrics.get('fiscal_year')}.",
            f"Revenue: {_fmt(metrics.get('revenue'), money=True)}.",
            f"Revenue growth: {_fmt(metrics.get('revenue_growth'))}.",
            f"Earnings growth ({basis}): {_fmt(metrics.get('earnings_growth'))}.",
            f"Gross margin: {_fmt(metrics.get('gross_margin'))}.",
            f"Free cash flow margin: {_fmt(metrics.get('fcf_margin'))}.",
            f"Net cash / revenue: {_fmt(metrics.get('net_cash_margin'))}.",
            "Write 2 or 3 sentences on these figures only.",
            "Name one stronger figure and one weaker or missing figure.",
            "Do not recommend buying or selling, and do not invent a price target.",
        ]
    )


def _complete(key: str, model: str, prompt: str) -> str:
    body = json.dumps(
        {
            "model": model,
            "temperature": 0.2,
            "messages": [
                {
                    "role": "system",
                    "content": (
                        "You write brief, cautious notes on fundamental stock data. "
                        "Use only the numbers provided. Two or three sentences. "
                        "No buy or sell recommendation and no price target."
                    ),
                },
                {"role": "user", "content": prompt},
            ],
        }
    ).encode()
    request = urllib.request.Request(
        API_URL,
        data=body,
        headers={
            "Authorization": f"Bearer {key}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=45) as response:
        payload = json.loads(response.read().decode())
    text = str(payload["choices"][0]["message"]["content"]).strip()
    if len(text) > 700:
        text = text[:700].rsplit(" ", 1)[0].rstrip() + "…"
    return text


def add_summaries(picks: list[dict]) -> None:
    """Fill summary on each pick when XAI_API_KEY is set."""
    key = os.environ.get("XAI_API_KEY", "").strip()
    if not key:
        print("Grok summaries off (XAI_API_KEY not set).")
        return
    model = os.environ.get("XAI_MODEL", DEFAULT_MODEL).strip() or DEFAULT_MODEL
    print(f"Writing {len(picks)} Grok summaries with {model}.")
    for pick in picks:
        ticker = pick.get("ticker", "?")
        try:
            pick["summary"] = _complete(key, model, _prompt(pick))
        except Exception as exc:
            message = str(exc)
            if key in message:
                message = "request failed"
            print(f"Summary skipped for {ticker}: {message}", file=sys.stderr)
            pick["summary"] = None
