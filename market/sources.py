# -*- coding: utf-8 -*-
"""数据抓取层:统一超时、重试、耗时与来源记录。

设计原则
- 每个请求都留下 SourceRecord(接口、状态、字节、耗时、抓取时间、行数、错误),
  页面上的"数据血缘"直接由这些记录生成,不允许有"来路不明的数字"。
- 抓不到就抛 SourceError,由上层显式降级为"缺失",绝不返回 0 冒充数据。
"""

from __future__ import annotations

import json
import threading
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field, asdict
from typing import Any, Callable

from . import config

# 全局节流:同一个进程内所有线程共享,避免并发把对端打限流(实测会 502 / 断连)
_THROTTLE_LOCK = threading.Lock()
_LAST_CALL = [0.0]
MIN_INTERVAL = 0.12          # 秒


class SourceError(RuntimeError):
    """抓取失败。上层必须显式处理,不得静默替换为默认值。"""

    record = None                                     # 失败时附带 SourceRecord,供计数与血缘


@dataclass
class SourceRecord:
    name: str
    url: str
    ok: bool = False
    http: int | None = None
    bytes: int = 0
    ms: int = 0
    rows: int | None = None
    error: str | None = None
    fetched_at: str = ""
    attempts: int = 0

    def as_dict(self) -> dict:
        return asdict(self)


def _now() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S")


def fetch_json(url: str, name: str, timeout: int = 20, retries: int = 3,
               parse: Callable[[bytes], Any] | None = None) -> tuple[Any, SourceRecord]:
    """GET 一个 JSON 接口,失败重试,始终返回来源记录。"""
    rec = SourceRecord(name=name, url=url)
    last: Exception | None = None
    for attempt in range(1, retries + 1):
        rec.attempts = attempt
        with _THROTTLE_LOCK:                       # 全局限速,给对端留出余量
            wait = MIN_INTERVAL - (time.time() - _LAST_CALL[0])
            if wait > 0:
                time.sleep(wait)
            _LAST_CALL[0] = time.time()
        t0 = time.time()
        try:
            req = urllib.request.Request(url, headers=config.HEADERS)
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read()
                rec.http = resp.status
                rec.bytes = len(raw)
            rec.ms = int((time.time() - t0) * 1000)
            rec.fetched_at = _now()
            data = parse(raw) if parse else json.loads(raw.decode("utf-8", "replace"))
            rec.ok = True
            return data, rec
        except Exception as exc:                      # noqa: BLE001 - 需要兜住所有网络异常
            rec.ms = int((time.time() - t0) * 1000)
            rec.fetched_at = _now()
            rec.error = f"{type(exc).__name__}: {exc}"
            last = exc
            if attempt < retries:                     # 最后一次失败后不再空等
                time.sleep(min(5.0, 0.8 * (2 ** (attempt - 1))))
    rec.ok = False
    err = SourceError(f"{name} 抓取失败: {last}")
    err.record = rec
    raise err


# ------------------------------------------------------------------ 行情快照
CLIST_FIELDS = "f2,f3,f6,f8,f9,f10,f12,f13,f14,f20,f21,f23,f100"


def _clist_page(pn: int, fs: str, fields: str, pz: int = 100) -> dict:
    qs = urllib.parse.urlencode({
        "pn": pn, "pz": pz, "po": 1, "np": 1, "fltt": 2, "invt": 2,
        "fid": "f12", "fs": fs, "fields": fields,
    })
    return {"url": f"{config.EM_PUSH}/api/qt/clist/get?{qs}"}


def fetch_all_a(workers: int = 3) -> tuple[list[dict], list[SourceRecord]]:
    """拉全 A 逐票快照。东财单页上限 100 行,按 total 分页并并发抓取。

    单页失败不会中断整轮:先并发抓,失败的页再串行补抓两次,最后返回已拿到的行。
    调用方用 len(rows) 与 total 比对,差异写进 warnings。
    """
    first_url = _clist_page(1, config.ALL_A_FS, CLIST_FIELDS)["url"]
    first, rec0 = fetch_json(first_url, "全A快照·首页", retries=3)
    data = (first or {}).get("data") or {}
    total = int(data.get("total") or 0)
    rows: list[dict] = list(data.get("diff") or [])
    if total <= len(rows):
        rec0.rows = len(rows)
        return rows, [rec0]

    pages = (total + 99) // 100
    recs = [rec0]
    got: dict[int, list[dict]] = {}
    failed: list[int] = []

    def grab(pn: int) -> tuple[int, list[dict], SourceRecord]:
        url = _clist_page(pn, config.ALL_A_FS, CLIST_FIELDS)["url"]
        try:
            payload, rec = fetch_json(url, f"全A快照·第{pn}页", timeout=25, retries=2)
            chunk = ((payload or {}).get("data") or {}).get("diff") or []
            rec.rows = len(chunk)
            return pn, chunk, rec
        except SourceError as exc:
            rec = SourceRecord(name=f"全A快照·第{pn}页", url=url, ok=False,
                               error=str(exc), fetched_at=_now())
            return pn, [], rec

    with ThreadPoolExecutor(max_workers=workers) as pool:
        for pn, chunk, rec in pool.map(grab, range(2, pages + 1)):
            recs.append(rec)
            if chunk:
                got[pn] = chunk
            else:
                failed.append(pn)

    for pn in list(failed):                      # 串行补抓,降低被限流的概率
        time.sleep(0.25)
        url = _clist_page(pn, config.ALL_A_FS, CLIST_FIELDS)["url"]
        try:
            payload, rec = fetch_json(url, f"全A快照·第{pn}页(补)", timeout=25, retries=2)
            chunk = ((payload or {}).get("data") or {}).get("diff") or []
            rec.rows = len(chunk)
            recs.append(rec)
            if chunk:
                got[pn] = chunk
                failed.remove(pn)
        except SourceError:
            continue

    for pn in sorted(got):
        rows.extend(got[pn])
    rec0.rows = len(rows)
    if failed:
        rec0.error = "缺页 %d/%d(共缺 %d 只)" % (len(failed), pages - 1, (pages - 1 - len(got)) * 100)
    return rows, recs


