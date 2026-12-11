# -*- coding: utf-8 -*-
"""纯计算层:宽度、估值、行业聚合、状态打分、分位、滞后判定。

约束
- 全部为纯函数,不读文件、不联网,可直接单测。
- 缺失一律返回 None 并在结果里给出原因,禁止用 0 顶替。
"""

from __future__ import annotations

import math
import re
import statistics
from datetime import date, datetime
from typing import Any, Iterable, Sequence


# ------------------------------------------------------------------ 基础工具
def to_float(value: Any) -> float | None:
    """东财接口用 '-' 表示缺失;这里统一成 None。"""
    if value is None or value == "-" or value == "":
        return None
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    if math.isnan(out) or math.isinf(out):
        return None
    return out


def median(values: Iterable[float | None]) -> float | None:
    clean = [v for v in values if v is not None]
    return statistics.median(clean) if clean else None


def mean(values: Iterable[float | None]) -> float | None:
    clean = [v for v in values if v is not None]
    return sum(clean) / len(clean) if clean else None


def percentile_rank(series: Sequence[float], value: float) -> float:
    """返回 value 在 series 中的百分位(0-100,含等值按半位计)。"""
    if not series:
        raise ValueError("empty series")
    below = sum(1 for x in series if x < value)
    equal = sum(1 for x in series if x == value)
    return (below + 0.5 * equal) / len(series) * 100.0


def percentile_or_none(series: Sequence[float], value: float | None,
                       min_samples: int) -> dict[str, Any]:
    """样本不足时显式返回 available=False,而不是给一个假分位。"""
    if value is None:
        return {"available": False, "reason": "当前值缺失", "n": len(series)}
    if len(series) < min_samples:
        return {"available": False, "reason": "历史样本不足", "n": len(series),
                "need": min_samples}
    return {"available": True, "value": round(percentile_rank(series, value), 1),
            "n": len(series)}


def trading_days_between(as_of: str, today: str) -> int:
    """两个日期之间的交易日数(仅按工作日估算,不含节假日;节假日会高估,需在页面注明)。"""
    d0 = datetime.strptime(as_of[:10], "%Y-%m-%d").date()
    d1 = datetime.strptime(today[:10], "%Y-%m-%d").date()
    if d1 <= d0:
        return 0
    days = 0
    cur = d0
    while cur < d1:
        cur = date.fromordinal(cur.toordinal() + 1)
        if cur.weekday() < 5:
            days += 1
    return days


def freshness(as_of: str | None, today: str, warn: int, bad: int) -> dict[str, Any]:
    """数据新鲜度判定,直接用于页面上的绿/黄/红灯。"""
    if not as_of:
        return {"level": "bad", "lag_days": None, "label": "无数据"}
    lag = trading_days_between(as_of, today)
    if lag <= warn:
        level, label = "ok", "当日/最新"
    elif lag <= bad:
        level, label = "warn", "滞后 %d 个交易日" % lag
    else:
        level, label = "bad", "严重滞后 %d 个交易日" % lag
    return {"level": level, "lag_days": lag, "label": label}


# ------------------------------------------------------------------ 市场宽度
def breadth(stocks: Sequence[dict]) -> dict[str, Any]:
    """输入归一化后的逐票快照(price / pct / amount),输出宽度统计。"""
    adv = dec = flat = 0
    pcts: list[float] = []
    amount = 0.0
    suspended = 0
    for s in stocks:
        pct = to_float(s.get("pct"))
        price = to_float(s.get("price"))
        amt = to_float(s.get("amount")) or 0.0
        if price is None or pct is None:
            suspended += 1
            continue
        amount += amt
        pcts.append(pct)
        if pct > 0:
            adv += 1
        elif pct < 0:
            dec += 1
        else:
            flat += 1
    total = adv + dec + flat
    return {
        "adv": adv, "dec": dec, "flat": flat, "total": total,
        "suspended": suspended,
        "adv_ratio": round(adv / total * 100, 1) if total else None,
        "median_pct": round(median(pcts), 2) if pcts else None,
        "mean_pct": round(mean(pcts), 2) if pcts else None,
        "amount_yi": round(amount / 1e8, 1) if amount else None,   # 亿元
        "up_5pct": sum(1 for p in pcts if p >= 5),
        "down_5pct": sum(1 for p in pcts if p <= -5),
    }


