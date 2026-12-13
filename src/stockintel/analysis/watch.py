"""明日观察：只输出确定性条件项（均线点位、距收盘幅度），不写概率、不做预测。

输入 series：{名称: [(date, close), ...] 升序}。
"""

MA_WINDOWS = (20, 60)


def ma(closes, n):
    if len(closes) < n:
        return None
    return sum(closes[-n:]) / n


def conditions(series, windows=MA_WINDOWS):
    """返回 [{name, date, close, window, ma, gap_pct, side}]；样本不足的窗口跳过。"""
    out = []
    for name, rows in series.items():
        if not rows:
            continue
        closes = [float(c) for _d, c in rows]
        close, date = closes[-1], str(rows[-1][0])[:10]
        for n in windows:
            m = ma(closes, n)
            if m is None or m == 0:
                continue
            gap = (m / close - 1.0) * 100.0
            out.append({"name": name, "date": date, "close": close, "window": n,
                        "ma": m, "gap_pct": gap, "side": "上方" if close >= m else "下方"})
    return out


def describe(c):
    return "%s %d日均线 %.2f（距收盘 %+.2f%%，收盘在均线%s）" % (
        c["name"], c["window"], c["ma"], c["gap_pct"], c["side"])
