"""市场环境：热度 / 宽度 / 估值 / 杠杆四维 0–100 历史分位分 + 规则化状态标签。

诚信边界：
- 每个分数都是「当前值在历史样本中的分位」，不是概率，不是预测。
- 缺数据的维度记 None 并写明原因，综合分只对有数据的维度取平均，并标注覆盖维度数。
- 每个输入都带 data_date；与报告日期不一致时由 Audit 写入待核对。

输入 facts 结构（由 data.market 产出，或手写 JSON）：
{
  "data_date": "2026-12-11",
  "turnover": {"value": 14217, "history": [...], "data_date": "..."},   # 亿元
  "up_ratio": {"value": 19.3, "history": [...], "data_date": "..."},   # 上涨家数占比 %
  "above_ma20": {"value": 39, "history": [...], "data_date": "..."},   # 站上20日均线占比 %
  "median_pe": {"value": 31.8, "history": [...], "data_date": "..."},
  "margin": {"value": 21900, "history": [...], "data_date": "..."},    # 两融余额 亿元
  "bond10y": {"value": 1.558, "data_date": "..."}                      # %
}
"""

from ..core.metrics import erp, percentile_rank

DIMENSIONS = (
    # (key, 中文名, 使用的 facts 字段)
    ("heat", "市场热度", ("turnover",)),
    ("breadth", "市场宽度", ("up_ratio", "above_ma20")),
    ("valuation", "估值分位", ("median_pe",)),
    ("leverage", "杠杆温度", ("margin",)),
)

# 透明阈值：分位 → 标签（公开写在口径手册里，可配置）
BANDS = ((20, "冰点"), (40, "偏冷"), (60, "中性"), (80, "偏热"), (101, "过热"))
MIN_HISTORY = 20


def band(score):
    if score is None:
        return "数据不足"
    for upper, label in BANDS:
        if score < upper:
            return label
    return BANDS[-1][1]


def _field_score(facts, field):
    item = facts.get(field) or {}
    hist = item.get("history") or []
    if item.get("value") is None:
        return None, "%s 缺当前值" % field
    if len(hist) < MIN_HISTORY:
        return None, "%s 历史样本 %d < %d" % (field, len(hist), MIN_HISTORY)
    return percentile_rank(hist, item["value"]), None


def score_market(facts):
    """返回 {dims: {key: {name, score, label, reasons}}, composite, coverage, erp, regime}。"""
    dims = {}
    for key, name, fields in DIMENSIONS:
        scores, reasons = [], []
        for f in fields:
            s, why = _field_score(facts, f)
            if s is None:
                reasons.append(why)
            else:
                scores.append(s)
        score = sum(scores) / len(scores) if scores else None
        dims[key] = {"name": name, "score": score, "label": band(score), "reasons": reasons}

    # 综合「情绪」只取热度、宽度、杠杆（估值是慢变量，单列）
    mood = [dims[k]["score"] for k in ("heat", "breadth", "leverage") if dims[k]["score"] is not None]
    composite = sum(mood) / len(mood) if mood else None

    pe = (facts.get("median_pe") or {}).get("value")
    y10 = (facts.get("bond10y") or {}).get("value")
    erp_value = erp(pe, y10)

    return {
        "dims": dims,
        "composite": composite,
        "coverage": "%d/3" % len(mood),
        "erp": erp_value,
        "regime": regime(composite, dims["breadth"]["score"]),
    }


def regime(composite, breadth):
    """规则化状态标签（非预测）：只看情绪综合分与宽度分。"""
    if composite is None or breadth is None:
        return "数据不足"
    if composite < 30 and breadth < 30:
        return "防守"
    if composite > 70 and breadth > 60:
        return "进攻"
    return "均衡"


def date_checks(facts, expected_date, audit):
    """逐字段核对数据时点，不一致写入待核对。"""
    for field in ("turnover", "up_ratio", "above_ma20", "median_pe", "margin", "bond10y"):
        item = facts.get(field)
        if item is None:
            continue
        audit.require_date("市场环境·%s" % field, item.get("data_date"), expected_date)
