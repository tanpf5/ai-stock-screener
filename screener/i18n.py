"""Bilingual labels for the report. Identifiers and source data stay unchanged."""

from __future__ import annotations

LANGUAGES = {"en": "English", "zh": "Simplified Chinese"}
HTML_LANG = {"en": "en", "zh": "zh-CN"}

_ZH = {
    "AI Stock Screener": "AI 选股器",
    "Sample strategies": "示例策略",
    "Balanced": "均衡型", "Defensive": "防守型", "Growth": "成长型",
    "Balanced growth": "均衡成长", "Financial resilience": "稳健防守", "High growth": "高成长",
    "AI review": "AI 评审", "Imported review": "已导入的评审",
    "Saved AI example": "AI 评审示例", "Quantitative only": "纯量化选股",
    "No eligible companies": "没有符合条件的公司",
    "Custom philosophy": "自定义投资理念", "Custom factor weights": "自定义因子权重",
    "Generated": "生成日期", "Sample data": "示例数据",
    "Shortlist": "入选名单", "All companies": "全部公司", "Method": "选股方法",
    "Companies": "股票池", "Scored": "已评分", "Eligible": "符合条件", "Selected": "最终入选",
    "Research shortlist": "入选名单",
    "Compared with the top eligible quantitative scores": "与通过筛选的量化前列公司相比",
    "Added": "新增", "Left out": "未入选",
    "Pick": "入选名次", "Quant": "量化排名", "Quant score": "量化评分",
    "Why it fits": "入选理由", "What to check": "风险与待核实事项",
    "Score breakdown": "评分明细", "Factor and weight · Value · Percentile": "指标及权重 · 指标值 · 百分位",
    "Quarter to": "季度截至", "Revenue": "营收",
    "Weights rescaled. Unavailable: {metrics}.": "因缺少{metrics}，已按比例调整其余指标的权重。",
    "All companies · Quantitative rank": "全部公司 · 量化排名",
    "Quantitative ranking and final selection": "量化排名与最终入选结果",
    "Rank": "量化排名", "Ticker": "股票代码", "Company": "公司", "Sector": "行业",
    "Score": "评分", "FY": "财年", "Factor": "指标", "Target": "目标权重",
    "Available": "有数据的公司数", "Selection method": "选股方法",
    "Only": "仅限", "Exclude": "排除",
    "Revenue growth": "营收增长率", "Earnings growth": "利润增长率",
    "Net income growth": "净利润增长率", "Operating income growth": "营业利润增长率",
    "Gross margin": "毛利率", "Free cash flow margin": "自由现金流率",
    "Net cash / revenue": "净现金 / 营收", "3Y revenue CAGR": "三年营收复合增长率",
    "3Y low FCF margin": "近三年最低自由现金流率", "Quarterly revenue growth": "最近季度营收同比增长率",
    "FCF yield": "自由现金流收益率",
    "Technology": "科技", "Communication": "通信服务", "Healthcare": "医疗健康",
    "Consumer Discretionary": "非必需消费", "Consumer Staples": "必需消费",
    "Energy": "能源", "Financials": "金融", "Industrials": "工业",
    "Materials": "原材料", "Utilities": "公用事业", "Real Estate": "房地产",
    "Sector outside allowlist": "行业不在指定范围内", "Excluded sector": "已排除该行业",
    "Excluded ticker": "已排除该股票", "{metric} unavailable": "缺少{metric}数据",
    "not in SEC ticker list": "SEC 股票代码表中未找到该股票",
    "No company had enough annual data to score.": "所有公司的年度数据均不足以评分。",
    "No company passed the eligibility checks.": "没有公司通过全部筛选条件。",
    "Only the factor weights and hard filters were applied.": "本次仅使用因子权重和硬性筛选条件，未进行 AI 评审。",
    "Ranked by available fundamentals.": "根据已有基本面指标排名。",
    "Market values unavailable. Valuation was not scored.": "未提供市值数据，估值未计入评分。",
    "Annual FCF yield uses the supplied market caps dated {date}.": "年度自由现金流收益率采用 {date} 的市值计算。",
    "Report generated": "报告生成时间", "Research use only": "仅供研究参考",
    "Screen failed": "选股失败",
}

GUIDANCE_ZH = {
    "conservative": "优先考虑能持续产生现金流、财务状况稳健的公司，对增长速度的要求相对较低。",
    "balanced": "兼顾营收和利润增长、现金转化能力与财务稳健性。",
    "aggressive": "优先寻找营收和利润加速增长的企业。可以接受短期现金转化偏弱，但会提示相关风险。",
}
METHOD_ZH = (
    "优先寻找自由现金流能支撑营收持续增长的企业。对比近期和长期增速，检查利润率和偿债能力。"
    "若有可比市值数据，优先考虑自由现金流收益率较高的企业。若利润反弹缺少营收或现金流支撑，"
    "则降低对这项增长的重视程度。数据缺失会增加判断的不确定性。"
)


def translate(lang: str):
    """Return a per-report translator. Unknown labels (e.g. custom sectors) pass through."""
    if lang not in LANGUAGES:
        raise ValueError(f"Unsupported language: {lang}")
    labels = _ZH if lang == "zh" else {}
    return lambda text: labels.get(text, text)
