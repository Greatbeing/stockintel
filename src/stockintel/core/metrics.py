"""唯一口径：所有模块共用的数字计算与格式化。

规则：任何指标只在这里定义一次；报告、LLM prompt、核对都从这里取，
避免 v1 中入场价口径在两个脚本里各写一份导致的漂移。
"""

from .errors import BuildError


def as_float(value):
    """宽松读数：None/空/破折号 → None；布尔与非数字 → BuildError。"""
    if value is None:
        return None
    if isinstance(value, bool):
        raise BuildError("expected number, got boolean: %r" % value)
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip()
    if text in ("", "—", "None", "null"):
        return None
    try:
        return float(text)
    except ValueError as exc:
        raise BuildError("expected number, got %r" % value) from exc


def pct_change(a, b):
    """(a/b-1)*100；任一缺失或 b 为 0 → None。"""
    if a is None or b in (None, 0):
        return None
    return (a / b - 1.0) * 100.0


def daily_pct(stock):
    """单日涨跌（close/prev_close），缺数据即停止。"""
    close = as_float(stock.get("close"))
    prev_close = as_float(stock.get("prev_close"))
    if close is None or prev_close is None or prev_close == 0:
        raise BuildError(
            "cannot compute daily change for %s: close=%r prev_close=%r"
            % (stock.get("code"), stock.get("close"), stock.get("prev_close"))
        )
    return (close / prev_close - 1.0) * 100.0


def dist_pct(close, ma):
    """距均线百分比 (close/ma-1)*100。"""
    if close is None or ma in (None, 0):
        return None
    return (close / ma - 1.0) * 100.0


def entry_basis(stock):
    """入场口径（v1.1）：exec_price 优先，没有才回退 prev_entry_price。

    返回 (entry_date, entry_price, basis)，basis ∈ {"exec", "signal", None}。
    """
    if stock.get("exec_price") is not None:
        return (stock.get("exec_date") or stock.get("prev_entry_date"),
                stock.get("exec_price"), "exec")
    if stock.get("prev_entry_price") is not None:
        return stock.get("prev_entry_date"), stock.get("prev_entry_price"), "signal"
    return stock.get("prev_entry_date"), None, None


def percentile_rank(history, value):
    """value 在 history 中的分位（0–100，含等值取一半）。样本为空 → None。"""
    xs = [x for x in history if x is not None]
    if not xs or value is None:
        return None
    below = sum(1 for x in xs if x < value)
    equal = sum(1 for x in xs if x == value)
    return (below + 0.5 * equal) / len(xs) * 100.0


def erp(median_pe, bond_yield_pct):
    """股债性价比 = 1/PE − 10Y 收益率（百分点）。"""
    if median_pe in (None, 0) or median_pe < 0 or bond_yield_pct is None:
        return None
    return 100.0 / median_pe - bond_yield_pct


def fmt_num(value, digits=2):
    if value is None:
        return "—"
    return ("%%.%df" % digits) % value


def fmt_pct(value, digits=2):
    if value is None:
        return "—"
    return ("%%+.%df%%%%" % digits) % value
