# -*- coding: utf-8 -*-
"""采集编排:抓取 → 计算 → 落盘(data/market_YYYYMMDD.json)。

数据源策略(重要)
- 全 A 逐票快照:东财优先(含行业字段),失败回退新浪(带行业板块兜底)。
- 指数实时、指数日线、商品与汇率:新浪。
- 涨跌停池、两融、中美国债收益率、宽基 ETF 份额:东财。
- 东财在连续批量请求后会限流(实测 502/断连),因此每一路都允许失败:
  失败即写进 warnings,页面显式标注"缺失",绝不填 0 或用旧值顶替。

用法
    python -m market.collect                 # 采集并生成快照
    python -m market.collect --refresh       # 忽略本地缓存,强制重抓
    python -m market.collect --no-backtest   # 跳过回测(快几秒)
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import backtest as bt
from . import config, history as hist, metrics
from . import sina
from . import sources as src
from . import validate


def _log(lines: list[str], text: str) -> None:
    lines.append(text)
    print(text)


_CST = timezone(timedelta(hours=8))


def _now_cn() -> datetime:
    """北京时间（naive）。GitHub Actions 等 runner 为 UTC，不能直接用 datetime.now() 判盘时段。"""
    return datetime.now(_CST).replace(tzinfo=None)


def _session_now(now: datetime | None = None) -> str:
    now = now or _now_cn()
    if now.weekday() >= 5:
        return "休市"
    hm = now.hour * 100 + now.minute
    if hm < 915:
        return "盘前"
    if hm <= 1130:
        return "盘中"
    if hm < 1300:
        return "午间休市"
    if hm <= 1500:
        return "盘中"
    return "收盘后"


def _clamp(value: float, low: float = 0.0, high: float = 100.0) -> float:
    return max(low, min(high, value))


def _record_failure(sources: list, warnings: list, exc: Exception, message: str) -> None:
    """失败必须同时进入 sources(计数/血缘)与 warnings(页面告警),两者才自洽。"""
    rec = getattr(exc, "record", None)
    if rec is not None:
        sources.append(rec.as_dict() if hasattr(rec, "as_dict") else dict(rec))
    warnings.append("%s: %s" % (message, exc))


def _cache_usable(cached: dict) -> bool:
    """当日缓存只在来源记录全部成功时复用。

    含失败页的缓存(缺页约300只)若被反复复用,残缺样本会被当成完整数据;
    改为不复用并重新抓取,抓不到时由新浪兜底,仍失败才用残缺数据并告警。
    """
    records = cached.get("sources") or []
    rows = cached.get("rows") or []
    if not rows or not records:
        return False
    return all(rec.get("ok") for rec in records)


def fetch_etfs(etfs, fetch_one, breaker: int, retry_delay: float = 3.0):
    """逐只取 ETF 份额;连续 breaker 只失败即熔断跳过其余,第一遍后做探测式补抓。

    东财 502 多为短时抖动:第一遍结束后隔 retry_delay 秒补抓未成功的 ETF。
    先探测一只(优先被熔断跳过、从未试过的),仍失败说明接口整体不可用,立即收尾,
    不再逐只空等;探测成功才继续补抓其余(补抓优先顺序:被跳过的在前)。
    补抓成功原地替换失败记录,每只 ETF 恰好一条来源记录;告警只按最终结果生成。
    返回 (成功行, 来源记录, 告警)。
    """
    records: list[dict | None] = [None] * len(etfs)
    rows_by_idx: dict[int, tuple[str, str, dict]] = {}
    failures: dict[int, tuple[str, Exception]] = {}
    skipped: list[int] = []
    streak = 0

    def attempt(idx: int) -> bool:
        secid, name = etfs[idx]
        try:
            data, rec = fetch_one(secid)
        except src.SourceError as exc:
            record = getattr(exc, "record", None)
            if hasattr(record, "as_dict"):
                records[idx] = record.as_dict()
            elif record:
                records[idx] = dict(record)
            else:
                records[idx] = {"name": "ETF·%s" % secid, "url": "", "ok": False, "http": None,
                                "bytes": 0, "ms": 0, "rows": 0, "error": str(exc),
                                "fetched_at": "", "attempts": 0}
            failures[idx] = ("ETF %s 失败" % name, exc)
            return False
        records[idx] = rec.as_dict()
        failures.pop(idx, None)
        if data:
            rows_by_idx[idx] = (secid, name, data)
        return True

    for idx in range(len(etfs)):
        if breaker and streak >= breaker:
            skipped.append(idx)
            records[idx] = {"name": "ETF·%s" % etfs[idx][0], "url": "", "ok": False, "http": None,
                            "bytes": 0, "ms": 0, "rows": 0, "error": "熔断跳过",
                            "fetched_at": "", "attempts": 0}
            continue
        if attempt(idx):
            streak = 0
        else:
            streak += 1

    pending = [i for i in range(len(etfs)) if i not in rows_by_idx]
    if pending:
        if retry_delay > 0:
            time.sleep(retry_delay)
        skipped_set = set(skipped)
        pending.sort(key=lambda i: (0 if i in skipped_set else 1, i))
        for pos, idx in enumerate(pending):
            if attempt(idx):
                continue
            if pos == 0:
                break  # 探测仍失败:接口整体不可用,收尾,不再逐只空等

    rows = [rows_by_idx[i] for i in sorted(rows_by_idx)]
    warns = ["%s: %s" % (failures[i][0], failures[i][1]) for i in sorted(failures)]
    if skipped and failures:
        warns.append("ETF 熔断: 连续 %d 只失败, 跳过其余 %d 只(%s)" % (
            breaker, len(skipped), "、".join(etfs[i][1] for i in skipped)))
    return rows, [r for r in records if r is not None], warns


def _previous_etf(history: list[dict], trade_date: str) -> dict | None:
    """历史中最近一条含 ETF 份额、且日期不同于当前交易日的记录（用于算份额环比）。"""
    return next((r for r in reversed(history)
                 if r.get("etf") and str(r.get("date")) != str(trade_date)), None)


def _valuation_factor(pe_median: float | None, pe_pct: dict) -> dict:
    """估值因子：全 A 中位 PE 的自建历史分位（0–100，越高表示相对历史越高）。

    样本不足（< MIN_PERCENTILE_SAMPLES 个交易日）时不参与打分，权重按其余可用因子归一化。
    """
    if pe_median is None:
        return {}
    weight = config.REGIME_FACTORS["valuation"][0]
    if pe_pct.get("available"):
        value = float(pe_pct["value"])
        return {
            "weight": weight, "available": True, "score": value,
            "detail": "全A中位 PE %.2f，处于 %d 个交易日样本的第 %.1f 分位（分位越高表示相对历史越高）"
                      % (pe_median, pe_pct["n"], value),
        }
    return {
        "weight": weight, "available": False,
        "reason": "需要 ≥%d 个交易日的全A中位PE历史（当前 %d 天）"
                  % (config.MIN_PERCENTILE_SAMPLES, pe_pct.get("n", 0)),
        "detail": "中位 PE %.2f" % pe_median,
    }


# ------------------------------------------------------------------ 归一化
def normalize_sina_rows(rows: list[dict]) -> list[dict]:
    out = []
    for r in rows:
        out.append({
            "code": str(r.get("code") or ""),
            "name": r.get("name"),
            "price": metrics.to_float(r.get("trade")),
            "pct": metrics.to_float(r.get("changepercent")),
            "amount": metrics.to_float(r.get("amount")),
            "volume": metrics.to_float(r.get("volume")),
            "pe": metrics.to_float(r.get("per")),
            "pb": metrics.to_float(r.get("pb")),
            "mktcap_wan": metrics.to_float(r.get("mktcap")),
            "float_wan": metrics.to_float(r.get("nmc")),
            "turnover": metrics.to_float(r.get("turnoverratio")),
        })
    return out


def parse_hq(code: str, payload: str) -> dict | None:
    """把新浪 hq 串解析成 {price, pct}。解析不出来返回 None(上层记为缺失)。"""
    f = payload.split(",")
    if len(f) < 3:
        return None

    def num(i):
        try:
            return float(f[i])
        except (IndexError, ValueError):
            return None

    if code.startswith(("sh", "sz")):
        price, prev = num(3), num(2)
        if price and prev:
            return {"price": price, "pct": round((price / prev - 1) * 100, 2)}
    elif code.startswith("hk"):
        price, prev = num(6), num(3)
        if price and prev:
            return {"price": price, "pct": round((price / prev - 1) * 100, 2)}
    elif code.startswith("gb_"):
        price, pct = num(1), num(2)
        if price:
            return {"price": price, "pct": pct}
    elif code.startswith("nf_"):
        price = num(5)
        prev = num(9) if num(9) else num(8)
        if price:
            return {"price": price, "pct": round((price / prev - 1) * 100, 2) if prev else None}
    elif code.startswith("hf_"):
        price = num(0) if num(0) else num(1)
        if price:
            return {"price": price, "pct": None}
    elif code.startswith("fx_"):
        price = num(1) if num(1) else num(0)
        if price:
            return {"price": price, "pct": None}
    return None


# ------------------------------------------------------------------ 主流程
def collect(date_str: str | None = None, out_dir: str | Path | None = None,
            run_backtest: bool = True, refresh: bool = False) -> dict:
    t_start = time.time()
    log: list[str] = []
    sources: list[dict] = []
    warnings: list[str] = []

    out_dir = Path(out_dir or config.DATA_DIR)
    out_dir.mkdir(parents=True, exist_ok=True)
    raw_dir = out_dir / "raw"
    raw_dir.mkdir(parents=True, exist_ok=True)
    today = _now_cn().strftime("%Y-%m-%d")
    history_path = hist.history_path(out_dir)
    history = hist.load_history(history_path)
    if history:
        _log(log, "[hist] 已加载历史样本 %d 天" % len({str(r.get("date")) for r in history}))

    # 1) 全 A 逐票快照(东财优先,新浪兜底,带本地缓存) --------------------
    cache = raw_dir / ("all_a_%s.json" % today.replace("-", ""))
    stocks: list[dict] = []
    all_a_source = None
    if cache.is_file() and not refresh:
        try:
            cached = json.loads(cache.read_text(encoding="utf-8"))
            if _cache_usable(cached):
                stocks = cached.get("rows") or []
                all_a_source = cached.get("source")
                sources.extend(cached.get("sources") or [])
                _log(log, "[cache] 全A快照 %d 只(缓存, 源=%s)" % (len(stocks), all_a_source))
            else:
                _log(log, "[cache-invalid] 当日缓存含失败记录或不完整,重新抓取")
        except (json.JSONDecodeError, OSError):
            stocks = []
    if not stocks:
        try:
            raw_rows, recs = src.fetch_all_a_em()
            stocks = src.normalize_em_rows(raw_rows)
            if len(stocks) >= 3000:
                all_a_source = "eastmoney"
                sources.extend(r.as_dict() for r in recs)
                _log(log, "[ok] 全A快照 %d 只(东财 %d 页, 含行业字段)" % (len(stocks), len(recs)))
            else:
                stocks = []
        except src.SourceError as exc:
            _record_failure(sources, warnings, exc, "东财全A失败,回退新浪")
            _log(log, "[retry] 东财全A失败,回退新浪")
    if not stocks:
        try:
            raw_rows, recs = sina.fetch_all_a_sina()
            stocks = normalize_sina_rows(raw_rows)
            all_a_source = "sina"
            sources.extend(r.as_dict() for r in recs)
            _log(log, "[ok] 全A快照 %d 只(新浪 %d 页)" % (len(stocks), len(recs)))
        except src.SourceError as exc:
            _record_failure(sources, warnings, exc, "全A快照失败")
            _log(log, "[fail] 全A快照")
    if stocks:
        cache.write_text(json.dumps({"rows": stocks, "source": all_a_source,
                                     "sources": [s for s in sources if s.get("name", "").startswith("全A")]},
                                    ensure_ascii=False), encoding="utf-8")

    missing_pages = [s for s in sources
                     if str(s.get("name", "")).startswith("全A") and "第" in str(s.get("name", ""))
                     and not s.get("ok")]
    if missing_pages:
        warnings.append("全A 缺页 %d 页(约 %d 只未纳入宽度/估值统计): %s" % (
            len(missing_pages), len(missing_pages) * 100,
            "、".join(str(s.get("name")) for s in missing_pages[:6])))

    # 2) 指数实时 -------------------------------------------------------
    hq_payload: dict[str, str] = {}
    try:
        codes = list(config.SINA_INDICES) + list(config.SINA_COMMODITIES) + list(config.SINA_FX)
        hq_payload, rec = sina.fetch_hq(codes)
        sources.append(rec.as_dict())
        _log(log, "[ok] 新浪实时报价 %d/%d 个标的" % (len(hq_payload), len(codes)))
    except src.SourceError as exc:
        _record_failure(sources, warnings, exc, "实时报价失败")

    # 3) 指数日线 -------------------------------------------------------
    klines: dict[str, list[dict]] = {}
    line_jobs = [(code, meta[0]) for code, meta in config.SINA_INDICES.items() if meta[2]]

    def grab(code: str) -> tuple[str, list[dict], dict]:
        try:
            bars, rec = sina.fetch_kline_sina(code, 1023)
            out = rec.as_dict()
            if not bars:                                # HTTP 200 但 0 根:不算成功
                out.update({"ok": False, "error": "返回 0 根 K 线"})
                warnings.append("日线 %s 返回 0 根" % code)
            return code, bars, out
        except src.SourceError as exc:
            warnings.append("日线 %s 失败: %s" % (code, exc))
            return code, [], {"name": "日线·%s" % code, "ok": False, "error": str(exc), "rows": 0}

    with ThreadPoolExecutor(max_workers=2) as pool:
        for code, bars, rec in pool.map(grab, [c for c, _ in line_jobs]):
            klines[code] = bars
            sources.append(rec)
    _log(log, "[ok] 指数日线 %d/%d" % (sum(1 for b in klines.values() if b), len(line_jobs)))

    primary_code = "sh000300"
    primary = klines.get(primary_code) or []
    trade_date = primary[-1]["date"] if primary else (date_str or today)

    # 4) 行业:优先用逐票行业字段自算,拿不到再用新浪行业板块 -----------------
    industries: list[dict] = []
    industry_source = None
    industries = metrics.industry_table(stocks) if any(s.get("industry") for s in stocks[:200]) else []
    if industries:
        industry_source = "eastmoney"
        _log(log, "[ok] 行业(逐票聚合) %d 个" % len(industries))
    else:
        try:
            text, rec = sina.fetch_industry_text()
            sources.append(rec.as_dict())
            industries = metrics.parse_sina_industry(text)
            if industries:
                industry_source = "sina"
            _log(log, "[ok] 行业板块(新浪) %d 个" % len(industries))
        except src.SourceError as exc:
            _record_failure(sources, warnings, exc, "行业板块失败")

    # 5) 涨跌停池(东财,可失败) + 近似兜底 --------------------------------
    limit_summary: dict = {}
    pool_ok = False
    pool_date = trade_date.replace("-", "")
    for kind, key in (("zt", "up"), ("dt", "down")):
        try:
            data, rec = src.fetch_limit_pool(kind, pool_date)
            sources.append(rec.as_dict())
            limit_summary[key] = int(data.get("tc") or 0)
            if kind == "zt":
                pool = data.get("pool") or []
                limit_summary["up_top"] = [{"name": p.get("n"), "streak": p.get("lbc")}
                                           for p in pool[:8]]
                limit_summary["max_streak"] = max([int(p.get("lbc") or 1) for p in pool] or [1])
            pool_ok = True
        except src.SourceError as exc:
            _record_failure(sources, warnings, exc,
                            "%s池失败(改用近似口径)" % ("涨停" if kind == "zt" else "跌停"))
    approx = metrics.limit_from_pct(stocks)
    if not pool_ok:
        limit_summary = {"up": approx["up"], "down": approx["down"],
                         "up_top": approx["up_top"], "max_streak": 1}
    limit_summary.update({"method": "exchange" if pool_ok else "approx",
                          "date": trade_date,
                          "available": bool(stocks) or pool_ok})

    # 6) 两融(东财,可失败) ----------------------------------------------
    margin: dict = {"available": False, "reason": "东财接口不可用或限流"}
    try:
        margin_rows, rec = src.fetch_margin(days=8)
        sources.append(rec.as_dict())
        if margin_rows:
            latest = margin_rows[0]
            prev = margin_rows[1] if len(margin_rows) > 1 else None
            balance = metrics.to_float(latest.get("RZYE"))
            prev_balance = metrics.to_float(prev.get("RZYE")) if prev else None
            margin = {
                "available": True,
                "as_of": str(latest.get("DIM_DATE", ""))[:10],
                "balance_yi": round(balance / 1e8, 1) if balance else None,
                "chg_yi": round((balance - prev_balance) / 1e8, 1) if (balance and prev_balance) else None,
                "share_of_float": metrics.to_float(latest.get("RZYEZB")),
                "history": [{"date": str(r.get("DIM_DATE", ""))[:10],
                             "balance_yi": round((metrics.to_float(r.get("RZYE")) or 0) / 1e8, 1)}
                            for r in reversed(margin_rows)],
            }
    except src.SourceError as exc:
        _record_failure(sources, warnings, exc, "两融失败")

    # 7) 中美国债收益率(东财,可失败) -------------------------------------
    yields: dict = {"available": False, "reason": "东财收益率接口不可用或限流"}
    try:
        yield_rows, rec = src.fetch_yields(days=10)
        sources.append(rec.as_dict())
        yields = metrics.yield_curve(yield_rows, config.YIELD_FIELDS)
    except src.SourceError as exc:
        _record_failure(sources, warnings, exc, "国债收益率失败")

    # 8) 北向(交易所已停止实时披露) --------------------------------------
    northbound = {"available": False,
                  "reason": "交易所自 2024-08-19 起停止披露沪深港通实时净买入,本页不再展示"}

    # 9) 宽基 ETF 份额(东财 f84 = 总份额,必须逐只用 stock/get 取) ----------
    etf: dict = {"available": False, "reason": "东财 ETF 接口不可用"}
    etf_rows, etf_recs, etf_warns = fetch_etfs(config.ETFS, src.fetch_etf_one, config.ETF_BREAKER)
    sources.extend(etf_recs)
    warnings.extend(etf_warns)
    if etf_rows:
        prev = _previous_etf(history, trade_date)
        prev_etf = (prev or {}).get("etf") or {}
        rows = []
        for secid, name, data in etf_rows:
            price = metrics.to_float(data.get("f43"))
            shares = metrics.to_float(data.get("f84"))
            if price is None or shares is None:
                continue
            price = price / 1000.0                      # 价格字段是 ×1000 的整数
            shares = shares                             # 份
            prev_shares = metrics.to_float(prev_etf.get(secid))
            rows.append({
                "secid": secid, "code": str(data.get("f57") or secid.split(".")[-1]),
                "name": name, "price": round(price, 3),
                "pct": (round(metrics.to_float(data.get("f170")) / 100.0, 2)
                        if metrics.to_float(data.get("f170")) is not None else None),
                "amount_yi": round((metrics.to_float(data.get("f48")) or 0) / 1e8, 2),
                "shares_yi": round(shares / 1e8, 2),
                "scale_yi": round(shares * price / 1e8, 1),
                "inflow_yi": (round((shares - prev_shares * 1e8) * price / 1e8, 2)
                              if prev_shares else None),
            })
        if rows:
            etf = {
                "available": True, "as_of": trade_date,
                "source": "东财 f84(总份额),规模 = 份额 × 收盘价",
                "has_prev": bool(prev_etf), "prev_date": (prev or {}).get("date"),
                "rows": rows,
                "total_scale_yi": round(sum(r["scale_yi"] for r in rows), 1),
                "total_shares_yi": round(sum(r["shares_yi"] for r in rows), 1),
                "amount_yi": round(sum(r["amount_yi"] for r in rows), 1),
                "inflow_yi": (round(sum(r["inflow_yi"] for r in rows if r["inflow_yi"] is not None), 2)
                              if any(r["inflow_yi"] is not None for r in rows) else None),
            }
            _log(log, "[ok] 宽基ETF %d 只, 合计规模 %.0f 亿" % (len(rows), etf["total_scale_yi"]))

    # ---------------------------------------------------------------- 计算
    breadth = metrics.breadth(stocks)
    valuation = metrics.valuation(stocks)

    index_rows = []
    for code, (name, asset, want_line) in config.SINA_INDICES.items():
        row = {"name": name, "asset": asset, "code": code, "available": False}
        live = parse_hq(code, hq_payload.get(code, "")) if hq_payload.get(code) else None
        bars = klines.get(code) or []
        if bars:
            closes = [b["close"] for b in bars]
            row.update({
                "available": True,
                "close": round(closes[-1], 2),
                "pct": live["pct"] if live else (round((closes[-1] / closes[-2] - 1) * 100, 2)
                                                 if len(closes) > 1 else None),
                "r5": metrics.trailing_return(bars, 5),
                "r20": metrics.trailing_return(bars, 20),
                "r60": metrics.trailing_return(bars, 60),
                "percentile": metrics.series_percentile(bars, min_samples=config.MIN_PERCENTILE_SAMPLES),
                "as_of": bars[-1]["date"],
                "spark": [round(c, 2) for c in closes[-60:]],
                "ma20": round(sum(closes[-20:]) / 20, 2) if len(closes) >= 20 else None,
                "ma60": round(sum(closes[-60:]) / 60, 2) if len(closes) >= 60 else None,
            })
        elif live:
            row.update({"available": True, "close": round(live["price"], 2),
                        "pct": live["pct"], "as_of": today})
        index_rows.append(row)

    commodities = []
    for code, (name, unit) in config.SINA_COMMODITIES.items():
        parsed = parse_hq(code, hq_payload.get(code, "")) if hq_payload.get(code) else None
        commodities.append({"name": name, "unit": unit,
                            "price": round(parsed["price"], 2) if parsed else None,
                            "pct": parsed["pct"] if parsed else None,
                            "available": bool(parsed)})
    fx = []
    for code, (name, unit) in config.SINA_FX.items():
        parsed = parse_hq(code, hq_payload.get(code, "")) if hq_payload.get(code) else None
        fx.append({"name": name, "unit": unit,
                   "value": round(parsed["price"], 4) if parsed else None,
                   "pct": parsed["pct"] if parsed else None,
                   "available": bool(parsed)})

    erp = {"available": False, "reason": "缺少全A中位PE或10年期国债收益率"}
    if valuation.get("pe_median") and yields.get("available") and yields["curve"].get("cn_10y") is not None:
        erp = {"available": True,
               "value": round(100.0 / valuation["pe_median"] - yields["curve"]["cn_10y"], 2),
               "pe_median": valuation["pe_median"], "cn10y": yields["curve"]["cn_10y"],
               "formula": "100 / 全A中位PE - 中国10年期国债收益率"}

    # 量能:沪深300 成交量 20 日均比(新浪日线不含成交额,用成交量,口径已在页面标注)
    amount_ratio = None
    amount_basis = "沪深300 成交量 / 20 日均量"
    if primary and len(primary) >= 21:
        vols = [b["volume"] for b in primary]
        avg20 = sum(vols[-21:-1]) / 20
        amount_ratio = round(vols[-1] / avg20, 3) if avg20 else None

    # 历史样本分位（自建 market_history.jsonl；样本不足时显式 available=False）
    pe_percentile = hist.percentile_for(history, "pe_median", valuation.get("pe_median"),
                                        trade_date=trade_date)

    # 状态打分 ---------------------------------------------------------
    hs300 = next((r for r in index_rows if r["name"] == "沪深300"), None)
    factors: dict[str, dict] = {}
    if breadth.get("adv_ratio") is not None:
        factors["breadth"] = {"weight": config.REGIME_FACTORS["breadth"][0], "available": True,
                              "score": breadth["adv_ratio"],
                              "detail": "上涨 %d / 下跌 %d 家(上涨占比 %.1f%%)" % (
                                  breadth["adv"], breadth["dec"], breadth["adv_ratio"])}
    if amount_ratio is not None:
        factors["volume"] = {"weight": config.REGIME_FACTORS["volume"][0], "available": True,
                             "score": _clamp(50 + (amount_ratio - 1) * 100),
                             "detail": "沪深300 量能 %.2fx(20 日均)" % amount_ratio}
    if hs300 and hs300.get("ma20") and hs300.get("ma60"):
        above20 = hs300["close"] > hs300["ma20"]
        above60 = hs300["close"] > hs300["ma60"]
        factors["trend"] = {"weight": config.REGIME_FACTORS["trend"][0], "available": True,
                            "score": _clamp(50 + (25 if above20 else -25) + (25 if above60 else -25)),
                            "detail": "沪深300 %s20 日线、%s60 日线" % (
                                "站上" if above20 else "跌破", "站上" if above60 else "跌破")}
    val_factor = _valuation_factor(valuation.get("pe_median"), pe_percentile)
    if val_factor:
        factors["valuation"] = val_factor
    if limit_summary.get("available"):
        up, down = limit_summary["up"], limit_summary["down"]
        streak = limit_summary.get("max_streak", 1)
        balance = (up - down) / max(up + down, 1)          # -1..1,避免涨停数一多就顶格
        factors["sentiment"] = {"weight": config.REGIME_FACTORS["sentiment"][0], "available": True,
                                "score": _clamp(50 + 50 * balance + min(10, max(0, streak - 3) * 3)),
                                "detail": "涨停 %d / 跌停 %d,最高 %d 连板" % (up, down, streak)}
    regime_calc = metrics.regime_score(factors)
    regime = {**regime_calc, "label": metrics.regime_label(regime_calc["score"], config.REGIME_BANDS),
              "factors": factors,
              "note": "权重只对可用因子归一化;缺失因子不参与打分,也不按 0 分计入。"
                      "状态分只作规则化描述,不构成择时或配置建议。"}
    regime["validation"] = (validate.validate_regime_proxy(primary) if primary
                            else {"available": False, "reason": "无沪深300日线"})

    # 回测 -------------------------------------------------------------
    backtest_result = {"enabled": False}
    if run_backtest and primary:
        closes = [b["close"] for b in primary]
        dates = [b["date"] for b in primary]
        cfg = config.BACKTEST
        split = bt.split_is_oos(closes, dates, cfg["is_end"])
        ma = bt.run_ma_strategy(closes, 20, 60, cfg["cost_bps"], cfg["slip_bps"])
        hold = bt.buy_and_hold(closes, cost_bps=cfg["cost_bps"])
        grid = bt.parameter_grid(closes, cfg["ma_fast"], cfg["ma_slow"], cfg["cost_bps"], cfg["slip_bps"])
        random_base = bt.random_baseline(closes, (ma.get("stats") or {}).get("trades", 0),
                                         cfg["random_paths"], cfg["seed"], cfg["cost_bps"], cfg["slip_bps"])
        segments = {}
        if split.get("ok"):
            for name, (a, b) in (("is", split["is"]), ("oos", split["oos"])):
                sub = closes[a:b]
                if len(sub) < 130:
                    continue
                m = bt.run_ma_strategy(sub, 20, 60, cfg["cost_bps"], cfg["slip_bps"])
                h = bt.buy_and_hold(sub, cost_bps=cfg["cost_bps"])
                segments[name] = {"range": [dates[a], dates[b - 1]],
                                  "ma": m.get("stats"), "hold": h.get("stats")}
        backtest_result = {
            "enabled": True, "index": cfg["index_name"], "source": "新浪日线",
            "range": [dates[0], dates[-1]], "is_end": cfg["is_end"],
            "cost_bps": cfg["cost_bps"], "slip_bps": cfg["slip_bps"],
            "ma": {"fast": 20, "slow": 60, "stats": ma.get("stats")},
            "hold": hold.get("stats"),
            "segments": segments, "grid": grid, "random": random_base,
            "equity_ma": [round(v, 4) for v in ma.get("equity", [])[::5]],
            "equity_hold": [round(v, 4) for v in hold.get("equity", [])[::5]],
        }

    # 图表数据(Vela 用):最近 300 根 OHLCV,time 为 epoch 毫秒
    charts: dict[str, dict] = {}
    for code in config.CHART_EMBED:
        name = config.CHART_SYMBOLS[code]
        bars = klines.get(code) or []
        if not bars:
            continue
        charts[code] = {
            "name": name,
            "timeframe": "1D",
            "bars": [{
                "time": int(datetime.strptime(b["date"], "%Y-%m-%d").timestamp() * 1000),
                "open": b["open"], "high": b["high"], "low": b["low"],
                "close": b["close"], "volume": b["volume"],
            } for b in bars[-300:]],
        }

    # 落盘 -------------------------------------------------------------
    n_failed = sum(1 for s in sources if not s.get("ok"))
    if n_failed and not warnings:                      # 计数自检:失败必有告警
        warnings.append("计数自检: 有 %d 条请求失败但未产生告警" % n_failed)

    market_block = {
        "breadth": breadth, "valuation": valuation, "limit": limit_summary,
        "amount_yi": breadth.get("amount_yi"), "amount_ratio": amount_ratio,
        "amount_basis": amount_basis,
        "indices": index_rows, "industries": industries,
        "commodities": commodities, "fx": fx,
        "margin": margin, "northbound": northbound, "yields": yields, "erp": erp,
        "etf": etf,
        "freshness": {
            "all_a": metrics.freshness(trade_date, today, config.STALE_WARN_DAYS, config.STALE_BAD_DAYS),
            "margin": metrics.freshness(margin.get("as_of"), today,
                                        config.STALE_WARN_DAYS, config.STALE_BAD_DAYS),
            "yields": metrics.freshness(yields.get("as_of"), today,
                                        config.STALE_WARN_DAYS, config.STALE_BAD_DAYS),
            "limit": metrics.freshness(limit_summary.get("date"), today,
                                       config.STALE_WARN_DAYS, config.STALE_BAD_DAYS),
        },
    }
    record = hist.build_record(trade_date, market_block, regime)
    hist_block = hist.snapshot_block(history, record, trade_date=trade_date)
    if pe_percentile.get("available"):
        _log(log, "[ok] 历史样本 %d/%d 天，中位 PE 分位 %.1f，估值因子参与打分" % (
            hist_block["samples"], hist_block["need"], pe_percentile["value"]))
    else:
        _log(log, "[hist] 历史样本 %d/%d 天，估值分位样本不足，估值因子不参与打分" % (
            hist_block["samples"], hist_block["need"]))
    snapshot = {
        "schema": "stockintel.market/1",
        "generated_at": _now_cn().strftime("%Y-%m-%d %H:%M:%S"),
        "trade_date": trade_date,
        "session": _session_now(),
        "elapsed_s": round(time.time() - t_start, 1),
        "coverage": {
            "all_a_rows": len(stocks),
            "all_a_expected": 5900,
            "sources_total": len(sources),
            "sources_ok": sum(1 for s in sources if s.get("ok")),
            "sources_failed": n_failed,
            "factors_used": len(regime_calc["used"]),
            "factors_total": len(factors),
        },
        "data_sources": {"all_a": all_a_source, "industry": industry_source},
        "market": market_block,
        "regime": regime,
        "backtest": backtest_result,
        "charts": charts,
        "sources": sources,
        "warnings": warnings,
        "history_samples": hist_block["samples"],
        "market_history": hist_block,
        "log": log,
    }

    hist.append_history(history_path, record)

    out_path = out_dir / ("market_%s.json" % trade_date.replace("-", ""))
    with open(out_path, "w", encoding="utf-8") as fh:
        json.dump(snapshot, fh, ensure_ascii=False, indent=1)
    _log(log, "[ok] snapshot -> %s (%.1f KB, %.1fs)" % (
        out_path, out_path.stat().st_size / 1024, time.time() - t_start))
    return snapshot


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="stockintel market snapshot collector")
    parser.add_argument("--date", help="交易日 YYYYMMDD(默认取指数日线最后一根)")
    parser.add_argument("--out", help="输出目录(默认 data/)")
    parser.add_argument("--no-backtest", action="store_true", help="跳过回测")
    parser.add_argument("--refresh", action="store_true", help="忽略本地缓存,强制重抓")
    args = parser.parse_args(argv)
    try:
        snap = collect(args.date, args.out, run_backtest=not args.no_backtest, refresh=args.refresh)
    except Exception:                                   # noqa: BLE001
        traceback.print_exc()
        return 2
    print(json.dumps({
        "trade_date": snap["trade_date"],
        "rows": snap["coverage"]["all_a_rows"],
        "sources_ok": "%d/%d" % (snap["coverage"]["sources_ok"], snap["coverage"]["sources_total"]),
        "regime": snap["regime"]["label"]["name"],
        "score": snap["regime"]["score"],
        "warnings": len(snap["warnings"]),
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