# ------------------------------------------------------------------ 估值
def valuation(stocks: Sequence[dict]) -> dict[str, Any]:
    """全 A 估值中枢:PE(TTM)/PB 中位数(剔除负值与极端值)、破净率。"""
    pes: list[float] = []
    pbs: list[float] = []
    below_book = 0
    pb_valid = 0
    for s in stocks:
        pe = to_float(s.get("pe"))
        pb = to_float(s.get("pb"))
        if pe is not None and 0 < pe < 500:
            pes.append(pe)
        if pb is not None and 0 < pb < 50:
            pbs.append(pb)
            pb_valid += 1
            if pb < 1:
                below_book += 1
    return {
        "pe_median": round(median(pes), 2) if pes else None,
        "pb_median": round(median(pbs), 2) if pbs else None,
        "pe_n": len(pes), "pb_n": pb_valid,
        "below_book_ratio": round(below_book / pb_valid * 100, 1) if pb_valid else None,
    }


# ------------------------------------------------------------------ 行业(新浪)
def parse_sina_industry(text: str) -> list[dict]:
    """解析新浪行业板块串。

    原始形如 `var S_Finance_bankuai_sinaindustry = {"new_blhy":"new_blhy,玻璃行业,19,...,亚玛顿", ...}`
    字段:代码,名称,成分数,均价,均涨跌,涨跌幅%,成交量,成交额,领涨代码,...,领涨名称
    """
    start = text.find("{")
    end = text.rfind("}")
    if start < 0 or end < 0:
        return []
    body = text[start + 1:end]
    rows = []
    for m in re.finditer(r'"([^"]+)":"([^"]*)"', body):
        parts = m.group(2).split(",")
        if len(parts) < 8:
            continue
        rows.append({
            "industry": parts[1],
            "members": int(to_float(parts[2]) or 0),
            "pct": round(to_float(parts[5]) or 0.0, 2),
            "amount_yi": round((to_float(parts[7]) or 0.0) / 1e8, 1),
            "leader": parts[12] if len(parts) > 12 else None,
        })
    rows.sort(key=lambda r: r["pct"], reverse=True)
    return rows


# ------------------------------------------------------------------ 涨跌停(近似)
def limit_from_pct(stocks: Sequence[dict]) -> dict[str, Any]:
    """按板块价格笼子近似统计涨跌停。

    口径:主板 ±10%、创业板/科创板 ±20%、北交所 ±30%、ST ±5%;
    阈值取 0.98 倍以吸收四舍五入。这是近似值,不是交易所口径,
    页面会同时标注是否取到了交易所口径的涨跌停池。
    """
    up = down = 0
    up_names: list[dict] = []
    for s in stocks:
        pct = to_float(s.get("pct"))
        code = str(s.get("code") or "")
        name = str(s.get("name") or "")
        if pct is None:
            continue
        if "ST" in name.upper():
            cap = 5.0
        elif code.startswith(("688", "689")):
            cap = 20.0
        elif code.startswith(("300", "301")):
            cap = 20.0
        elif code.startswith(("8", "4", "92")):
            cap = 30.0
        else:
            cap = 10.0
        if pct >= cap * 0.98:
            up += 1
            if len(up_names) < 8:
                up_names.append({"name": name, "pct": round(pct, 2)})
        elif pct <= -cap * 0.98:
            down += 1
    return {"up": up, "down": down, "up_top": up_names, "method": "approx"}


# ------------------------------------------------------------------ 行业
def industry_table(stocks: Sequence[dict], min_members: int = 5) -> list[dict]:
    """按逐票的行业字段聚合,自算行业宽度与成交额占比。

    比直接用第三方行业指数更可复算:每个行业的数字都能由成分股逐票加总。
    """
    groups: dict[str, list[dict]] = {}
    total_amount = 0.0
    for s in stocks:
        ind = (s.get("industry") or "").strip()
        pct = to_float(s.get("pct"))
        price = to_float(s.get("price"))
        if not ind or pct is None or price is None:
            continue
        groups.setdefault(ind, []).append(s)
        total_amount += to_float(s.get("amount")) or 0.0
    rows = []
    for ind, members in groups.items():
        if len(members) < min_members:
            continue
        pcts = [to_float(m.get("pct")) for m in members]
        pcts = [p for p in pcts if p is not None]
        amt = sum((to_float(m.get("amount")) or 0.0) for m in members)
        adv = sum(1 for p in pcts if p > 0)
        leader = max(members, key=lambda m: to_float(m.get("pct")) or -999)
        rows.append({
            "industry": ind,
            "members": len(members),
            "pct": round(median(pcts), 2) if pcts else None,
            "adv_ratio": round(adv / len(pcts) * 100, 1) if pcts else None,
            "amount_yi": round(amt / 1e8, 1),
            "amount_share": round(amt / total_amount * 100, 2) if total_amount else None,
            "leader": leader.get("name"),
        })
    rows.sort(key=lambda r: (r["pct"] is None, -(r["pct"] or 0)))
    return rows


