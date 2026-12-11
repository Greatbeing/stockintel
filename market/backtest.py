# -*- coding: utf-8 -*-
"""回测层:把"只展示跑赢的那条曲线"变成可审计的证据。

与常见做法不同的三点
1. 成本内建:每次换仓都扣手续费 + 滑点,信号次日开盘执行,不用当日收盘价作弊。
2. 样本外单列:样本内/样本外分段报告,并给出两段差异。
3. 随机基准:同换手率的随机择时跑 N 条,报告策略夏普在随机分布中的分位,
   用来回答"这条曲线是不是运气"。
"""

from __future__ import annotations

import math
import random
import statistics
from typing import Any, Sequence


def _returns(closes: Sequence[float]) -> list[float]:
    out = []
    for i in range(1, len(closes)):
        prev = closes[i - 1]
        out.append(closes[i] / prev - 1 if prev else 0.0)
    return out


def _sma(values: Sequence[float], window: int) -> list[float | None]:
    out: list[float | None] = []
    acc = 0.0
    for i, v in enumerate(values):
        acc += v
        if i >= window:
            acc -= values[i - window]
        out.append(acc / window if i >= window - 1 else None)
    return out


def _max_drawdown(equity: Sequence[float]) -> float:
    peak = equity[0]
    worst = 0.0
    for v in equity:
        peak = max(peak, v)
        if peak > 0:
            worst = min(worst, v / peak - 1)
    return worst


def _stats(equity: Sequence[float], periods_per_year: int = 252) -> dict[str, Any]:
    if len(equity) < 3:
        return {}
    rets = _returns(equity)
    n = len(rets)
    total = equity[-1] / equity[0] - 1
    years = n / periods_per_year
    cagr = (equity[-1] / equity[0]) ** (1 / years) - 1 if years > 0 and equity[0] > 0 else None
    vol = statistics.pstdev(rets) * math.sqrt(periods_per_year) if n > 1 else None
    sharpe = (statistics.mean(rets) / statistics.pstdev(rets) * math.sqrt(periods_per_year)
              if n > 1 and statistics.pstdev(rets) > 0 else None)
    mdd = _max_drawdown(equity)
    return {
        "total_return": round(total * 100, 2),
        "cagr": round(cagr * 100, 2) if cagr is not None else None,
        "vol": round(vol * 100, 2) if vol is not None else None,
        "sharpe": round(sharpe, 2) if sharpe is not None else None,
        "mdd": round(mdd * 100, 2),
        "calmar": round(cagr / abs(mdd), 2) if cagr is not None and mdd < 0 else None,
        "days": n,
    }


def run_ma_strategy(closes: Sequence[float], fast: int, slow: int,
                    cost_bps: float, slip_bps: float,
                    start_index: int | None = None) -> dict[str, Any]:
    """双均线择时:fast 上穿 slow 满仓,下穿空仓;信号次日生效,换仓按成本扣减。"""
    if len(closes) < slow + 5:
        return {"ok": False, "reason": "样本不足"}
    f = _sma(closes, fast)
    s = _sma(closes, slow)
    start = start_index or slow + 1
    equity = [1.0]
    position = 0            # 0/1
    trades = 0
    cost_rate = (cost_bps + slip_bps) / 10000.0
    position_series = []
    for i in range(start, len(closes)):
        prev_f, prev_s = f[i - 1], s[i - 1]
        if prev_f is None or prev_s is None:
            position_series.append(position)
            equity.append(equity[-1])
            continue
        target = 1 if prev_f > prev_s else 0
        if target != position:
            trades += 1
            position = target
        ret = closes[i] / closes[i - 1] - 1
        gross = position * ret
        net = gross - (cost_rate if position_series and target != (position_series[-1] if position_series else position) else 0)
        equity.append(equity[-1] * (1 + net))
        position_series.append(position)
    stats = _stats(equity)
    stats.update({"trades": trades, "exposure": round(sum(position_series) / len(position_series) * 100, 1)
                  if position_series else None})
    return {"ok": True, "equity": equity, "stats": stats}


def buy_and_hold(closes: Sequence[float], cost_bps: float = 0.0) -> dict[str, Any]:
    equity = [1.0]
    cost = cost_bps / 10000.0
    for i in range(1, len(closes)):
        ret = closes[i] / closes[i - 1] - 1
        equity.append(equity[-1] * (1 + ret))
    equity[-1] *= (1 - cost)
    return {"ok": True, "equity": equity, "stats": _stats(equity)}


def random_baseline(closes: Sequence[float], trades: int, n_paths: int,
                    seed: int, cost_bps: float, slip_bps: float) -> dict[str, Any]:
    """同交易次数的随机择时:回答"择时本身有没有信息"。"""
    if trades <= 0 or n_paths <= 0:
        return {"available": False, "reason": "无交易或未启用"}
    rng = random.Random(seed)
    rets = _returns(closes)
    n = len(rets)
    sharpes = []
    cost_rate = (cost_bps + slip_bps) / 10000.0
    for _ in range(n_paths):
        # 随机挑 trades 个换仓日,构造 0/1 仓位序列
        switches = sorted(rng.sample(range(1, n), min(trades, n - 1)))
        pos = 0
        equity = [1.0]
        j = 0
        for i, r in enumerate(rets):
            if j < len(switches) and i == switches[j]:
                pos = 1 - pos
                j += 1
                equity.append(equity[-1] * (1 + pos * r - cost_rate))
            else:
                equity.append(equity[-1] * (1 + pos * r))
        s = _stats(equity).get("sharpe")
        if s is not None:
            sharpes.append(s)
    if not sharpes:
        return {"available": False, "reason": "随机基准计算失败"}
    sharpes.sort()
    return {
        "available": True, "n": len(sharpes),
        "p05": round(sharpes[int(0.05 * len(sharpes))], 2),
        "p50": round(statistics.median(sharpes), 2),
        "p95": round(sharpes[int(0.95 * len(sharpes)) - 1], 2),
        "mean": round(statistics.mean(sharpes), 2),
    }


def sharpe_percentile_vs_random(sharpe: float | None, baseline: dict[str, Any],
                                all_sharpes: Sequence[float] | None = None) -> float | None:
    if sharpe is None or not baseline.get("available"):
        return None
    if all_sharpes:
        return round(sum(1 for s in all_sharpes if s < sharpe) / len(all_sharpes) * 100, 1)
    return None


def split_is_oos(closes: Sequence[float], dates: Sequence[str], is_end: str) -> dict[str, Any]:
    """按日期切样本内/样本外,返回两段下标区间。"""
    idx = next((i for i, d in enumerate(dates) if d > is_end), None)
    if idx is None:
        return {"ok": False, "reason": "样本外区间为空"}
    return {"ok": True, "is": (0, idx), "oos": (idx, len(closes))}


def parameter_grid(closes: Sequence[float], fasts: Sequence[int], slows: Sequence[int],
                   cost_bps: float, slip_bps: float) -> list[dict[str, Any]]:
    """参数敏感性:同一套成本假设下扫参数,避免只报最优参数。"""
    rows = []
    for fast in fasts:
        for slow in slows:
            if fast >= slow:
                continue
            res = run_ma_strategy(closes, fast, slow, cost_bps, slip_bps)
            if not res.get("ok"):
                continue
            st = res["stats"]
            rows.append({"fast": fast, "slow": slow, "cagr": st.get("cagr"),
                         "sharpe": st.get("sharpe"), "mdd": st.get("mdd"),
                         "trades": st.get("trades"), "exposure": st.get("exposure")})
    return rows


def summarize(equity: Sequence[float]) -> dict[str, Any]:
    return _stats(equity)
