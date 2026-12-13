# -*- coding: utf-8 -*-
"""新浪行情源:全 A 逐票快照、指数实时、指数日线。

为什么要有这一层:东财 push2 在连续批量请求后会 502/断连,单一数据源会让整块面板
一起失效。新浪的 Market_Center / KLine 接口与东财互为备份,任一路可用即可出数,
两路都失败时页面显式标注"缺失",不猜测。
"""

from __future__ import annotations

import json
import re
import time
import urllib.parse
import urllib.request

from . import config
from .sources import SourceError, SourceRecord, _now, fetch_json

SINA_HQ = "https://hq.sinajs.cn/list="
SINA_LIST = ("https://vip.stock.finance.sina.com.cn/quotes_service/api/json_v2.php/"
             "Market_Center.getHQNodeData")
SINA_KLINE = ("https://quotes.sina.cn/cn/api/json_v2.php/CN_MarketData.getKLineData")

SINA_HEADERS = {
    "User-Agent": config.UA,
    "Referer": "https://finance.sina.com.cn/",
}


def _get_text(url: str, name: str, timeout: int = 20, retries: int = 3,
              encoding: str = "gbk") -> tuple[str, SourceRecord]:
    rec = SourceRecord(name=name, url=url)
    last: Exception | None = None
    for attempt in range(1, retries + 1):
        rec.attempts = attempt
        t0 = time.time()
        try:
            req = urllib.request.Request(url, headers=SINA_HEADERS)
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read()
                rec.http = resp.status
                rec.bytes = len(raw)
            rec.ms = int((time.time() - t0) * 1000)
            rec.fetched_at = _now()
            rec.ok = True
            return raw.decode(encoding, "replace"), rec
        except Exception as exc:                       # noqa: BLE001
            rec.ms = int((time.time() - t0) * 1000)
            rec.fetched_at = _now()
            rec.error = f"{type(exc).__name__}: {exc}"
            last = exc
            if attempt < retries:                    # 最后一次失败后不再空等
                time.sleep(min(4.0, 0.7 * (2 ** (attempt - 1))))
    err = SourceError(f"{name} 抓取失败: {last}")
    err.record = rec
    raise err


# ------------------------------------------------------------------ 全 A 快照
def _parse_sina_rows(text: str) -> list[dict]:
    """新浪返回的是 JS 对象数组(键带引号但值可能是数字),先试 json,失败再兜底。"""
    text = text.strip()
    if not text or text in ("null", "[]"):
        return []
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        fixed = re.sub(r"(?<=[{,])(\w+):", r'"\1":', text)
        try:
            return json.loads(fixed)
        except json.JSONDecodeError as exc:
            raise SourceError("新浪快照解析失败: %s" % exc)


def fetch_all_a_sina(pages: int | None = None, num: int = 100,
                     workers: int = 2) -> tuple[list[dict], list[SourceRecord]]:
    """分页拉全 A。新浪单页上限 100 条,node=hs_a 覆盖沪深京 A 股。"""
    rows: list[dict] = []
    recs: list[SourceRecord] = []
    page = 1
    while True:
        qs = urllib.parse.urlencode({
            "page": page, "num": num, "sort": "symbol", "asc": 1,
            "node": "hs_a", "symbol": "", "_s_r_a": "page",
        })
        text, rec = _get_text(f"{SINA_LIST}?{qs}", f"全A·新浪第{page}页", encoding="utf-8")
        chunk = _parse_sina_rows(text)
        rec.rows = len(chunk)
        recs.append(rec)
        if not chunk:
            break
        rows.extend(chunk)
        if pages and page >= pages:
            break
        if len(chunk) < num:
            break
        page += 1
        if page > 80:                                   # 安全阀:沪深京约 59 页
            break
        time.sleep(0.05)
    return rows, recs