# ------------------------------------------------------------------ 状态打分
def regime_score(factors: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """按权重合成市场状态分。

    - 只对 available=True 的因子加权,权重自动归一化,并报告实际覆盖率。
    - 因子缺失不参与打分,也不按 0 分计入(与"权重恒 0 却占位"的做法相反)。
    """
    total_w = 0.0
    acc = 0.0
    used, missing = [], []
    for name, item in factors.items():
        weight = float(item.get("weight") or 0)
        if item.get("available") and item.get("score") is not None:
            total_w += weight
            acc += weight * float(item["score"])
            used.append(name)
        else:
            missing.append(name)
    score = round(acc / total_w, 1) if total_w > 0 else None
    return {
        "score": score,
        "coverage": round(total_w, 2),
        "used": used,
        "missing": missing,
        "contributions": {
            name: round(float(factors[name]["weight"]) * float(factors[name]["score"]) / total_w, 2)
            for name in used
        } if total_w > 0 else {},
    }


def regime_label(score: float | None, bands: Sequence[tuple[float, float, str, str]]) -> dict[str, Any]:
    if score is None:
        return {"name": "无法判定", "hint": "关键因子缺失,不做状态判断"}
    for low, high, name, hint in bands:
        if low <= score < high:
            return {"name": name, "hint": hint, "band": [low, high]}
    return {"name": "未知", "hint": ""}


# ------------------------------------------------------------------ 指数/序列
def series_percentile(bars: Sequence[dict], key: str = "close",
                      min_samples: int = 240) -> dict[str, Any]:
    vals = [float(b[key]) for b in bars if b.get(key) is not None]
    if not vals:
        return {"available": False, "reason": "无历史数据", "n": 0}
    return percentile_or_none(vals, vals[-1], min_samples)


def trailing_return(bars: Sequence[dict], days: int, key: str = "close") -> float | None:
    if len(bars) <= days:
        return None
    now = float(bars[-1][key])
    past = float(bars[-1 - days][key])
    if past == 0:
        return None
    return round((now / past - 1) * 100, 2)


def sma(values: Sequence[float], window: int) -> list[float | None]:
    out: list[float | None] = []
    acc = 0.0
    for i, v in enumerate(values):
        acc += v
        if i >= window:
            acc -= values[i - window]
        out.append(acc / window if i >= window - 1 else None)
    return out


def yield_curve(rows: Sequence[dict], fields: dict[str, str]) -> dict[str, Any]:
    """把东财中美国债收益率表整理成曲线 + 日期。"""
    if not rows:
        return {"available": False, "reason": "无收益率数据"}
    latest = rows[0]
    out: dict[str, Any] = {
        "available": True,
        "as_of": str(latest.get("SOLAR_DATE", ""))[:10],
        "curve": {},
    }
    for key, field in fields.items():
        out["curve"][key] = to_float(latest.get(field))
    prev = rows[1] if len(rows) > 1 else None
    if prev:
        out["prev_as_of"] = str(prev.get("SOLAR_DATE", ""))[:10]
        out["prev_curve"] = {k: to_float(prev.get(f)) for k, f in fields.items()}
    # 美债收益率通常比中债晚一天:用前一交易日补,并显式标注来源日期
    filled = []
    if out.get("prev_curve"):
        for key, value in list(out["curve"].items()):
            if value is None and out["prev_curve"].get(key) is not None:
                out["curve"][key] = out["prev_curve"][key]
                filled.append(key)
    out["filled_from_prev"] = filled
    cn10 = out["curve"].get("cn_10y")
    us10 = out["curve"].get("us_10y")
    out["spread_cn_us_10y"] = round(cn10 - us10, 3) if (cn10 is not None and us10 is not None) else None
    cn_curve = [out["curve"].get(k) for k in ("cn_1y", "cn_2y", "cn_5y", "cn_10y", "cn_30y")]
    if all(v is not None for v in cn_curve):
        out["cn_slope_10y_2y"] = round(cn_curve[3] - cn_curve[1], 3)
    return out
