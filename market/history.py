# -*- coding: utf-8 -*-
"""每日快照历史（data/market_history.jsonl）：读取、追加、分位与轨迹。

设计
- 一个交易日一行 JSON；同一交易日重复采集时原地替换，不产生重复行。
- 只存可复核的原始读数（中位 PE/PB、破净率、上涨占比、成交额、量能比、ERP、
  状态分、涨跌停家数、两融余额、10Y 国债、ETF 份额），不存衍生判断；缺失写 null，不补 0。
- 线上（GitHub Pages workflow）把本文件持久化在独立分支 market-history：
  每次运行前恢复、采集后提交；本地运行直接写 data/ 下的同名文件。
- 分位需要足够样本（默认 240 个交易日）；样本不足时显式返回 available=False，
  给出当前样本数与所需天数，绝不外推或用假分位顶替。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Sequence

from . import config, metrics

FILENAME = "market_history.jsonl"
TAIL_SIZE = 60
_TAIL_KEYS = (
    "date", "pe_median", "pb_median", "below_book_ratio", "adv_ratio",
    "amount_yi", "amount_ratio", "erp", "regime_score", "limit_up", "limit_down",
    "margin_balance_yi", "cn_10y",
)


def history_path(out_dir: str | Path) -> Path:
    return Path(out_dir) / FILENAME


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def load_history(path: str | Path) -> list[dict]:
    """读取历史文件；坏行与空行跳过，结果按日期升序。"""
    path = Path(path)
    if not path.is_file():
        return []
    rows: list[dict] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(row, dict) and row.get("date"):
            rows.append(row)
    rows.sort(key=lambda r: str(r.get("date")))
    return rows


def merge_record(history: Sequence[dict], record: dict) -> list[dict]:
    """把一条记录合并进历史（同一交易日原地替换），返回日期升序的新列表。"""
    rows = [r for r in history if str(r.get("date")) != str(record.get("date"))]
    rows.append(record)
    rows.sort(key=lambda r: str(r.get("date")))
    return rows


def append_history(path: str | Path, record: dict) -> list[dict]:
    """按日期去重追加一条记录，返回合并后的完整历史（日期升序）。"""
    path = Path(path)
    rows = merge_record(load_history(path), record)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        for row in rows:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
    return rows


def build_record(trade_date: str, market: dict, regime: dict) -> dict:
    """从快照的 market / regime 块抽取一行历史记录。"""
    valuation = market.get("valuation") or {}
    breadth = market.get("breadth") or {}
    limit = market.get("limit") or {}
    margin = market.get("margin") or {}
    yields = market.get("yields") or {}
    erp = market.get("erp") or {}
    etf = market.get("etf") or {}
    curve = yields.get("curve") or {}
    etf_shares = {}
    if etf.get("available"):
        for row in etf.get("rows") or []:
            secid, shares = row.get("secid"), row.get("shares_yi")
            if secid and _is_number(shares):
                etf_shares[str(secid)] = shares
    return {
        "date": trade_date,
        "pe_median": valuation.get("pe_median"),
        "pb_median": valuation.get("pb_median"),
        "below_book_ratio": valuation.get("below_book_ratio"),
        "adv_ratio": breadth.get("adv_ratio"),
        "amount_yi": breadth.get("amount_yi"),
        "amount_ratio": market.get("amount_ratio"),
        "erp": erp.get("value") if erp.get("available") else None,
        "regime_score": regime.get("score"),
        "limit_up": limit.get("up"),
        "limit_down": limit.get("down"),
        "margin_balance_yi": margin.get("balance_yi") if margin.get("available") else None,
        "cn_10y": curve.get("cn_10y") if yields.get("available") else None,
        "etf": etf_shares,
    }


def _series(history: Sequence[dict], key: str, exclude_date: str | None = None) -> list[float]:
    out = []
    for row in history:
        if exclude_date is not None and str(row.get("date")) == str(exclude_date):
            continue
        value = row.get(key)
        if _is_number(value):
            out.append(float(value))
    return out


def percentile_for(history: Sequence[dict], key: str, value: Any,
                   trade_date: str | None = None,
                   min_samples: int | None = None) -> dict:
    """当前值在历史样本（可选排除同一交易日旧记录）中的分位。

    样本不足时返回 available=False、n=样本数、need=所需样本数；
    不返回估算值。当前值缺失时返回 available=False 且 reason=当前值缺失。
    """
    need = config.MIN_PERCENTILE_SAMPLES if min_samples is None else int(min_samples)
    prior = _series(history, key, exclude_date=trade_date)
    if not _is_number(value):
        return {"available": False, "reason": "当前值缺失", "n": len(prior)}
    series = prior + [float(value)]
    return metrics.percentile_or_none(series, float(value), need)


def tail(history: Sequence[dict], size: int = TAIL_SIZE) -> list[dict]:
    """最近 size 条紧凑记录，供快照内嵌与页面绘制轨迹（不含 ETF 明细）。"""
    rows = []
    for row in list(history)[-size:]:
        rows.append({key: row.get(key) for key in _TAIL_KEYS})
    return rows


def snapshot_block(history: Sequence[dict], record: dict,
                   trade_date: str | None = None) -> dict:
    """给快照内嵌的历史视图：样本数、PE/PB/ERP 分位与最近 60 个样本轨迹。

    - 样本数按交易日去重（今日记录替换同日期旧记录，不会重复计数）。
    - 分位在样本不足 need 个交易日时返回 available=False，不估算。
    """
    trade_date = trade_date or str(record.get("date"))
    merged = merge_record(history, record)
    samples = len(merged)
    need = config.MIN_PERCENTILE_SAMPLES
    percentiles = {
        key: percentile_for(history, key, record.get(key), trade_date=trade_date)
        for key in ("pe_median", "pb_median", "erp")
    }
    return {
        "samples": samples,
        "need": need,
        "remaining": max(0, need - samples),
        # 估值分位真正可用（有效 PE 样本也够）才算 ready，避免天数够但缺 PE 时误报已启用
        "ready": bool(percentiles["pe_median"].get("available")),
        "percentiles": percentiles,
        "tail": tail(merged),
    }