# ------------------------------------------------------------------ 实时报价
def fetch_hq(codes: list[str]) -> tuple[dict[str, str], SourceRecord]:
    """批量取新浪实时报价,返回 {代码: 原始字段串}。"""
    url = SINA_HQ + ",".join(codes)
    text, rec = _get_text(url, "实时报价·新浪")
    out: dict[str, str] = {}
    for line in text.splitlines():
        m = re.match(r'var hq_str_([^=]+)="(.*)";', line.strip())
        if not m:
            continue
        payload = m.group(2)
        if payload.strip():
            out[m.group(1)] = payload
    rec.rows = len(out)
    return out, rec


# ------------------------------------------------------------------ 行业板块
def fetch_industry_text() -> tuple[str, SourceRecord]:
    url = "https://vip.stock.finance.sina.com.cn/q/view/newSinaHy.php"
    return _get_text(url, "行业板块·新浪")


# ------------------------------------------------------------------ 指数实时
def fetch_indices_sina(codes: dict[str, str]) -> tuple[dict[str, dict], SourceRecord]:
    """codes: {sina 代码: 展示名}。返回 {展示名: {price, pct, ...}}。"""
    url = SINA_HQ + ",".join(codes)
    text, rec = _get_text(url, "指数实时·新浪")
    out: dict[str, dict] = {}
    for line in text.splitlines():
        m = re.match(r'var hq_str_([^=]+)="(.*)";', line.strip())
        if not m:
            continue
        code, payload = m.group(1), m.group(2)
        fields = payload.split(",")
        if len(fields) < 6 or not fields[0]:
            continue
        name = codes.get(code)
        if not name:
            continue
        try:
            price = float(fields[3]) if code.startswith(("sh", "sz")) else float(fields[1])
            prev = float(fields[2]) if code.startswith(("sh", "sz")) else float(fields[7])
            pct = (price / prev - 1) * 100 if prev else None
        except (ValueError, IndexError):
            continue
        out[name] = {"code": code, "price": price, "pct": round(pct, 2) if pct is not None else None}
    rec.rows = len(out)
    return out, rec


# ------------------------------------------------------------------ 指数日线
def _to_epoch_ms(text: str) -> int:
    """新浪时间字段 -> epoch 毫秒。日线是 'YYYY-MM-DD',分钟线是 'YYYY-MM-DD HH:MM:SS'。"""
    from datetime import datetime as _dt
    text = (text or "").strip()
    if len(text) >= 19:
        moment = _dt.strptime(text[:19], "%Y-%m-%d %H:%M:%S")
    else:
        moment = _dt.strptime(text[:10], "%Y-%m-%d")
    return int(moment.timestamp() * 1000)


def fetch_kline_sina(symbol: str, length: int = 1023,
                     scale: int = 240) -> tuple[list[dict], SourceRecord]:
    """scale: 240=日线, 60/30/15/5=分钟线。返回 time 为 epoch 毫秒的 OHLCV。"""
    qs = urllib.parse.urlencode({"symbol": symbol, "scale": scale, "ma": "no", "datalen": length})
    text, rec = _get_text(f"{SINA_KLINE}?{qs}", f"K线·新浪 {symbol}/{scale}", encoding="utf-8")
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise SourceError("新浪 K 线解析失败: %s" % exc)
    bars = []
    for item in data or []:
        try:
            bars.append({
                "date": (item["day"] or "")[:10],
                "time": _to_epoch_ms(item["day"]),
                "open": float(item["open"]), "close": float(item["close"]),
                "high": float(item["high"]), "low": float(item["low"]),
                "volume": float(item.get("volume") or 0),
            })
        except (KeyError, TypeError, ValueError):
            continue
    rec.rows = len(bars)
    return bars, rec


if __name__ == "__main__":                              # 手工自检
    rows, recs = fetch_all_a_sina(pages=2)
    print("rows", len(rows), "recs", len(recs))
    print("sample", rows[0] if rows else None)
    idx, rec = fetch_indices_sina({"sh000001": "上证指数", "sh000300": "沪深300"})
    print("indices", idx)
    bars, rec = fetch_kline_sina("sh000300", 30)
    print("bars", len(bars), bars[-1] if bars else None)