def fetch_all_a_em(workers: int = 4) -> tuple[list[dict], list[SourceRecord]]:
    """东财全 A 快照(含行业字段 f100)。不可用时由上层回退到新浪。"""
    fields = "f2,f3,f6,f8,f9,f12,f14,f20,f21,f23,f100"
    first_url = _clist_page(1, config.ALL_A_FS, fields)["url"]
    first, rec0 = fetch_json(first_url, "全A·东财首页", retries=2)
    data = (first or {}).get("data") or {}
    total = int(data.get("total") or 0)
    rows = list(data.get("diff") or [])
    recs = [rec0]
    if total > len(rows):
        pages = (total + 99) // 100

        def grab(pn: int) -> tuple[int, list[dict], SourceRecord]:
            url = _clist_page(pn, config.ALL_A_FS, fields)["url"]
            try:
                payload, rec = fetch_json(url, f"全A·东财第{pn}页", timeout=25, retries=2)
                chunk = ((payload or {}).get("data") or {}).get("diff") or []
                rec.rows = len(chunk)
                return pn, chunk, rec
            except SourceError as exc:
                return pn, [], SourceRecord(name=f"全A·东财第{pn}页", url=url, ok=False,
                                            error=str(exc), fetched_at=_now())

        got: dict[int, list[dict]] = {}
        slot: dict[int, int] = {}                     # 页码 -> recs 下标
        with ThreadPoolExecutor(max_workers=workers) as pool:
            for pn, chunk, rec in pool.map(grab, range(2, pages + 1)):
                slot[pn] = len(recs)
                recs.append(rec)
                if chunk:
                    got[pn] = chunk
        # 串行补抓失败页;成功则原地替换失败记录,每页只留一条记录,成功率不被重复计数
        for pn in [p for p in range(2, pages + 1) if p not in got]:
            time.sleep(0.3)
            _, chunk, rec = grab(pn)
            if chunk:
                rec.name += "(补抓)"
                rec.attempts += recs[slot[pn]].attempts
                recs[slot[pn]] = rec
                got[pn] = chunk
        for pn in sorted(got):
            rows.extend(got[pn])
        rec0.rows = len(rows)
        if len(got) < pages - 1:
            rec0.error = "缺页 %d/%d" % (pages - 1 - len(got), pages - 1)
    return rows, recs


def normalize_em_rows(rows: list[dict]) -> list[dict]:
    """东财 f 字段 -> 统一字段。'-' 一律转 None,不做 0 填充。"""
    def f(row, key):
        value = row.get(key)
        if value in ("-", "", None):
            return None
        try:
            return float(value)
        except (TypeError, ValueError):
            return None

    out = []
    for row in rows:
        out.append({
            "code": str(row.get("f12") or ""),
            "name": row.get("f14"),
            "price": f(row, "f2"), "pct": f(row, "f3"), "amount": f(row, "f6"),
            "turnover": f(row, "f8"), "pe": f(row, "f9"),
            "mktcap_wan": f(row, "f20"), "float_wan": f(row, "f21"), "pb": f(row, "f23"),
            "industry": (row.get("f100") or "").strip() or None,
        })
    return out


def fetch_etf_one(secid: str) -> tuple[dict, SourceRecord]:
    """单只 ETF 详情。

    注意:ulist 批量接口里的 f84 与 stock/get 的 f84 不是同一个量纲
    (510300 在 ulist 里是 1.13 亿,在 stock/get 里是 594.5 亿份),
    份额必须用 stock/get 取,否则规模会差两个数量级。
    """
    qs = urllib.parse.urlencode({
        "secid": secid,
        "fields": "f43,f57,f58,f84,f85,f86,f116,f169,f170,f47,f48,f168",
    })
    url = f"{config.EM_PUSH}/api/qt/stock/get?{qs}"
    payload, rec = fetch_json(url, f"ETF·{secid}")
    rec.rows = 1 if (payload or {}).get("data") else 0
    return (payload or {}).get("data") or {}, rec


