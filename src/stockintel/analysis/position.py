"""持仓深化：排雷命中与行业位置。纯函数，零依赖。

排雷 facts 结构（由 data 层产出，或手写 JSON）：
{"data_date": "YYYY-MM-DD",
 "st": {"codes": [...], "data_date": ..., "source": ...},
 "pledge": {"ratio": {code: pct}, "data_date": ..., "source": ...},
 "unlock": {"events": {code: [{"date":..., "ratio_pct":...}]}, "data_date": ..., "source": ...},
 "forecast": {"loss": {code: "类型"}, "data_date": ..., "source": ...},
 "industry": {"map": {code: name}, "perf": {name: {"d1":..,"d5":..,"d20":..}}, "data_date": ..., "source": ...},
 "errors": [...]}

每条命中都带来源与数据日期；某类 facts 缺失时该类记为「未覆盖」，不当作「无风险」。
"""

PLEDGE_PCT = 30.0     # 质押比例 ≥ 30% 列入
UNLOCK_DAYS = 30      # 未来 30 个自然日内解禁
UNLOCK_PCT = 1.0      # 解禁占总股本 ≥ 1%
STALE_DAYS = 90       # 数据日期早于报告日 90 天以上 → 视为未覆盖

CATEGORIES = ("st", "pledge", "unlock", "forecast")


def _days_between(a, b):
    from datetime import date
    y1, m1, d1 = (int(x) for x in a[:10].split("-"))
    y2, m2, d2 = (int(x) for x in b[:10].split("-"))
    return (date(y2, m2, d2) - date(y1, m1, d1)).days


def redflags(codes, facts, today):
    """返回 ({code: [hit,...]}, uncovered_categories)。hit = {cat, text, source, data_date}。"""
    hits = {c: [] for c in codes}
    facts = dict(facts)
    stale = []
    for c in CATEGORIES:
        d = (facts.get(c) or {}).get("data_date")
        if d and _days_between(d, today) > STALE_DAYS:
            stale.append(c)
            facts[c] = None  # 过期数据不作为命中依据
    uncovered = [c for c in CATEGORIES if not facts.get(c)]

    def add(code, cat, text):
        f = facts[cat]
        hits[code].append({"cat": cat, "text": text, "source": f.get("source", "?"),
                           "data_date": f.get("data_date")})

    if facts.get("st"):
        st = set(facts["st"].get("codes") or [])
        for c in codes:
            if c in st:
                add(c, "st", "ST / *ST 风险警示")
    if facts.get("pledge"):
        ratio = facts["pledge"].get("ratio") or {}
        for c in codes:
            v = ratio.get(c)
            if v is not None and v >= PLEDGE_PCT:
                add(c, "pledge", "股权质押比例 %.2f%%（≥%g%%）" % (v, PLEDGE_PCT))
    if facts.get("unlock"):
        events = facts["unlock"].get("events") or {}
        for c in codes:
            for e in events.get(c, []):
                gap = _days_between(today, e["date"])
                r = e.get("ratio_pct")
                if 0 <= gap <= UNLOCK_DAYS and (r is None or r >= UNLOCK_PCT):
                    share = ("%.2f%% 总股本" % r) if r is not None else "占比未知"
                    add(c, "unlock", "%s 解禁，%s（%d 天后）" % (e["date"], share, gap))
    if facts.get("forecast"):
        loss = facts["forecast"].get("loss") or {}
        for c in codes:
            if c in loss:
                add(c, "forecast", "业绩预告：%s" % loss[c])
    return hits, uncovered


def industry_position(codes, facts):
    """{code: {industry, d1, d5, d20, rank20, n, wind}}；缺行业数据返回 {}。

    wind：20 日表现排名前 1/3 为「顺风」，后 1/3 为「逆风」，其余「中性」——描述，不是建议。
    """
    ind = facts.get("industry") or {}
    mp, perf = ind.get("map") or {}, ind.get("perf") or {}
    if not mp or not perf:
        return {}
    order = sorted(perf, key=lambda k: perf[k].get("d20", 0), reverse=True)
    n = len(order)
    out = {}
    for c in codes:
        name = mp.get(c)
        if name not in perf:
            continue
        rank = order.index(name) + 1
        wind = "顺风" if rank <= n / 3 else ("逆风" if rank > 2 * n / 3 else "中性")
        p = perf[name]
        out[c] = {"industry": name, "d1": p.get("d1"), "d5": p.get("d5"), "d20": p.get("d20"),
                  "rank20": rank, "n": n, "wind": wind}
    return out
