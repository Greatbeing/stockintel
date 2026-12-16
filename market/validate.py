# -*- coding: utf-8 -*-
"""市场状态分的离线有效性检验:状态分对未来 N 日收益有没有区分度。

只检验能用指数日线回溯的部分:趋势(25%)+ 量能(20%),口径与 collect.py 当日打分完全一致。
宽度、情绪需要逐票历史,估值自建样本尚短,这三项暂无法回测,结论里会写明。
结论按非重叠样本的 Spearman IC 与 t 值给出;无区分度就如实写"未经验证",不调参凑结论。
"""

from __future__ import annotations

import math
from typing import Any, Sequence

from . import config


def _clamp(value: float, low: float = 0.0, high: float = 100.0) -> float:
    return max(low, min(high, value))


def rank(values: Sequence[float]) -> list[float]:
    """平均秩(并列取均值),1 起。"""
    order = sorted(range(len(values)), key=lambda i: values[i])
    ranks = [0.0] * len(values)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and values[order[j + 1]] == values[order[i]]:
            j += 1
        avg = (i + j) / 2 + 1
        for k in range(i, j + 1):
            ranks[order[k]] = avg
        i = j + 1
    return ranks


def pearson(x: Sequence[float], y: Sequence[float]) -> float | None:
    n = len(x)
    if n < 3 or n != len(y):
        return None
    mx, my = sum(x) / n, sum(y) / n
    sxx = sum((a - mx) ** 2 for a in x)
    syy = sum((b - my) ** 2 for b in y)
    if sxx <= 0 or syy <= 0:
        return None
    sxy = sum((a - mx) * (b - my) for a, b in zip(x, y))
    return sxy / math.sqrt(sxx * syy)


def spearman(x: Sequence[float], y: Sequence[float]) -> float | None:
    return pearson(rank(x), rank(y))


def proxy_scores(bars: Sequence[dict]) -> list[float | None]:
    """逐日复算趋势+量能两因子的加权分(与 collect 当日口径一致),前 60 根为 None。"""
    closes = [float(b['close']) for b in bars]
    vols = [float(b.get('volume') or 0) for b in bars]
    wt = config.REGIME_FACTORS['trend'][0]
    wv = config.REGIME_FACTORS['volume'][0]
    out: list[float | None] = []
    for t in range(len(closes)):
        if t < 60:
            out.append(None)
            continue
        ma20 = sum(closes[t - 19:t + 1]) / 20
        ma60 = sum(closes[t - 59:t + 1]) / 60
        trend = _clamp(50 + (25 if closes[t] > ma20 else -25) + (25 if closes[t] > ma60 else -25))
        avg = sum(vols[t - 20:t]) / 20
        if avg <= 0:
            out.append(None)
            continue
        volume = _clamp(50 + (vols[t] / avg - 1) * 100)
        out.append((wt * trend + wv * volume) / (wt + wv))
    return out


def validate_regime_proxy(bars: Sequence[dict], horizon: int = 20, step: int | None = None,
                          min_samples: int = 20) -> dict[str, Any]:
    step = step or horizon
    if len(bars) < 60 + horizon + min_samples:
        return {'available': False, 'reason': '日线不足 %d 根' % (60 + horizon + min_samples)}
    closes = [float(b['close']) for b in bars]
    scores = proxy_scores(bars)
    xs: list[float] = []
    ys: list[float] = []
    idx: list[int] = []
    for t in range(len(closes) - horizon):
        s = scores[t]
        if s is None or not closes[t]:
            continue
        xs.append(s)
        ys.append((closes[t + horizon] / closes[t] - 1) * 100)
        idx.append(t)
    nx, ny = xs[::step], ys[::step]
    ic = spearman(xs, ys)
    ic_n = spearman(nx, ny)
    if ic is None or ic_n is None or len(nx) < min_samples:
        return {'available': False, 'reason': '有效样本不足或分数无变化'}
    n = len(nx)
    t_stat = ic_n * math.sqrt((n - 2) / max(1e-12, 1 - ic_n ** 2))
    ordered = sorted(xs)
    q1, q2 = ordered[len(ordered) // 3], ordered[2 * len(ordered) // 3]
    groups = {'低分档': [], '中分档': [], '高分档': []}
    for s, r in zip(xs, ys):
        key = '低分档' if s < q1 else ('高分档' if s >= q2 else '中分档')
        groups[key].append(r)
    buckets = [{'label': k, 'n': len(v), 'mean': round(sum(v) / len(v), 2) if v else 0.0}
               for k, v in groups.items()]
    if abs(t_stat) >= 2:
        verdict = ('有统计区分度(方向为正:分高后续收益高)' if ic_n > 0
                   else '有统计区分度但方向为负(分高后续收益反而低)')
    else:
        verdict = '无显著区分度:状态分未经验证,不应据此择时'
    return {
        'available': True, 'horizon': horizon, 'step': step,
        'n': len(xs), 'n_nonoverlap': n,
        'ic': round(ic, 3), 'ic_nonoverlap': round(ic_n, 3), 't_stat': round(t_stat, 2),
        'buckets': buckets, 'verdict': verdict,
        'range': [str(bars[idx[0]].get('date')), str(bars[idx[-1]].get('date'))],
        'scope': '仅检验可回溯的趋势+量能两因子(合计权重 45%);宽度、情绪缺逐票历史,估值自建样本尚短,三者均未检验',
    }
