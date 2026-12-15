"""市场环境事实采集 → market_state 的 facts 结构。

每个字段独立取数；失败的字段不出现在 facts 里，并记录到 facts["errors"]，
由 analysis.market_state 降级为「数据不足」。
"""

from ..core.errors import DataUnavailable
from .source import akshare, cached


def _iso(d):
    return str(d)[:10]


def fetch_breadth(ak):
    """全市场快照：上涨占比、成交额（亿元）。只有当日值，无历史。"""
    try:
        df = ak.stock_zh_a_spot_em()
    except Exception:
        df = ak.stock_zh_a_spot()  # 备用：新浪快照（较慢，但不同源）
    chg = df["涨跌幅"].astype(float).dropna()
    up_ratio = float((chg > 0).sum()) / max(len(chg), 1) * 100.0
    turnover = float(df["成交额"].astype(float).fillna(0).sum()) / 1e8
    return {"up_ratio": round(up_ratio, 2), "turnover": round(turnover, 1), "n": int(len(chg))}


def fetch_median_pe(ak):
    """全A 中位 PE(TTM) 历史（乐咕乐股口径）。"""
    df = ak.stock_a_ttm_lyr()
    col = "middlePETTM" if "middlePETTM" in df.columns else df.columns[1]
    rows = [(_iso(d), float(v)) for d, v in zip(df["date"], df[col]) if v == v]
    return rows[-750:]


def fetch_bond10y(ak):
    df = ak.bond_zh_us_rate()
    col = "中国国债收益率10年"
    rows = [(_iso(d), float(v)) for d, v in zip(df["日期"], df[col]) if v == v]
    return rows[-500:]


def fetch_margin(ak):
    """两融余额（融资余额 + 融券余额，亿元），东财数据中心，T-1 披露，返回自带历史。"""
    df = ak.stock_margin_account_info()
    rows = []
    for d, fin, loan in zip(df["日期"], df["融资余额"], df["融券余额"]):
        try:
            v = float(fin) + float(loan)
        except (TypeError, ValueError):
            continue
        if v == v:  # 跳过 NaN
            rows.append((_iso(d), round(v, 2)))
    rows.sort()
    return rows[-750:]


def collect(date_key, cache_dir=None):
    """date_key: YYYYMMDD。返回 facts（可直接喂 score_market）。"""
    ak = akshare()
    facts, errors = {}, []

    def get(name, fn, ttl=12):
        try:
            return cached("%s_%s" % (name, date_key), lambda: fn(ak), ttl_hours=ttl, cache_dir=cache_dir)
        except DataUnavailable as exc:
            errors.append(str(exc))
            return None

    pe = get("median_pe", fetch_median_pe)
    if pe:
        facts["median_pe"] = {"value": pe[-1][1], "history": [v for _d, v in pe], "data_date": pe[-1][0]}
    mg = get("margin", fetch_margin)
    if mg:
        facts["margin"] = {"value": mg[-1][1], "history": [v for _d, v in mg], "data_date": mg[-1][0]}
    y = get("bond10y", fetch_bond10y)
    if y:
        facts["bond10y"] = {"value": y[-1][1], "data_date": y[-1][0]}
    br = get("breadth", fetch_breadth, ttl=6)
    if br:
        # 快照无日期与历史：用请求日期标注，历史由每日落盘累积（data/cache/history.json）
        d = "%s-%s-%s" % (date_key[:4], date_key[4:6], date_key[6:])
        facts["up_ratio"] = {"value": br["up_ratio"], "history": [], "data_date": d, "note": "快照时点"}
        facts["turnover"] = {"value": br["turnover"], "history": [], "data_date": d, "note": "快照时点"}
    facts["errors"] = errors
    return facts