def fetch_indices() -> tuple[list[dict], SourceRecord]:
    secids = ",".join(s for s, _, _ in config.INDICES)
    qs = urllib.parse.urlencode({
        "fltt": 2, "invt": 2, "fields": "f1,f2,f3,f4,f12,f13,f14", "secids": secids,
    })
    url = f"{config.EM_PUSH}/api/qt/ulist.np/get?{qs}"
    payload, rec = fetch_json(url, "跨市场指数")
    diff = ((payload or {}).get("data") or {}).get("diff") or []
    rec.rows = len(diff)
    return diff, rec


def fetch_quotes(secids: list[str], name: str) -> tuple[list[dict], SourceRecord]:
    qs = urllib.parse.urlencode({
        "fltt": 2, "invt": 2, "fields": "f2,f3,f4,f12,f13,f14", "secids": ",".join(secids),
    })
    url = f"{config.EM_PUSH}/api/qt/ulist.np/get?{qs}"
    payload, rec = fetch_json(url, name)
    diff = ((payload or {}).get("data") or {}).get("diff") or []
    rec.rows = len(diff)
    return diff, rec


def fetch_kline(secid: str, beg: str, end: str = "20500101", klt: int = 101) -> tuple[list[dict], SourceRecord]:
    qs = urllib.parse.urlencode({
        "secid": secid,
        "fields1": "f1,f2,f3,f4,f5,f6",
        "fields2": "f51,f52,f53,f54,f55,f56,f57,f58",
        "klt": klt, "fqt": 1, "beg": beg, "end": end,
    })
    url = f"{config.EM_PUSH_HIS}/api/qt/stock/kline/get?{qs}"
    payload, rec = fetch_json(url, f"日线·{secid}")
    klines = ((payload or {}).get("data") or {}).get("klines") or []
    bars = []
    for line in klines:
        p = line.split(",")
        if len(p) < 7:
            continue
        bars.append({
            "date": p[0], "open": float(p[1]), "close": float(p[2]), "high": float(p[3]),
            "low": float(p[4]), "volume": float(p[5]), "amount": float(p[6]),
        })
    rec.rows = len(bars)
    return bars, rec


def fetch_limit_pool(kind: str, date: str) -> tuple[dict, SourceRecord]:
    """kind: 'zt'(涨停) / 'dt'(跌停)。date 形如 20261211。"""
    path = "getTopicZTPool" if kind == "zt" else "getTopicDTPool"
    qs = urllib.parse.urlencode({
        "ut": "7eea3edcaed734bea9cbfc24409ed989", "dpt": "wz.ztzt",
        "Pageindex": 0, "pagesize": 500, "sort": "fbt:asc", "date": date,
    })
    url = f"{config.EM_PUSH_EX}/{path}?{qs}"
    payload, rec = fetch_json(url, f"{'涨停' if kind == 'zt' else '跌停'}池")
    data = (payload or {}).get("data") or {}
    rec.rows = len(data.get("pool") or [])
    return data, rec


def fetch_margin(days: int = 6) -> tuple[list[dict], SourceRecord]:
    qs = urllib.parse.urlencode({
        "reportName": "RPTA_RZRQ_LSHJ", "columns": "ALL", "source": "WEB", "client": "WEB",
        "sortColumns": "DIM_DATE", "sortTypes": -1, "pageNumber": 1, "pageSize": days,
    })
    url = f"{config.EM_DATA_WEB}/api/data/v1/get?{qs}"
    payload, rec = fetch_json(url, "两融余额")
    rows = ((payload or {}).get("result") or {}).get("data") or []
    rec.rows = len(rows)
    return rows, rec


def fetch_northbound() -> tuple[dict, SourceRecord]:
    qs = urllib.parse.urlencode({
        "fields1": "f1,f2,f3,f4",
        "fields2": "f51,f52,f53,f54,f55,f56",
        "ut": "b2884a393a59ad64002292a3e90d46a5",
    })
    url = f"{config.EM_PUSH}/api/qt/kamt/get?{qs}"
    payload, rec = fetch_json(url, "北向资金")
    rec.rows = 1 if (payload or {}).get("data") else 0
    return (payload or {}).get("data") or {}, rec


def fetch_yields(days: int = 8) -> tuple[list[dict], SourceRecord]:
    qs = urllib.parse.urlencode({
        "type": "RPTA_WEB_TREASURYYIELD", "sty": "ALL", "st": "SOLAR_DATE", "sr": -1,
        "token": "894050c76af8597a853f5b408b759f5d", "p": 1, "ps": days, "pageNo": 1, "pageNum": 1,
    })
    url = f"{config.EM_DATA}/api/data/get?{qs}"
    payload, rec = fetch_json(url, "中美国债收益率")
    rows = ((payload or {}).get("result") or {}).get("data") or []
    rec.rows = len(rows)
    return rows, rec
