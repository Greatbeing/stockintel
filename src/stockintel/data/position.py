"""持仓排雷事实采集（需 akshare）。只用实测可达的接口；每类独立，失败写 errors。

实测（2026-12-13）：东财 push2 行情类接口被断开；datacenter 类、新浪、申万、交易所可用。
"""

from .source import akshare, cached

LOSS_TYPES = ("首亏", "续亏", "预减")
SRC = {"st": "AkShare stock_info_a_code_name（名称含 ST）",
       "pledge": "东财数据中心 stock_gpzy_pledge_ratio_em",
       "unlock": "新浪 stock_restricted_release_queue_sina",
       "forecast": "东财数据中心 stock_yjyg_em"}


def _report_period(iso):
    y, m = int(iso[:4]), int(iso[5:7])
    return "%d0930" % y if m >= 10 else ("%d0630" % y if m >= 7 else ("%d0331" % y if m >= 4 else "%d1231" % (y - 1)))


def collect(codes, iso, cache_dir=None):
    ak = akshare()
    key = iso.replace("-", "")
    facts, errors = {}, []

    def run(name, fn):
        try:
            return cached("%s_%s" % (name, key), fn, cache_dir=cache_dir)
        except Exception as exc:
            errors.append("%s：%s" % (name, str(exc)[:160]))
            return None

    def st():
        df = ak.stock_info_a_code_name()
        return [str(c) for c, n in zip(df["code"], df["name"]) if "ST" in str(n).upper()]
    v = run("st", st)
    if v is not None:
        facts["st"] = {"codes": v, "data_date": iso, "source": SRC["st"]}

    def pledge():
        df = ak.stock_gpzy_pledge_ratio_em()
        d = str(df["交易日期"].max())[:10]
        return {"date": d, "ratio": {str(c): float(r) for c, r in zip(df["股票代码"], df["质押比例"]) if str(c) in codes}}
    v = run("pledge", pledge)
    if v is not None:
        facts["pledge"] = {"ratio": v["ratio"], "data_date": v["date"], "source": SRC["pledge"]}

    def unlock():
        out = {}
        for c in codes:
            df = ak.stock_restricted_release_queue_sina(symbol=c)
            out[c] = [{"date": str(d)[:10], "ratio_pct": None} for d in df["解禁日期"]]
        return out
    v = run("unlock", unlock)
    if v is not None:
        facts["unlock"] = {"events": v, "data_date": iso, "source": SRC["unlock"]}

    period = _report_period(iso)

    def forecast():
        df = ak.stock_yjyg_em(date=period)
        col = "预告类型" if "预告类型" in df.columns else "业绩变动"
        return {str(c): "%s（%s 报告期）" % (t, period) for c, t in zip(df["股票代码"], df[col])
                if str(c) in codes and str(t) in LOSS_TYPES}
    v = run("forecast", forecast)
    if v is not None:
        facts["forecast"] = {"loss": v, "data_date": iso, "source": SRC["forecast"] + " " + period}

    def industry():
        info = ak.sw_index_first_info()
        perf, mp, last = {}, {}, None
        for code, name in zip(info["行业代码"], info["行业名称"]):
            sym = str(code).split(".")[0]
            h = ak.index_hist_sw(symbol=sym, period="day")
            h = h[h["日期"].astype(str).str[:10] <= iso]
            cl = [float(x) for x in h["收盘"]]
            if len(cl) < 21:
                continue
            last = str(h["日期"].iloc[-1])[:10]
            perf[str(name)] = {k: round((cl[-1] / cl[-1 - n] - 1) * 100, 2) for k, n in (("d1", 1), ("d5", 5), ("d20", 20))}
            comp = ak.index_component_sw(symbol=sym)
            for c in comp["证券代码"]:
                if str(c) in codes:
                    mp[str(c)] = str(name)
        return {"perf": perf, "map": mp, "date": last}
    v = run("industry", industry)
    if v is not None and v["perf"]:
        facts["industry"] = {"perf": v["perf"], "map": v["map"], "data_date": v["date"],
                             "source": "申万 sw_index_first_info / index_hist_sw / index_component_sw"}

    facts["errors"] = errors
    return facts
