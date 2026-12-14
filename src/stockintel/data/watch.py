"""明日观察：宽基指数日线（新浪主源，腾讯备用；2026-12-13 实测东财不可达）。"""

from .source import akshare, cached

INDICES = (("上证指数", "sh000001"), ("沪深300", "sh000300"), ("中证500", "sh000905"),
           ("中证1000", "sh000852"), ("创业板指", "sz399006"))
KEEP = 80


def _series(ak, sym, iso):
    try:
        df, src = ak.stock_zh_index_daily(symbol=sym), "新浪"
    except Exception:
        df, src = ak.stock_zh_index_daily_tx(symbol=sym), "腾讯"
    rows = [(str(d)[:10], float(c)) for d, c in zip(df["date"], df["close"]) if str(d)[:10] <= iso]
    return {"rows": rows[-KEEP:], "src": src}


def collect(iso, cache_dir=None):
    ak = akshare()
    series, errors, srcs = {}, [], set()
    for name, sym in INDICES:
        try:
            v = cached("index_%s_%s" % (sym, iso.replace("-", "")), lambda: _series(ak, sym, iso), cache_dir=cache_dir)
            series[name] = v["rows"]
            srcs.add(v["src"])
        except Exception as exc:
            errors.append("%s：%s" % (name, str(exc)[:160]))
    return {"series": series, "source": "/".join(sorted(srcs)) + " 指数日线" if srcs else "?", "errors": errors}
