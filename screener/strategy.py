"""User preferences and hard constraints. All ratios use decimal units."""

from __future__ import annotations

import json
import math
from dataclasses import dataclass, field, fields
from pathlib import Path

from screener.i18n import translate
from screener.score import METRIC_LABELS, MIN_METRICS

METHOD = (
    "Look for sustained revenue growth backed by free cash flow. Compare recent growth "
    "with its longer trend, test margins and debt capacity, and favor higher FCF yields "
    "when comparable market values exist. Discount profit rebounds without sales or cash "
    "support. Treat incomplete evidence as uncertainty."
)
RISK_GUIDANCE = {
    "conservative": "Prioritize recurring cash generation and a strong balance sheet over rapid growth.",
    "balanced": "Balance profitable growth, cash conversion and financial resilience.",
    "aggressive": "Favor accelerating sales and earnings. Accept weaker current cash conversion but flag it.",
}

# Targets by factor, in conservative / balanced / aggressive order.
_TARGETS = {
    "revenue_growth":            (5, 15, 20),
    "earnings_growth":           (5, 10, 20),
    "gross_margin":             (10, 10, 10),
    "fcf_margin":               (25, 20, 10),
    "net_cash_margin":          (20, 10,  5),
    "revenue_cagr_3y":           (5, 10, 10),
    "fcf_floor_3y":             (15, 10,  5),
    "quarterly_revenue_growth":  (5,  5, 10),
    "fcf_yield":                (10, 10, 10),
}
PRESETS = {
    name: {key: targets[index] for key, targets in _TARGETS.items()}
    for index, name in enumerate(("conservative", "balanced", "aggressive"))
}


def _numbers(raw: object, name: str) -> dict[str, float]:
    if not isinstance(raw, dict):
        raise ValueError(f"{name} must be an object keyed by metric")
    result = {}
    for key, value in raw.items():
        if key not in METRIC_LABELS:
            raise ValueError(f"Unknown metric in {name}: {key}")
        if type(value) not in (int, float) or not math.isfinite(value):
            raise ValueError(f"{name}.{key} must be a finite number")
        result[key] = float(value)
    return result


def _names(raw: object, name: str) -> list[str]:
    if not isinstance(raw, list) or not all(isinstance(v, str) and v.strip() for v in raw):
        raise ValueError(f"{name} must be a list of nonempty strings")
    return sorted(set(v.strip().upper() if name == "exclude_tickers" else v.strip() for v in raw))


@dataclass(frozen=True)
class Strategy:
    risk: str = "balanced"
    philosophy: str = ""
    weights: dict = field(default_factory=dict)
    minimums: dict = field(default_factory=dict)
    maximums: dict = field(default_factory=dict)
    include_sectors: list = field(default_factory=list)
    exclude_sectors: list = field(default_factory=list)
    exclude_tickers: list = field(default_factory=list)

    @property
    def factors(self) -> dict[str, float]:
        raw = self.weights or PRESETS[self.risk]
        total = sum(raw.values())
        return {k: raw[k] / total for k in METRIC_LABELS if raw.get(k, 0) > 0}

    def describe(self) -> dict:
        # Public metadata. Free-text preferences stay out of the published settings.
        return {
            "risk": self.risk, "guidance": RISK_GUIDANCE[self.risk],
            "method": METHOD, "has_philosophy": bool(self.philosophy),
            "custom_weights": bool(self.weights),
            "minimums": self.minimums, "maximums": self.maximums,
            "include_sectors": self.include_sectors, "exclude_sectors": self.exclude_sectors,
            "exclude_tickers": self.exclude_tickers,
        }

    def violations(self, row: dict, lang: str = "en") -> list[str]:
        tr = translate(lang)
        reasons = []
        sector = row["sector"].casefold()
        if self.include_sectors and sector not in map(str.casefold, self.include_sectors):
            reasons.append(tr("Sector outside allowlist"))
        if sector in map(str.casefold, self.exclude_sectors):
            reasons.append(tr("Excluded sector"))
        if row["ticker"] in self.exclude_tickers:
            reasons.append(tr("Excluded ticker"))
        for key in sorted(self.minimums.keys() | self.maximums.keys()):
            value = row["metrics"].get(key)
            label = tr(METRIC_LABELS[key])
            if value is None:
                reasons.append(tr("{metric} unavailable").format(metric=label))
            elif value < self.minimums.get(key, -math.inf):
                reasons.append(f"{label} {value:.2%} < {self.minimums[key]:.2%}")
            elif value > self.maximums.get(key, math.inf):
                reasons.append(f"{label} {value:.2%} > {self.maximums[key]:.2%}")
        return reasons


def load_strategy(path: Path | None = None, *, risk=None, philosophy=None) -> Strategy:
    raw = json.loads(path.read_text(encoding="utf-8")) if path else {}
    if not isinstance(raw, dict) or set(raw) - {f.name for f in fields(Strategy)}:
        raise ValueError("Invalid profile. Check the keys against the example in profiles/")
    if risk is not None:
        raw["risk"] = risk
    if philosophy is not None:
        raw["philosophy"] = philosophy
    risk = raw.get("risk", "balanced")
    if not isinstance(risk, str) or risk not in PRESETS:
        raise ValueError("risk must be conservative, balanced or aggressive")
    text = raw.get("philosophy", "")
    if not isinstance(text, str) or len(text) > 4000:
        raise ValueError("philosophy must be a string of up to 4000 characters")
    raw["philosophy"] = text.strip()
    for key in ("minimums", "maximums", "weights"):
        raw[key] = _numbers(raw.get(key, {}), key)
    weights = raw["weights"]
    if weights and (min(weights.values()) < 0 or sum(v > 0 for v in weights.values()) < MIN_METRICS
                    or not math.isfinite(sum(weights.values()))):
        raise ValueError(f"Provide nonnegative weights with at least {MIN_METRICS} positive factors")
    for key, lower in raw["minimums"].items():
        if lower > raw["maximums"].get(key, math.inf):
            raise ValueError(f"Minimum exceeds maximum for {key}")
    for key in ("include_sectors", "exclude_sectors", "exclude_tickers"):
        raw[key] = _names(raw.get(key, []), key)
    if set(map(str.casefold, raw["include_sectors"])) & set(map(str.casefold, raw["exclude_sectors"])):
        raise ValueError("A sector cannot be both included and excluded")
    return Strategy(**raw)
