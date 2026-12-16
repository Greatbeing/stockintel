# -*- coding: utf-8 -*-
"""把一份 snapshot 渲染成一个多面板站点(目录页 + 面板页)。

与"堆数据"的区别
- 每个面板都回答三个问题:现在是什么状态、由哪几个因子决定、有哪些可核对的阈值。
- 每个面板都标注研究框架、口径是什么、哪里可能不准。
- 全部页面零 JS、零外部请求,一份 snapshot 生成全站,任何一个数字都能在 JSON 里找到。
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import shutil
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
from pathlib import Path
from xml.sax.saxutils import escape as xml_escape

from .build_html import CSS, all_a_source_label, esc, industry_source_label, num, pct
from . import config, history as hist

_FACTOR_NAMES = {
    "breadth": "宽度", "volume": "量能", "trend": "趋势",
    "valuation": "估值", "sentiment": "情绪",
}
_FRAMEWORK_01 = " × ".join(
    "%s %d%%" % (_FACTOR_NAMES.get(name, name), round(weight * 100))
    for name, (weight, _desc) in config.REGIME_FACTORS.items()
)

PANELS = [
    {
        "id": "breadth", "no": "01", "title": "市场状态与宽度",
        "sub": "宽度、量能、趋势、估值、情绪五个维度的描述性状态分",
        "framework": "%s 共 %d 因子加权，缺失因子不参与" % (
            _FRAMEWORK_01, len(config.REGIME_FACTORS)),
    },
    {
        "id": "rotation", "no": "02", "title": "行业轮动",
        "sub": "各行业涨跌、成分宽度、成交额集中度与领涨股；轮动是扩散还是收敛",
        "framework": "行业涨跌中位数 × 成分宽度 × 成交额占比 × 领涨股",
    },
    {
        "id": "valuation", "no": "03", "title": "估值与股债性价比",
        "sub": "估值水平、股债相对溢价与历史分位",
        "framework": "PE/PB 中位 × 破净率 × ERP × 历史分位（样本不足就不给）",
    },
    {
        "id": "rates", "no": "04", "title": "利率与流动性",
        "sub": "中债曲线、中美利差、两融杠杆、北向（已停止披露）",
        "framework": "曲线水平 × 期限结构 × 中美利差 × 杠杆资金",
    },
    {
        "id": "cross", "no": "05", "title": "跨资产与商品",
        "sub": "股、债、商品、黄金、美元与汇率的当日方向组合",
        "framework": "风险资产 × 避险资产 × 美元流动性 × 商品通胀",
    },
    {
        "id": "backtest", "no": "06", "title": "策略验证",
        "sub": "双均线规则的成本、样本内外分段、随机基准与参数网格",
        "framework": "成本内建 × 样本内外分段 × 参数网格 × 随机基准",
    },
    {
        "id": "etf", "no": "07", "title": "宽基 ETF 资金流",
        "sub": "份额申赎与二级市场成交额是两回事：净流入 = Δ份额 × 收盘价",
        "framework": "份额(f84) × 价格 = 规模；净流入 = Δ份额 × 收盘价",
    },
    {
        "id": "watch", "no": "08", "title": "明日观察",
        "sub": "宽基指数相对 20 / 60 日均线的位置与对应点位",
        "framework": "收盘 × MA20 / MA60 × 距收盘幅度；只列确定性条件，不预测方向",
    },
]



DEFAULT_DESCRIPTION = (
    "stockintel 市场实验室：以公开行情接口逐日计算 A 股市场状态、估值与股债性价比、"
    "行业轮动、利率流动性、宽基 ETF 份额变化与均线位置；每个数字标注来源与数据时间，"
    "缺失显式留白，只做状态描述，不构成投资建议。"
)


# ------------------------------------------------------------------ 公共块
def page(title: str, body: str, active: str = "", description: str = "") -> str:
    nav = "".join(
        f'<a class="nav{" on" if p["id"] == active else ""}" href="{p["id"]}.html">'
        f'<b>{p["no"]}</b>{esc(p["title"])}</a>'
        for p in PANELS)
    desc = description or DEFAULT_DESCRIPTION
    return f"""<!DOCTYPE html>
<html lang="zh-CN"><head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="description" content="{esc(desc)}">
<meta property="og:title" content="{esc(title)}">
<meta property="og:description" content="{esc(desc)}">
<meta property="og:type" content="website">
<meta name="theme-color" content="#1d3f66">
<link rel="alternate" type="application/rss+xml" title="stockintel 市场实验室订阅源" href="feed.xml">
<link rel="icon" href="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 16 16'%3E%3Crect width='16' height='16' rx='3' fill='%231d3f66'/%3E%3Cpath d='M3 11l3-4 3 2 4-6' stroke='%23fff' fill='none' stroke-width='1.6'/%3E%3C/svg%3E">
<title>{esc(title)}</title><style>{CSS}{EXTRA_CSS}</style></head>
<body><a class="skip" href="#main">跳到正文</a><div class="wrap" id="main">
<nav class="topnav"><a class="home" href="index.html">stockintel · 市场实验室</a>{nav}
<a class="nav chart" href="chart.html">K 线</a>
</nav>
{body}
<footer>
  由 stockintel.market 生成 · 数据日 <b>{esc(CURRENT.get('trade_date') or '—')}</b> ·
  {esc(config.DISCLAIMER)}
</footer></div></body></html>"""


EXTRA_CSS = """
.topnav{display:flex;gap:4px;flex-wrap:wrap;align-items:center;padding:14px 0;
  border-bottom:1px solid var(--line);margin-bottom:6px}
.topnav .home{font-weight:700;margin-right:10px;text-decoration:none;color:var(--ink);font-size:16px}
.topnav a.nav{display:flex;gap:6px;align-items:center;padding:6px 10px;border-radius:8px;
  text-decoration:none;color:var(--sub);font-size:13.5px;border:1px solid transparent}
.topnav a.nav b{font-size:11px;opacity:.6;font-weight:600}
.topnav a.nav:hover{background:rgba(127,127,127,.08)}
.topnav a.nav.on{background:var(--card);border-color:var(--line);color:var(--ink);font-weight:600}
.panel-head{padding:22px 0 6px}
.panel-head .no{color:var(--accent);font-size:13px;letter-spacing:3px;font-weight:600}
.panel-head h1{font-size:30px;margin:6px 0 4px}
.panel-head .sub{color:var(--sub);font-size:14.5px}
.panel-head .qt{margin-top:10px;font-size:12.5px;color:var(--sub);
  border-left:3px solid var(--line);padding-left:10px}
.verdict{background:var(--card);border:1px solid var(--line);border-left:4px solid var(--accent);
  border-radius:10px;padding:16px 18px;margin:16px 0}
.verdict .big{font-size:22px;font-weight:700;margin-bottom:6px}
.verdict p{margin:6px 0 0;color:var(--sub);font-size:14px}
.trigger{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:14px 18px}
.trigger ol{margin:6px 0 0;padding-left:20px;font-size:13.5px}
.trigger li{margin:6px 0;color:var(--sub)}
.trigger li b{color:var(--ink)}
.cards-index{display:grid;grid-template-columns:repeat(3,1fr);gap:12px}
@media(max-width:900px){.cards-index{grid-template-columns:repeat(2,1fr)}}
@media(max-width:560px){.cards-index{grid-template-columns:1fr}}
.pcard{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:18px;
  text-decoration:none;color:inherit;display:block}
.pcard:hover{border-color:var(--accent)}
.pcard .no{color:var(--accent);font-size:12px;letter-spacing:2px;font-weight:600}
.pcard h3{margin:6px 0 6px;font-size:19px}
.pcard p{margin:0;color:var(--sub);font-size:13.5px}
.pcard .meta{margin-top:10px;font-size:12px;color:var(--sub);border-top:1px solid var(--line);padding-top:8px}
.kv{display:grid;grid-template-columns:repeat(4,1fr);gap:10px}
@media(max-width:900px){.kv{grid-template-columns:repeat(2,1fr)}}
@media(max-width:560px){.kv{grid-template-columns:1fr}}
.kv .item{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:12px 14px}
.kv .item .k{font-size:12px;color:var(--sub)}
.kv .item .v{font-size:22px;font-weight:700;margin-top:2px}
.kv .item .s{font-size:12px;color:var(--sub);margin-top:2px}
.kv .item .spark{margin:6px 0 4px;max-width:100%;height:auto}
.progress{height:6px;border-radius:3px;background:var(--bar);overflow:hidden;margin-top:6px}
.progress i{display:block;height:100%;background:var(--accent)}
.skip{position:absolute;left:-9999px;top:8px;z-index:9;background:var(--card);color:var(--ink);
  border:1px solid var(--accent);border-radius:8px;padding:8px 12px;text-decoration:none}
.skip:focus{left:8px}
"""

CURRENT: dict = {}


def kv(items) -> str:
    return '<div class="kv">' + "".join(
        f'<div class="item"><div class="k">{esc(k)}</div><div class="v">{v}</div>'
        f'<div class="s">{s}</div></div>' for k, v, s in items) + "</div>"


def head(panel: dict) -> str:
    return f"""
<div class="panel-head">
  <div class="no">PANEL {panel['no']}</div>
  <h1>{esc(panel['title'])}</h1>
  <div class="sub">{esc(panel['sub'])}</div>
  <div class="qt">框架：{esc(panel['framework'])}</div>
</div>"""


def verdict(text: str, detail: str) -> str:
    return f'<div class="verdict"><div class="big">{text}</div><p>{detail}</p></div>'


def triggers(items) -> str:
    return ('<h2><em>观察阈值</em>什么情况下页面状态描述会改变</h2><div class="trigger"><ol>'
            + "".join(f"<li>{t}</li>" for t in items) + "</ol></div>")


def limits(items) -> str:
    return ('<h2><em>口径与局限</em>这些数字哪里可能不准</h2><div class="trigger"><ol>'
            + "".join(f"<li>{t}</li>" for t in items) + "</ol></div>")


def data_health(snap: dict) -> str:
    cov = snap["coverage"]
    fresh = snap["market"].get("freshness", {})
    names = {"all_a": "全A快照", "margin": "两融", "yields": "国债收益率", "limit": "涨跌停池"}
    level = "ok"
    labels = []
    for key, item in fresh.items():
        if item.get("level") == "bad":
            level = "bad"
        elif item.get("level") == "warn" and level == "ok":
            level = "warn"
        if item.get("lag_days"):
            labels.append("%s 滞后 %d 个交易日" % (names.get(key, key), item["lag_days"]))
    text = (f"数据日 <b>{esc(snap['trade_date'])}</b> · 生成 {esc(snap['generated_at'])} · "
            f"{esc(snap['session'])} · 采集 {snap['elapsed_s']}s · "
            f"数据源 {cov['sources_ok']}/{cov['sources_total']} · 逐票 {cov['all_a_rows']:,} 只")
    failed = cov.get("sources_failed", cov["sources_total"] - cov["sources_ok"])
    warns = snap.get("warnings") or []
    if (failed or warns) and level == "ok":
        level = "warn"
    text += f" · 失败 {failed} · 告警 {len(warns)}"
    if labels:
        text += " · " + "；".join(esc(x) for x in labels)
    return f'<div class="banner {level}">{text}</div>'


def regime_validation(regime: dict) -> str:
    """状态分离线检验结果。无区分度就写无区分度,不美化。"""
    v = (regime or {}).get("validation") or {}
    title = '<h2><em>检验</em>状态分有没有预测力</h2>'
    if not v.get("available"):
        return (title + '<div class="banner warn">未经验证：'
                + esc(v.get("reason", "本次快照未做离线检验")) + '</div>')
    rows = "".join(f"<tr><td>{esc(b['label'])}</td><td>{b['n']}</td><td>{pct(b['mean'])}</td></tr>"
                   for b in v.get("buckets", []))
    cls = "ok" if abs(v.get("t_stat") or 0) >= 2 else "warn"
    items = kv([
        ("Spearman IC（全部）", num(v["ic"], 3), "%d 个交易日，窗口重叠" % v["n"]),
        ("IC（非重叠）", num(v["ic_nonoverlap"], 3), "每 %d 日取一次，%d 个样本" % (v["step"], v["n_nonoverlap"])),
        ("t 值", num(v["t_stat"]), "|t| ≥ 2 才算有区分度"),
        ("检验区间", esc(v["range"][0]) + " → " + esc(v["range"][1]), "未来 %d 日沪深300收益" % v["horizon"]),
    ])
    return (title + f'<div class="banner {cls}">{esc(v["verdict"])}</div>' + items
            + '<div class="scroll"><table><thead><tr><th>分档（三分位）</th><th>样本</th>'
            + f'<th>未来 {v["horizon"]} 日平均收益</th></tr></thead><tbody>{rows}</tbody></table></div>'
            + f'<div class="note">{esc(v["scope"])}。无区分度就写无区分度，不为好看调参数。</div>')


# ------------------------------------------------------------------ 面板 01
def panel_breadth(snap: dict) -> str:
    m = snap["market"]
    b, lim = m["breadth"], m["limit"]
    regime = snap["regime"]
    score = regime["score"]
    score_text = f"{score:.1f}" if score is not None else "—"
    label = regime["label"]["name"]
    factors = []
    for name, factor in regime["factors"].items():
        title = _FACTOR_NAMES.get(name, name)
        if factor.get("available"):
            factors.append(f"<tr><td>{title}</td><td>{factor['weight']:.0%}</td>"
                           f"<td>{factor.get('score', 0):.0f}</td>"
                           f"<td class='note'>{esc(factor.get('detail', ''))}</td></tr>")
        else:
            factors.append(f"<tr><td>{title}</td><td>{factor['weight']:.0%}</td><td>—</td>"
                           f"<td class='note'>未参与：{esc(factor.get('reason', '缺失'))}</td></tr>")
    adv = b.get("adv_ratio")
    if adv is None:
        tone = "无有效逐票样本"
        adv_text = "—"
    else:
        adv_text = f"{adv:.1f}%"
        if adv >= 60:
            tone = "普涨，上涨家数占多数"
        elif adv >= 50:
            tone = "多数上涨，指数涨跌可能分化"
        elif adv >= 40:
            tone = "多空僵持"
        else:
            tone = "普跌，下跌家数占多数"
    ratio = m.get("amount_ratio")
    ratio_text = f"{ratio:.2f}x" if ratio is not None else "—"
    hs300 = next((i for i in m.get("indices") or [] if i.get("name") == "沪深300"), {})
    mh = snap.get("market_history") or {}
    hist_samples = mh.get("samples", snap.get("history_samples", 1))
    need = mh.get("need", config.MIN_PERCENTILE_SAMPLES)
    val_factor = (regime.get("factors") or {}).get("valuation") or {}
    valuation_trigger = (
        f"全 A 中位 PE 自建历史分位已参与打分（{esc(val_factor.get('detail', ''))}）："
        "分位 ≥80 时估值因子 ≥80 分、≤20 时 ≤20 分（分位越高表示相对历史越高）。"
        if val_factor.get("available") else
        f"全 A 中位 PE 的历史分位需要 <b>{need} 个交易日</b>样本（当前 {hist_samples} 天，"
        f"还差 {max(0, need - hist_samples)} 天）；达到之前估值因子不参与打分，权重按可用因子归一化。"
    )
    return f"""
{head(PANELS[0])}
{data_health(snap)}
{verdict(f"状态分 {score_text} · {label}", f"上涨占比 {adv_text}，{tone}；"
    f"涨停 {lim['up']} 家、跌停 {lim['down']} 家，量能 {ratio_text}（沪深300，20 日均）。")}
<h2><em>因子</em>状态分是怎么来的</h2>
<div class="scroll"><table>
<thead><tr><th>因子</th><th>权重</th><th>得分</th><th>依据</th></tr></thead>
<tbody>{''.join(factors)}</tbody></table></div>
<div class="note">覆盖率 {regime['coverage']:.0%}：缺失因子不参与加权，也不按 0 分计入——
所以这里的分数是"已知信息的加权平均"，不是"全部信息都在"。状态分是规则化加权结果，
只作状态描述，不构成择时或配置建议。</div>
{regime_validation(regime)}
<h2><em>宽度</em>全市场涨跌分布</h2>
{kv([
    ("上涨 / 下跌 / 平盘", f"{b['adv']:,} / {b['dec']:,} / {b['flat']:,}", f"样本 {b['total']:,} 只"),
    ("个股中位涨跌", pct(b.get("median_pct")), f"均值 {pct(b.get('mean_pct'))}"),
    ("涨幅 ≥5%", f"{b['up_5pct']:,} 只", "强势股"),
    ("跌幅 ≤-5%", f"{b['down_5pct']:,} 只", "弱势股"),
])}
<h2><em>成交</em>量能与涨跌停</h2>
{kv([
    ("两市成交额", f"{b['amount_yi']:,.0f} 亿" if b.get("amount_yi") else "—", "逐票求和"),
    ("量能比", f"{ratio:.2f}x" if ratio is not None else "—", m.get("amount_basis", "")),
    ("涨停 / 跌停", f"{lim['up']} / {lim['down']}",
     "交易所口径" if lim.get("method") == "exchange" else "近似口径"),
    ("最高连板", f"{lim.get('max_streak', 1)} 板", "连板高度"),
])}
{_history_trend_html(snap, [
    ("状态分", "regime_score", "", 1),
    ("上涨占比（%）", "adv_ratio", "%", 1),
    ("两市成交额（亿）", "amount_yi", "", 0),
    ("沪深300量能比", "amount_ratio", "x", 2),
])}
{triggers([
    "上涨占比低于 <b>40%</b>：宽度因子得分低于 40；高于 <b>60%</b>：宽度因子得分高于 60（满分 100，中性 50）。",
    f"沪深300 收盘相对 20 日线（当前 MA20 {num(hs300.get('ma20'))}）与 60 日线（当前 MA60 {num(hs300.get('ma60'))}）："
    "趋势因子按站上/跌破两条均线的组合取 0 / 50 / 100 分。",
    "涨停与跌停家数接近：情绪因子得分回落至 50 附近；连板高度上升时加成增加"
    "（公式：50 + 50 × (涨停 − 跌停) / (涨停 + 跌停) + 连板加成）。",
    "量能比升至 <b>1.4 倍</b>时：量能因子得分为 90 分（公式：50 + (量能比 − 1) × 100），"
    "高于或低于 1.0 倍时按同一线性公式增减；若同时上涨占比下降，则宽度与量能两因子方向不一致。",
    valuation_trigger,
])}
{limits([
    "宽度用逐票快照计数，样本来自" + all_a_source_label(snap) + "（本次 " + f"{b['total']:,}" + " 只），"
    "与交易所公布家数存在差异。",
    "涨跌停优先用交易所口径的池子；接口不可用时按板块价格笼子近似，会在 ST 与新股上出现偏差。",
    '量能比用沪深300 成交量（新浪日线不含成交额），与「两市成交额」不是同一口径。',
    "交易日按工作日估算，未接节假日日历，长假附近的滞后天数会偏高。",
])}"""


# ------------------------------------------------------------------ 面板 02
def panel_rotation(snap: dict) -> str:
    inds = snap["market"]["industries"]
    if not inds:
        return head(PANELS[1]) + data_health(snap) + \
            '<div class="banner warn">行业接口本次未返回数据，本面板缺失（不做插补）。</div>'
    up = [i for i in inds if i["pct"] > 0]
    down = [i for i in inds if i["pct"] < 0]
    spread = (inds[0]["pct"] - inds[-1]["pct"]) if inds else None
    top_share = sum(i["amount_yi"] for i in inds[:5])
    total_share = sum(i["amount_yi"] for i in inds) or 1
    concentration = top_share / total_share * 100

    def table(items):
        rows = "".join(
            f"<tr><td>{esc(i['industry'])}</td><td>{i['members']}</td><td>{pct(i['pct'])}</td>"
            f"<td>{num(i['amount_yi'], 0)}</td><td class='note'>{esc(i.get('leader') or '—')}</td></tr>"
            for i in items)
        return ("<div class='scroll'><table><thead><tr><th>行业</th><th>成分</th><th>涨跌</th>"
                "<th>成交额(亿)</th><th>领涨</th></tr></thead><tbody>" + rows + "</tbody></table></div>")

    tone = "扩散（多数行业上涨）" if len(up) > len(down) * 1.5 else (
        "收敛（涨跌参半）" if len(up) >= len(down) * 0.7 else "普跌（下跌行业占多数）")
    return f"""
{head(PANELS[1])}
{data_health(snap)}
{verdict(f"{len(up)} 涨 / {len(down)} 跌", f"轮动{tone}；最强 {esc(inds[0]['industry'])} "
    f"{pct(inds[0]['pct'])}，最弱 {esc(inds[-1]['industry'])} {pct(inds[-1]['pct'])}；"
    f"首尾差 {num(spread)} 个百分点。")}
<h2><em>结构</em>涨跌分化与成交额集中度</h2>
{kv([
    ("上涨行业", f"{len(up)} / {len(inds)}", "行业口径"),
    ("首尾涨跌差", f"{num(spread)} pct", "衡量分化程度"),
    ("前 5 行业成交占比", f"{concentration:.1f}%", "成交额集中度"),
    ("最强行业成分", f"{inds[0]['members']} 只", esc(inds[0].get('leader') or '')),
])}
<h2><em>领涨</em>涨幅居前行业</h2>
{table(inds[:10])}
<h2><em>领跌</em>跌幅居前行业</h2>
{table(list(reversed(inds[-10:])))}
{triggers([
    "最强行业成交额占比连续 3 日上升且涨幅居前：成交集中度上行、领涨延续（需逐日快照对比，本页仅展示当日）。",
    f"首尾涨跌差扩大到 <b>6 个百分点</b>以上（当前 {num(spread)}）：行业分化处于高位（6 个百分点为本页展示分档）。",
    "上涨行业数低于 <b>10 个</b>：下跌行业占绝大多数，呈普跌格局。",
    "领涨行业前三名每日更换：轮动速度快、缺乏持续性（需连续快照对比，本页仅展示当日）。",
])}
{limits([
    "行业分类来源：" + industry_source_label(snap) + "（本次 " + f"{len(inds)}" + " 个），"
    "与申万一级等第三方分类口径不同，跨站数字不可直接比。",
    "行业涨跌：逐票聚合时取成分股涨跌中位数（至少 5 只成分）；新浪行业板块时为接口给出的板块涨跌。",
    "成交额占比只反映成交分布，不区分主动买卖方向。",
    "领涨股为数据源给出的当日涨幅第一，不代表该股属于行业龙头。",
])}"""


# ------------------------------------------------------------------ 面板 03
def _trend_block(title: str, tail: list[dict], key: str, unit: str = "", digits: int = 2) -> str:
    """近 60 个样本的纯静态 SVG 轨迹（零 JS）；样本不足 2 个时明说。"""
    pts = []
    for row in tail:
        value = row.get(key)
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            pts.append((str(row.get("date") or ""), float(value)))
    if len(pts) < 2:
        return (f'<div class="item"><div class="k">{esc(title)}</div>'
                f'<div class="s">仅有 {len(pts)} 个样本，至少 2 个样本才绘制轨迹</div></div>')
    values = [v for _, v in pts]
    lo, hi = min(values), max(values)
    span = (hi - lo) or 1.0
    width, height = 260, 56
    coords = " ".join(
        f"{4 + i * (width - 8) / (len(values) - 1):.1f},"
        f"{height - 4 - (v - lo) / span * (height - 8):.1f}"
        for i, v in enumerate(values))
    return (
        f'<div class="item"><div class="k">{esc(title)}</div>'
        f'<svg class="spark" width="{width}" height="{height}" viewBox="0 0 {width} {height}" '
        f'role="img" aria-label="近 {len(values)} 个样本 {esc(title)} 轨迹">'
        f'<polyline points="{coords}" fill="none" stroke="var(--accent)" stroke-width="1.8"/></svg>'
        f'<div class="s">{esc(pts[0][0])} → {esc(pts[-1][0])} · 最低 {lo:,.{digits}f}{unit} · '
        f'最高 {hi:,.{digits}f}{unit} · 最新 {values[-1]:,.{digits}f}{unit}</div></div>')


def _history_trend_html(snap: dict, series: list[tuple[str, str, str, int]]) -> str:
    """用快照内嵌的近 60 个历史样本画轨迹;样本不足 2 天时返回空串(诚实留白)。"""
    mh = snap.get("market_history") or {}
    tail = mh.get("tail") or []
    if len(tail) < 2:
        return ""
    blocks = "".join(_trend_block(title, tail, key, unit=unit, digits=digits)
                     for title, key, unit, digits in series)
    return ('<h2><em>轨迹</em>近 %d 个样本（共 %d 天）</h2>' % (len(tail), mh.get("samples", 0))
            + '<div class="kv">' + blocks + '</div>'
            + '<div class="note">轨迹取最近 %d 个交易日样本，缺失值不补点；口径与当日读数一致，'
              '状态分只作描述、不作择时依据。</div>' % len(tail))


def panel_valuation(snap: dict) -> str:
    m = snap["market"]
    v, y, erp = m["valuation"], m["yields"], m["erp"]
    mh = snap.get("market_history") or {}
    hist = mh.get("samples", snap.get("history_samples", 1))
    need = mh.get("need", config.MIN_PERCENTILE_SAMPLES)
    remaining = mh.get("remaining", max(0, need - hist))
    pcts = mh.get("percentiles") or {}
    pe_pct = pcts.get("pe_median") or {}
    pb_pct = pcts.get("pb_median") or {}
    erp_pct = pcts.get("erp") or {}
    tail = mh.get("tail") or []

    def pct_item(item: dict, name: str) -> tuple[str, str]:
        if item.get("available"):
            return f"{item['value']:.1f}%", f"n={item['n']} 个交易日；分位越高表示{name}相对历史越高"
        return "—", "样本不足（当前 %d / %d 天）" % (hist, need)

    pe_pct_text, pe_pct_sub = pct_item(pe_pct, "中位 PE ")
    if not pe_pct.get("available"):
        pe_pct_sub = "样本不足（需 ≥%d 个交易日，当前 %d 天）" % (need, hist)
    pb_pct_text, pb_pct_sub = pct_item(pb_pct, "中位 PB ")
    erp_pct_text, erp_pct_sub = pct_item(erp_pct, "ERP ")
    erp_text = f"{erp['value']:.2f}%" if erp.get("available") else "—"
    if erp.get("available"):
        if erp["value"] >= 2.5:
            judge = "ERP ≥ 2.5%：股票盈利收益率相对 10Y 国债的溢价处于高位"
        elif erp["value"] >= 1.0:
            judge = "ERP 在 1.0%–2.5% 之间：股债相对溢价处于中间区间"
        else:
            judge = "ERP < 1.0%：股票盈利收益率相对 10Y 国债的溢价偏低"
    else:
        judge = "缺数据，无法计算 ERP"
    below = f"{v['below_book_ratio']:.1f}%" if v.get("below_book_ratio") is not None else "—"
    pe_note = ""
    if pe_pct.get("available"):
        pe_note = "；中位 PE 处于 %d 个交易日样本的第 %.1f 分位" % (pe_pct["n"], pe_pct["value"])
    ready = bool(pe_pct.get("available"))
    if ready:
        progress_text = "估值分位与估值因子已启用"
    elif hist < need:
        progress_text = "还差 %d 个交易日" % remaining
    else:
        progress_text = "样本天数已满，等待有效 PE 读数"
    progress = (
        f'<div class="progress"><i style="width:{min(100.0, hist / need * 100):.0f}%"></i></div>'
        + esc(progress_text)
    )
    if len(tail) >= 2:
        trend_html = (
            '<h2><em>轨迹</em>近 %d 个样本（共 %d 天）</h2>' % (len(tail), hist)
            + '<div class="kv">'
            + _trend_block("全 A 中位 PE", tail, "pe_median")
            + _trend_block("全 A 中位 PB", tail, "pb_median")
            + _trend_block("ERP（%）", tail, "erp", unit="%")
            + _trend_block("上涨占比（%）", tail, "adv_ratio", unit="%", digits=1)
            + '</div><div class="note">轨迹取最近 %d 个交易日样本，缺失值不补点；'
              '<a href="data/market_history.jsonl">下载历史样本 JSONL</a> 可自行复算。</div>' % len(tail)
        )
    elif mh.get("samples"):
        trend_html = (
            '<div class="note">历史样本目前只有今日 1 天：从第 2 个交易日起展示近 60 个样本的'
            '中位 PE / PB / ERP 与上涨占比轨迹；满 %d 个交易日后启用估值分位与估值因子。'
            '<a href="data/market_history.jsonl">下载历史样本 JSONL</a>。</div>' % need
        )
    else:
        trend_html = ""
    if pe_pct.get("available"):
        pct_trigger = (f"全 A 中位 PE 处于 {pe_pct['n']} 个交易日样本的第 {pe_pct['value']:.1f} 分位："
                       "分位 ≥80 时估值因子得分 ≥80、≤20 时 ≤20（权重 15%，分位越高表示相对历史越高）。")
    else:
        pct_trigger = (f"全 A 中位 PE 历史分位需要 {need} 个交易日样本：当前 {hist} 天、还差 {remaining} 天；"
                       "达到之前页面不给分位，估值因子不参与状态分（权重按可用因子归一化）。")
    return f"""
{head(PANELS[2])}
{data_health(snap)}
{verdict(f"中位 PE {num(v.get('pe_median'))} · ERP {erp_text}", judge +
    f"；破净率 {below}，10Y 国债 {num(y['curve'].get('cn_10y')) if y.get('available') else '—'}%{pe_note}。")}
<h2><em>水平</em>估值水平</h2>
{kv([
    ("全 A 中位 PE", num(v.get("pe_median")), f"有效样本 {v.get('pe_n', 0):,} 只"),
    ("全 A 中位 PB", num(v.get("pb_median")), f"有效样本 {v.get('pb_n', 0):,} 只"),
    ("破净率", f"{v['below_book_ratio']:.1f}%" if v.get("below_book_ratio") is not None else "—",
     "PB<1 占比"),
    ("历史样本", f"{hist} / {need} 天", progress),
])}
<h2><em>分位</em>自建历史样本中的位置</h2>
{kv([
    ("PE 历史分位", pe_pct_text, pe_pct_sub),
    ("PB 历史分位", pb_pct_text, pb_pct_sub),
    ("ERP 历史分位", erp_pct_text, erp_pct_sub),
    ("分位口径", "全样本百分位", "等值按半位计；样本不足 %d 天不给分位" % need),
])}
{trend_html}
<h2><em>股债</em>相对溢价（ERP）</h2>
<div class="scroll"><table>
<thead><tr><th>项目</th><th>数值</th><th>说明</th></tr></thead>
<tbody>
<tr><td>全 A 中位 PE</td><td>{num(v.get('pe_median'))}</td><td class="note">剔除亏损与极端值</td></tr>
<tr><td>盈利收益率</td><td>{num(100 / v['pe_median'] if v.get('pe_median') else None)}%</td><td class="note">100 / 中位 PE</td></tr>
<tr><td>10 年期国债</td><td>{num(y['curve'].get('cn_10y')) if y.get('available') else '—'}%</td><td class="note">中债 {esc(y.get('as_of') or '—')}</td></tr>
<tr><td><b>ERP</b></td><td><b>{erp_text}</b></td><td class="note">盈利收益率 − 国债收益率</td></tr>
</tbody></table></div>
{triggers([
    "ERP 升破 <b>2.5%</b>：盈利收益率相对 10Y 国债的溢价升至本页高位阈值（≥ 2.5%）以上。",
    "ERP 跌破 <b>0%</b>：盈利收益率低于 10Y 国债收益率，相对溢价为负。",
    pct_trigger,
    "破净率超过 15% 且中位 PB < 1.5：绝对估值达到本页设定的低位观察阈值。",
])}
{limits([
    "中位 PE 用逐票 PE(TTM) 中位数，与指数加权 PE 差别很大（小盘股多时中位数更高）。",
    "PE 为负（亏损）的个股被剔除，因此中位 PE 不包含亏损公司的估值信息。",
    "历史分位来自本项目每日收盘后自建的历史样本（data/market_history.jsonl），不是指数公司或交易所发布的历史序列；"
    "分位按全部已积累样本计算（等值按半位计），样本区间较短时分位的统计含义有限。",
    "10Y 国债取东财中债口径，与中债登官方曲线在个位数 bp 上可能有差异。",
])}"""


# ------------------------------------------------------------------ 面板 04
def panel_rates(snap: dict) -> str:
    m = snap["market"]
    y, mg, nb = m["yields"], m["margin"], m["northbound"]
    if y.get("available"):
        c = y["curve"]
        rows = "".join(f"<tr><td>{k}</td><td>{num(c.get(f'cn_{k.lower()}'))}%</td>"
                       f"<td>{num(c.get(f'us_{k.lower()}'))}%</td></tr>" for k in ("2Y", "5Y", "10Y", "30Y"))
        curve_html = f"""
<div class="scroll"><table>
<thead><tr><th>期限</th><th>中债（{esc(y.get('as_of'))}）</th><th>美债（{esc(y.get('prev_as_of') or y.get('as_of'))}）</th></tr></thead>
<tbody><tr><td>1Y</td><td>{num(c.get('cn_1y'))}%</td><td>—</td></tr>{rows}</tbody></table></div>
<div class="note">中美 10Y 利差 <b>{num(y.get('spread_cn_us_10y'))}pct</b>；
中国 10Y-2Y 期限差 <b>{num(y.get('cn_slope_10y_2y'))}pct</b>。
{"美债缺失期限已用前一交易日补齐：" + esc("、".join(y.get('filled_from_prev') or [])) if y.get('filled_from_prev') else ""}</div>"""
        slope = y.get("cn_slope_10y_2y")
        if slope is not None and slope > 0:
            judge = "期限利差为正（10Y 高于 2Y）"
        elif slope is not None and slope < 0:
            judge = "期限利差为负（10Y 低于 2Y，曲线倒挂）"
        else:
            judge = "期限利差缺失"
    else:
        curve_html = f'<div class="banner warn">国债收益率未取到：{esc(y.get("reason", "未知"))}</div>'
        judge = "缺数据"
    margin_html = (kv([
        ("两融余额", "{:,.1f} 亿".format(mg["balance_yi"]), f"截至 {esc(mg['as_of'])}"),
        ("单日变动", "{:+,.1f} 亿".format(mg["chg_yi"]) if mg.get("chg_yi") is not None else "—",
         "杠杆资金"),
        ("占流通市值", f"{mg['share_of_float']:.2f}%" if mg.get("share_of_float") else "—", "拥挤度"),
        ("数据滞后", "T-1", "交易所次日披露"),
    ]) if mg.get("available") else f'<div class="banner warn">两融缺失：{esc(mg.get("reason", ""))}</div>')
    margin_value = ("{:,.0f} 亿".format(mg["balance_yi"]) if mg.get("available") else "—")
    return f"""
{head(PANELS[3])}
{data_health(snap)}
{verdict(judge, f"10Y 中债 {num(y['curve'].get('cn_10y')) + '%' if y.get('available') else '—'}；"
    f"两融 {margin_value}。")}
<h2><em>曲线</em>水平和期限结构</h2>
{curve_html}
<h2><em>杠杆</em>两融资金</h2>
{margin_html}
{_history_trend_html(snap, [
    ("两融余额（亿）", "margin_balance_yi", "", 0),
    ("中国10Y国债（%）", "cn_10y", "%", 2),
])}
<h2><em>外资</em>北向资金</h2>
<div class="banner warn">{esc(nb.get("reason", "未提供"))}</div>
<div class="note">这一格是刻意留白的：交易所停止披露后，很多站点仍在用"上一期数值"或"估算值"充数，
本页直接标注不提供。</div>
{triggers([
    "10Y 中债升破 <b>2.0%</b>：长端收益率升至本页 2.0% 观察阈值上方。",
    "10Y-2Y 期限差转负：收益率曲线倒挂（本页只记录形态，不推断经济走势）。",
    "中美 10Y 利差低于 <b>-3.5pct</b>：中美长端利差处于深度倒挂区间。",
    "两融余额单日减少超过 <b>100 亿</b>：杠杆余额单日降幅超过该阈值，仅描述余额变化。",
])}
{limits([
    "中债收益率来自东财中债口径，与中债登官方曲线可能有 1–2bp 差异。",
    "美债收益率通常比中债晚一个交易日，缺失期限用前一交易日补齐并在页面标注。",
    "两融为交易所 T-1 披露，收盘后当天看不到当日数据。",
    "北向资金自 2024-08-19 起停止实时披露，本页不提供，也不用旧值替代。",
])}"""


# ------------------------------------------------------------------ 面板 05
def panel_cross(snap: dict) -> str:
    m = snap["market"]
    idx = [i for i in m["indices"] if i.get("available")]
    comm = [c for c in m["commodities"] if c.get("available")]
    fx = [f for f in m["fx"] if f.get("available")]
    risk_assets = [i for i in idx if i["asset"] in ("A股", "港股", "美股")]
    down_count = sum(1 for i in risk_assets if (i.get("pct") or 0) < 0)
    gold = next((c for c in comm if "金" in c["name"]), None)
    tone = ("风险资产普跌" if down_count == len(risk_assets) and risk_assets
            else "风险资产分化" if down_count else "风险资产普涨")
    gold_text = (f"{gold['name']} {pct(gold['pct'])}" if gold else "商品缺失")
    rows = "".join(
        f"<tr><td>{esc(i['name'])}</td><td>{esc(i['asset'])}</td><td>{num(i.get('close'))}</td>"
        f"<td>{pct(i.get('pct'))}</td><td>{pct(i.get('r20'))}</td></tr>" for i in idx)
    crows = "".join(
        f"<tr><td>{esc(c['name'])}</td><td>{num(c['price'])}</td><td>{pct(c['pct'])}</td>"
        f"<td class='note'>{esc(c['unit'])}</td></tr>" for c in comm)
    frows = "".join(
        f"<tr><td>{esc(f['name'])}</td><td>{num(f['value'], 4)}</td><td>{pct(f['pct'])}</td></tr>"
        for f in fx)
    return f"""
{head(PANELS[4])}
{data_health(snap)}
{verdict(tone, f"{len(risk_assets)} 个风险资产中 {down_count} 个下跌；{esc(gold_text)}；"
    f"美元/离岸人民币 {num(fx[0]['value'], 4) if fx else '—'}。")}
<h2><em>权益</em>主要指数</h2>
<div class="scroll"><table>
<thead><tr><th>指数</th><th>资产</th><th>最新</th><th>当日</th><th>20 日</th></tr></thead>
<tbody>{rows}</tbody></table></div>
<h2><em>商品</em>通胀与避险</h2>
<div class="scroll"><table>
<thead><tr><th>品种</th><th>最新</th><th>当日</th><th>单位</th></tr></thead>
<tbody>{crows}</tbody></table></div>
<h2><em>汇率</em></h2>
<div class="scroll"><table>
<thead><tr><th>品种</th><th>最新</th><th>当日</th></tr></thead>
<tbody>{frows}</tbody></table></div>
{triggers([
    "股跌 + 金涨 + 美元涨：呈现避险资产组合特征（仅描述当日跨资产方向组合）。",
    "股涨 + 商品涨 + 美元跌：呈现再通胀交易特征（仅描述当日方向组合，不推断后续风格）。",
    "股债同跌：权益与债券当日同时下跌，跨资产出现同向下跌组合。",
    "美元/离岸人民币单周上行超过 <b>1%</b>：汇率波动加大（需结合历史汇率序列判断）。",
])}
{limits([
    "港股、美股只取实时报价，没有日线，所以不给区间涨跌与分位（不编造）。",
    "商品为国内主连合约，存在换月跳空，涨跌幅不是连续合约收益。",
    "汇率取离岸人民币，与在岸中间价存在价差。",
    "跨资产相关性是短期现象，不能外推为稳定规律。",
])}"""


# ------------------------------------------------------------------ 面板 06
def panel_backtest(snap: dict) -> str:
    bt = snap.get("backtest") or {}
    if not bt.get("enabled"):
        return head(PANELS[5]) + data_health(snap) + \
            '<div class="banner warn">本次未运行回测。</div>'
    ma, hold, seg = bt["ma"]["stats"], bt["hold"], bt.get("segments") or {}
    rnd = bt.get("random") or {}
    grid = bt.get("grid") or []
    worse = [g for g in grid if (g["sharpe"] or 0) <= (ma.get("sharpe") or 0)]
    in_random = (rnd.get("available") and ma.get("sharpe") is not None
                 and rnd["p05"] <= ma["sharpe"] <= rnd["p95"])

    def row(label, stats, trades=True):
        if not stats:
            return f"<tr><td>{label}</td><td colspan='6'>—</td></tr>"
        return (f"<tr><td>{label}</td><td>{pct(stats.get('total_return'))}</td>"
                f"<td>{pct(stats.get('cagr'))}</td><td>{num(stats.get('vol'))}%</td>"
                f"<td>{num(stats.get('sharpe'))}</td><td>{pct(stats.get('mdd'))}</td>"
                f"<td>{stats.get('trades', '—') if trades else '—'}</td></tr>")

    seg_rows = ""
    for key, label in (("is", "样本内"), ("oos", "样本外")):
        part = seg.get(key)
        if not part:
            continue
        sm, hm = part["ma"] or {}, part["hold"] or {}
        seg_rows += (f"<tr><td>{label}</td><td>{esc(part['range'][0])} → {esc(part['range'][1])}</td>"
                     f"<td>{pct(sm.get('cagr'))}</td><td>{pct(hm.get('cagr'))}</td>"
                     f"<td>{num(sm.get('sharpe'))}</td><td>{num(hm.get('sharpe'))}</td></tr>")

    grid_rows = ""
    if grid:
        fasts = sorted({g["fast"] for g in grid})
        slows = sorted({g["slow"] for g in grid})
        head_cells = "".join(f"<th>慢线 {s}</th>" for s in slows)
        body = ""
        for f in fasts:
            cells = ""
            for s in slows:
                item = next((g for g in grid if g["fast"] == f and g["slow"] == s), None)
                if not item:
                    cells += "<td>—</td>"
                    continue
                shade = max(0.0, min(1.0, (item["sharpe"] + 0.5) / 1.5))
                cells += (f'<td style="background:rgba(29,63,102,{shade*0.35:.2f})">'
                          f'{num(item["sharpe"])}<br><span class="note">{pct(item["cagr"])}</span></td>')
            body += f"<tr><td>快线 {f}</td>{cells}</tr>"
        grid_rows = (f"<div class='scroll'><table><thead><tr><th>夏普 / 年化</th>{head_cells}</tr></thead>"
                     f"<tbody>{body}</tbody></table></div>")

    if not rnd.get("available"):
        verdict_text = "随机基准未生成，无法比较"
    elif in_random:
        verdict_text = "本策略夏普落在随机基准 p5–p95 区间内，未显示超出随机基准的区分度"
    elif (ma.get("sharpe") or 0) > rnd.get("p95", 0):
        verdict_text = "本策略夏普高于随机基准 p95（仍只基于单一指数与单一样本区间）"
    else:
        verdict_text = "本策略夏普低于随机基准 p5（仍只基于单一指数与单一样本区间）"
    return f"""
{head(PANELS[5])}
{data_health(snap)}
{verdict(verdict_text, f"双均线 20/60 在 {esc(bt['index'])} 上夏普 {num(ma.get('sharpe'))}，"
    f"随机基准中位 {num(rnd.get('p50')) if rnd.get('available') else '—'}；"
    f"样本内年化 {pct((seg.get('is') or {}).get('ma', {}).get('cagr'))}，"
    f"样本外 {pct((seg.get('oos') or {}).get('ma', {}).get('cagr'))}。")}
<h2><em>全样本</em>策略 vs 买入持有</h2>
<div class="scroll"><table>
<thead><tr><th>策略</th><th>累计收益</th><th>年化</th><th>年化波动</th><th>夏普</th><th>最大回撤</th><th>交易次数</th></tr></thead>
<tbody>{row('双均线 20/60', ma)}{row('买入持有', hold, trades=False)}</tbody></table></div>
<div class="note">区间 {esc(bt['range'][0])} → {esc(bt['range'][1])}；单边手续费 {bt['cost_bps']}bp +
滑点 {bt['slip_bps']}bp；T 日收盘出信号、T+1 日收盘成交，入场与离场各扣一次（首笔入场同样扣）。成本不是装饰：交易次数越多，扣得越狠。</div>
<h2><em>分段</em>样本内 vs 样本外</h2>
<div class="scroll"><table>
<thead><tr><th>分段</th><th>区间</th><th>策略年化</th><th>持有年化</th><th>策略夏普</th><th>持有夏普</th></tr></thead>
<tbody>{seg_rows or '<tr><td colspan="6">样本外区间不足</td></tr>'}</tbody></table></div>
<h2><em>随机基准</em>与随机择时序列对比</h2>
{kv([
    ("随机 p5", num(rnd.get("p05")) if rnd.get("available") else "—", "5% 分位"),
    ("随机中位", num(rnd.get("p50")) if rnd.get("available") else "—", f"{rnd.get('n', 0)} 条同交易次数序列"),
    ("随机 p95", num(rnd.get("p95")) if rnd.get("available") else "—", "95% 分位"),
    ("本策略夏普", num(ma.get("sharpe")), "落在 p5–p95 内 = 未超出随机基准区间"),
])}
<h2><em>参数</em>换个参数还成立吗</h2>
{grid_rows}
<div class="note">参数网格全部列出：{len(grid)} 组里 {len(worse)} 组夏普不高于当前这组。
挑最优参数展示是最容易骗人的做法，这里不给这个便利。</div>
{triggers([
    "若某组参数在样本外年化仍为正、且夏普高于随机 p95：该组合通过了样本外与随机基准两项统计检验（不代表未来有效）。",
    "若最优参数集中在网格边缘：参数邻域表现不连续，对参数选择敏感。",
    "若交易次数低于 10：样本量过小，统计结论不稳定。",
    "若加上滑点后收益由正转负：该规则对交易成本敏感。",
])}
{limits([
    "回测只覆盖一个指数（沪深300）与一条规则（双均线），不代表其他标的与其他规则。",
    "成本假设为单边 5bp 手续费 + 2bp 滑点，未含冲击成本与容量约束。",
    "T+1 日收盘成交（数据只有收盘价，未模拟开盘成交）、满仓/空仓二选一，没有仓位管理与组合分散。",
    "历史数据来自新浪日线（约 1,000 个交易日），样本外区间只有一年多。",
])}"""


# ------------------------------------------------------------------ 面板 07
def panel_etf(snap: dict) -> str:
    etf = snap["market"].get("etf") or {}
    if not etf.get("available"):
        return (head(PANELS[6]) + data_health(snap) +
                f'<div class="banner warn">ETF 数据缺失：{esc(etf.get("reason", "未知"))}</div>')
    rows = etf["rows"]
    has_prev = etf.get("has_prev")
    inflow = etf.get("inflow_yi")
    if has_prev and inflow is not None:
        judge = ("净申购 %.0f 亿元" % inflow) if inflow >= 0 else ("净赎回 %.0f 亿元" % abs(inflow))
        detail = ("与 %s 的份额相比；份额增加 = 申购 = 资金流入，份额减少 = 赎回 = 资金流出。"
                  % esc(etf.get("prev_date") or "上一交易日"))
    else:
        judge = "首日快照，明日起可算净流入"
        detail = ("净流入 = Δ份额 × 收盘价，需要相邻两个交易日的份额。本次已把份额写入历史样本 "
                  "market_history.jsonl（线上由 GitHub Actions 持久化到独立分支 market-history），"
                  "下一交易日自动出现环比。")
    body_rows = ""
    for r in rows:
        inflow_cell = ("—" if r.get("inflow_yi") is None
                       else pct(r["inflow_yi"], 2, sign=True).replace("%", " 亿"))
        body_rows += (f"<tr><td>{esc(r['name'])}</td><td>{esc(r['code'])}</td>"
                      f"<td>{num(r['price'], 3)}</td><td>{pct(r['pct'])}</td>"
                      f"<td>{num(r['shares_yi'], 1)}</td><td>{num(r['scale_yi'], 0)}</td>"
                      f"<td>{num(r['amount_yi'], 1)}</td><td>{inflow_cell}</td></tr>")
    return f"""
{head(PANELS[6])}
{data_health(snap)}
{verdict(judge, detail)}
<h2><em>合计</em>{len(rows)} 只核心宽基 ETF</h2>
{kv([
    ("合计规模", f"{etf['total_scale_yi']:,.0f} 亿", "份额 × 收盘价"),
    ("合计份额", f"{etf['total_shares_yi']:,.0f} 亿份", "东财 f84 总份额"),
    ("当日成交额", f"{etf['amount_yi']:,.0f} 亿", "二级市场成交，不是申赎"),
    ("当日净流入", (f"{inflow:+,.0f} 亿" if (has_prev and inflow is not None) else "—"),
     "Δ份额 × 价格" if has_prev else "需要两日份额"),
])}
<h2><em>明细</em>逐只份额与规模</h2>
<div class="scroll"><table>
<thead><tr><th>ETF</th><th>代码</th><th>价格</th><th>当日</th><th>份额(亿份)</th>
<th>规模(亿)</th><th>成交额(亿)</th><th>净流入(亿)</th></tr></thead>
<tbody>{body_rows}</tbody></table></div>
<div class="note">口径：净流入 =（今日总份额 − 上一交易日总份额）× 今日收盘价。
份额取东财 f84（总份额），规模 = 份额 × 价格。
<b>成交额不等于净流入</b>：二级市场买卖不改变份额，只有申购赎回才改变。</div>
{triggers([
    "单日合计净申购超过 <b>200 亿</b>：份额单日增量对应规模超过该阈值（本页只展示申赎结果，不推断申购主体）。",
    "连续 3 日净申购而指数未上涨：份额变化与指数表现背离（需连续快照对比，本页仅展示当日）。",
    "单日净赎回超过 <b>100 亿</b>：份额单日减少对应规模超过该阈值，仅描述申赎规模。",
    "沪深300 ETF 净申购而中证1000 ETF 净赎回：不同宽基份额变动方向分化（不构成风格切换判断）。",
])}
{limits([
    "净流入需要相邻两日份额；本项目从接入日起逐日积累（线上历史样本持久化在 market-history 分支），首日只能给份额与规模。",
    "份额为总份额，未剔除份额折算（如 1 拆 N）造成的跳变；遇到折算日会出现假流入，需人工核对。",
    "ETF 池只覆盖 10 只核心宽基，不含行业/主题 ETF，因此不能代表全市场 ETF 资金。",
    "份额为东财实时字段，收盘后取当日最终值；盘中取到的是盘中值，不适合与昨日收盘份额直接相减。",
])}"""


# ------------------------------------------------------------------ 面板 08
WATCH_NAMES = ("上证指数", "沪深300", "中证500", "中证1000", "创业板指")
MA_WINDOWS = (("ma20", 20), ("ma60", 60))


def watch_conditions(snap: dict) -> list[dict]:
    """与 stockintel.analysis.watch.conditions 同口径：gap_pct = (ma / close - 1) * 100。"""
    by_name = {str(i.get("name")): i for i in (snap.get("market", {}).get("indices") or [])}
    out = []
    for name in WATCH_NAMES:
        i = by_name.get(name)
        if not i or not i.get("available") or not i.get("close"):
            continue
        close = float(i["close"])
        for key, n in MA_WINDOWS:
            m = i.get(key)
            if m is None:
                continue
            m = float(m)
            gap = (m / close - 1.0) * 100.0
            out.append({
                "name": name, "date": str(i.get("as_of") or "?")[:10], "close": close,
                "window": n, "ma": m, "gap_pct": gap,
                "side": "上方" if close >= m else "下方",
            })
    return out


def panel_watch(snap: dict) -> str:
    conds = watch_conditions(snap)
    if not conds:
        return (head(PANELS[7]) + data_health(snap) +
                '<div class="banner warn">指数均线数据缺失：快照 indices 中没有可用的 MA20 / MA60，未生成观察项。</div>')
    names = []
    for c in conds:
        if c["name"] not in names:
            names.append(c["name"])
    missing = [n for n in WATCH_NAMES if n not in names]
    stale = sorted({c["date"] for c in conds if c["date"] != str(snap.get("trade_date"))})
    n20 = [c for c in conds if c["window"] == 20]
    n60 = [c for c in conds if c["window"] == 60]
    above20 = sum(1 for c in n20 if c["side"] == "上方")
    above60 = sum(1 for c in n60 if c["side"] == "上方")
    dates = "、".join(sorted({c["date"] for c in conds}))
    banners = ""
    if stale:
        banners += ('<div class="banner warn">指数日线与快照数据日（%s）不一致：%s；'
                    '按各自数据日列出，待核对。</div>' % (esc(snap.get("trade_date")), esc("、".join(stale))))
    if missing:
        banners += ('<div class="banner warn">未取得指数日线：%s（不参与本页统计）。</div>'
                    % esc("、".join(missing)))
    # 每个指数挑距收盘最近的一条均线，作为最接近的位置切换阈值
    nearest = {}
    for c in conds:
        cur = nearest.get(c["name"])
        if cur is None or abs(c["gap_pct"]) < abs(cur["gap_pct"]):
            nearest[c["name"]] = c
    watch_items = []
    for name in names:
        c = nearest[name]
        flip = "跌破" if c["side"] == "上方" else "站上"
        watch_items.append(
            "%s 收盘 %s（数据日 %s）：最接近的 %d 日线 %s（距收盘 %+.2f%%）；收盘%s该线则位置切换为%s。"
            % (esc(name), num(c["close"]), esc(c["date"]), c["window"], num(c["ma"]),
               c["gap_pct"], flip, "下方" if c["side"] == "上方" else "上方"))
    lookup = {(c["name"], c["window"]): c for c in conds}
    body_rows = ""
    for name in names:
        c20 = lookup.get((name, 20))
        c60 = lookup.get((name, 60))
        any_c = c20 or c60
        body_rows += (
            "<tr><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td>"
            "<td>%s</td><td>%s</td><td>%s</td></tr>"
            % (esc(name), esc(any_c["date"]), num(any_c["close"]),
               num(c20["ma"]) if c20 else "—",
               ("%+.2f%%" % c20["gap_pct"]) if c20 else "—",
               esc(c20["side"]) if c20 else "—",
               num(c60["ma"]) if c60 else "—",
               ("%+.2f%%" % c60["gap_pct"]) if c60 else "—",
               esc(c60["side"]) if c60 else "—"))
    return f"""
{head(PANELS[7])}
{data_health(snap)}
{banners}
{verdict(f"{above20}/{len(n20)} 个指数收盘在 20 日线上方",
         f"60 日线上方 {above60}/{len(n60)}；指数数据日 {esc(dates)}。"
         "以下只列均线点位与距收盘幅度，是确定性条件项，不预测方向、不构成买卖建议。")}
{kv([
    ("20 日线上方", f"{above20}/{len(n20)}", "收盘 ≥ MA20"),
    ("60 日线上方", f"{above60}/{len(n60)}", "收盘 ≥ MA60"),
    ("覆盖指数", f"{len(names)}/{len(WATCH_NAMES)}", "宽基指数，与 stockintel watch 一致"),
    ("指数数据日", esc(dates), "与快照数据日不一致会标待核对"),
])}
<h2><em>位置</em>收盘与 20 / 60 日均线（距收盘 = 均线 / 收盘 − 1）</h2>
<div class="scroll"><table>
<thead><tr><th>指数</th><th>数据日</th><th>收盘</th><th>MA20</th><th>距收盘</th><th>位置</th>
<th>MA60</th><th>距收盘</th><th>位置</th></tr></thead>
<tbody>{body_rows}</tbody></table></div>
{triggers(watch_items)}
{limits([
    "均线由历史收盘价滚动计算（MA20 / MA60 为简单移动平均），是滞后指标；本页只列点位与幅度，不预测方向，不构成买卖建议。",
    "观察范围为 5 个宽基指数（上证指数、沪深300、中证500、中证1000、创业板指），与 stockintel watch（analysis/watch.py）口径一致。",
    "样本不足 20 / 60 个交易日时该窗口留空，不用估算值填充；指数数据日取自快照 indices.as_of，与快照数据日不一致时页面标「待核对」，不以快照日覆盖。",
    "指数日线取自新浪 KLineData（见数据血缘）；停牌、节假日按交易日顺延，均线不含当日盘中变化。",
])}"""


# ------------------------------------------------------------------ 目录
INDEX_DESCRIPTION = (
    "stockintel 市场实验室：A 股八个面板（市场状态与宽度、行业轮动、估值与股债性价比、"
    "利率与流动性、跨资产与商品、策略验证、宽基 ETF 资金流、明日观察），全部数字标注来源与数据时间，"
    "缺失显式留白；提供本次快照 JSON 与历史样本 JSONL 下载。"
)


SITE_BASE = "https://greatbeing.github.io/stockintel"
HISTORY_CSV_COLUMNS = (
    "date", "pe_median", "pb_median", "below_book_ratio", "adv_ratio", "amount_yi",
    "amount_ratio", "erp", "regime_score", "limit_up", "limit_down",
    "margin_balance_yi", "cn_10y", "etf_count", "etf_shares_json",
)
_HISTORY_FIELD_DESCS = {
    "date": "交易日 YYYY-MM-DD",
    "pe_median": "全 A 中位 PE(TTM,剔除亏损与极端值);缺失为 null",
    "pb_median": "全 A 中位 PB;缺失为 null",
    "below_book_ratio": "破净率(%),PB<1 占比",
    "adv_ratio": "上涨占比(%),上涨家数/有效样本",
    "amount_yi": "两市成交额(亿),逐票求和",
    "amount_ratio": "沪深300 成交量/20 日均量",
    "erp": "股债相对溢价(%),100/中位PE-10Y国债收益率;缺失为 null",
    "regime_score": "状态分(0-100),规则化权重结果,仅作描述",
    "limit_up": "涨停家数", "limit_down": "跌停家数",
    "margin_balance_yi": "两融余额(亿);当日未披露为 null",
    "cn_10y": "中国10年期国债收益率(%);缺失为 null",
    "etf": "宽基 ETF 份额(yi 份)映射,secid->份额;当日不可用为空对象",
}


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _write_history_csv(rows: list[dict], target: Path) -> None:
    """历史样本 JSONL -> CSV(utf-8-sig,Excel 可直开);缺失留空,不补 0。"""
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=HISTORY_CSV_COLUMNS, lineterminator="\n")
    writer.writeheader()
    for row in rows:
        etf = row.get("etf") or {}
        out_row = {key: row.get(key) for key in HISTORY_CSV_COLUMNS
                   if key not in ("etf_count", "etf_shares_json")}
        out_row["etf_count"] = len(etf) if isinstance(etf, dict) else 0
        out_row["etf_shares_json"] = json.dumps(etf, ensure_ascii=False, separators=(",", ":"))
        writer.writerow(out_row)
    with open(target, "w", encoding="utf-8-sig", newline="") as fh:
        fh.write(buf.getvalue())


def _data_schema(snap: dict) -> dict:
    return {
        "version": snap.get("schema", "stockintel.market/1"),
        "trade_date": snap.get("trade_date"),
        "generated_at": snap.get("generated_at"),
        "snapshot_fields": {
            "trade_date": "数据日(YYYY-MM-DD)",
            "generated_at": "生成时间(北京时间)",
            "coverage": "本次采集覆盖:全A行数、来源成功数、因子覆盖",
            "data_sources": "本次全A与行业分类的实际来源(eastmoney/sina)",
            "market": "市场读数:宽度/估值/涨跌停/指数/行业/商品/外汇/两融/国债/ERP/ETF/新鲜度",
            "regime": "状态分:score/label/factors/coverage(只作描述,不构成择时或配置建议)",
            "backtest": "策略离线检验结果(可能为 null)",
            "sources": "逐条来源记录:名称/URL/状态/耗时/行数/错误",
            "warnings": "采集告警列表",
            "history_samples": "历史样本天数(按交易日去重)",
            "market_history": "自建历史视图:samples/need/ready/percentiles/tail(近60样本)",
        },
        "history_fields": _HISTORY_FIELD_DESCS,
        "history_csv_columns": list(HISTORY_CSV_COLUMNS),
        "missing_policy": "缺失写 null(JSONL)或空单元格(CSV),不补 0、不插补。",
    }


def _data_readme(snap: dict, files: list[tuple[str, str]]) -> str:
    lines = [
        "# stockintel 市场实验室 · 开放数据",
        "",
        f"- 数据日:{snap.get('trade_date')} · 生成时间:{snap.get('generated_at')}",
        "- 本目录为站点生成的公开副本,供下载复核:页面全部数字来自同源快照,可自行复算。",
        "",
        "## 文件与 sha256",
        "",
        "| 文件 | sha256 |",
        "| --- | --- |",
    ]
    lines += [f"| {name} | `{digest}` |" for name, digest in files]
    lines += [
        "",
        "## 历史样本字段(JSONL 每行一个交易日,CSV 同源平铺;etf 份额在 CSV 中为 JSON 字符串列)",
        "",
    ]
    lines += [f"- `{key}`:{desc}" for key, desc in _HISTORY_FIELD_DESCS.items()]
    lines += [
        "",
        "## 口径",
        "",
        "- 缺失就是缺失:null/空,不补 0;样本不足不给历史分位。",
        "- 状态分是规则化权重结果,只作状态描述,不构成择时或配置建议。",
        "- 全站由一份快照生成;历史样本在本机写入 data/market_history.jsonl,线上由 "
        "GitHub Actions 持久化到独立分支 market-history。",
        "",
        "## 复算",
        "",
        "```bash",
        "python -m market.collect                 # 采集当日快照与历史样本",
        "python -m market.build_site data/market_YYYYMMDD.json --out _site",
        "```",
        "",
        "字段的机器可读定义见同目录 `schema.json`。",
        "",
    ]
    return "\n".join(lines)


def _publish_data(snapshot_path: Path, out: Path) -> dict:
    """把本次快照与历史样本复制到站点 data/ 下,并生成 CSV/字段定义/数据说明(含 sha256)。"""
    data_dir = out / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    info: dict = {}
    published: list[tuple[str, str]] = []

    def register(key: str, path: Path, href: str, rows: int | None = None) -> None:
        entry = {"href": href, "name": path.name, "kb": round(path.stat().st_size / 1024, 1)}
        if rows is not None:
            entry["rows"] = rows
        info[key] = entry
        if key != "readme":
            published.append((path.name, _sha256_file(path)))

    target = data_dir / "market_snapshot.json"
    shutil.copyfile(snapshot_path, target)
    register("snapshot", target, "data/market_snapshot.json")

    hist_src = snapshot_path.parent / hist.FILENAME
    if hist_src.is_file():
        htarget = data_dir / hist.FILENAME
        shutil.copyfile(hist_src, htarget)
        rows = hist.load_history(htarget)
        register("history", htarget, "data/" + hist.FILENAME, rows=len(rows))
        csv_target = data_dir / "market_history.csv"
        _write_history_csv(rows, csv_target)
        register("csv", csv_target, "data/market_history.csv", rows=len(rows))

    snap = json.loads(snapshot_path.read_text(encoding="utf-8"))
    schema_target = data_dir / "schema.json"
    schema_target.write_text(json.dumps(_data_schema(snap), ensure_ascii=False, indent=2) + "\n",
                             encoding="utf-8")
    register("schema", schema_target, "data/schema.json")

    readme_target = data_dir / "README.md"
    readme_target.write_text(_data_readme(snap, published), encoding="utf-8")
    info["readme"] = {"href": "data/README.md", "name": readme_target.name,
                      "kb": round(readme_target.stat().st_size / 1024, 1)}
    return info


def _x(value) -> str:
    return xml_escape(str(value), {'"': "&quot;", "'": "&apos;"})


def _rss_date(date_str, hour: int = 16) -> str:
    tz = timezone(timedelta(hours=8))
    try:
        parsed = datetime.strptime(str(date_str)[:10], "%Y-%m-%d")
    except ValueError:
        return format_datetime(datetime.now(tz))
    return format_datetime(parsed.replace(hour=hour, tzinfo=tz))


def _fmt_num(value, digits: int = 1, suffix: str = "") -> str:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return f"{value:,.{digits}f}{suffix}"
    return "缺失"


def _write_feed(out: Path, snap: dict) -> Path:
    """RSS 订阅源:历史样本每个交易日一条(取状态分与估值读数);无历史时用当日快照。"""
    tail = (snap.get("market_history") or {}).get("tail") or []
    items: list[dict] = []
    for row in reversed(tail):
        date = str(row.get("date") or "")
        desc = (f"状态分 {_fmt_num(row.get('regime_score'))};全A中位PE {_fmt_num(row.get('pe_median'), 2)};"
                f"ERP {_fmt_num(row.get('erp'), 2, '%')};上涨占比 {_fmt_num(row.get('adv_ratio'), 1, '%')};"
                f"两市成交额 {_fmt_num(row.get('amount_yi'), 0)} 亿。缺失读数不补 0,只作状态描述。")
        items.append({"date": date, "title": f"市场实验室 {date}:状态分 {_fmt_num(row.get('regime_score'))}",
                      "desc": desc})
    if not items:
        regime = snap.get("regime") or {}
        label = (regime.get("label") or {}).get("name", "")
        items.append({"date": str(snap.get("trade_date") or ""),
                      "title": f"市场实验室 {snap.get('trade_date')}:状态分 "
                               f"{_fmt_num(regime.get('score'))}({label})",
                      "desc": "当日快照生成的订阅条目;历史样本积累后将逐日追加。"})
    body_items = "".join(
        f"<item><title>{_x(it['title'])}</title><link>{_x(SITE_BASE + '/')}</link>"
        f"<guid isPermaLink=\"false\">stockintel-{_x(it['date'])}</guid>"
        f"<pubDate>{_rss_date(it['date'])}</pubDate><description>{_x(it['desc'])}</description></item>"
        for it in items)
    xml = ('<?xml version="1.0" encoding="UTF-8"?>\n'
           '<rss version="2.0"><channel>'
           '<title>stockintel 市场实验室</title>'
           f'<link>{_x(SITE_BASE + "/")}</link>'
           '<description>逐日市场状态读数:状态分、估值、宽度与成交额(缺失不补 0,只作描述)。</description>'
           '<language>zh-CN</language>'
           f'<lastBuildDate>{_rss_date(snap.get("generated_at"))}</lastBuildDate>'
           f'{body_items}</channel></rss>\n')
    path = out / "feed.xml"
    path.write_text(xml, encoding="utf-8")
    return path


def _write_sitemap(out: Path, snap: dict) -> Path:
    pages = ["index.html"] + [f"{p['id']}.html" for p in PANELS]
    if (out / "chart.html").is_file():
        pages.append("chart.html")
    trade_date = str(snap.get("trade_date") or "")
    lastmod = f"<lastmod>{trade_date}</lastmod>" if len(trade_date) == 10 else ""
    urls = "".join(f"<url><loc>{SITE_BASE}/{name}</loc>{lastmod}</url>" for name in pages)
    xml = ('<?xml version="1.0" encoding="UTF-8"?>\n'
           f'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{urls}</urlset>\n')
    path = out / "sitemap.xml"
    path.write_text(xml, encoding="utf-8")
    return path


def _write_robots(out: Path) -> Path:
    path = out / "robots.txt"
    path.write_text(f"User-agent: *\nAllow: /\nSitemap: {SITE_BASE}/sitemap.xml\n", encoding="utf-8")
    return path


def render_index(snap: dict, downloads: dict | None = None) -> str:
    cards = []
    for p in PANELS:
        cards.append(f"""<a class="pcard" href="{p['id']}.html">
  <div class="no">PANEL {p['no']}</div><h3>{esc(p['title'])}</h3>
  <p>{esc(p['sub'])}</p>
  <div class="meta">{esc(p['framework'])}</div></a>""")
    cov = snap["coverage"]
    mh = snap.get("market_history") or {}
    hist_samples = mh.get("samples", snap.get("history_samples", 1))
    need = mh.get("need", config.MIN_PERCENTILE_SAMPLES)
    pe_pct = (mh.get("percentiles") or {}).get("pe_median") or {}
    ready = bool(pe_pct.get("available")) if mh else False
    downloads = downloads or {}
    dl_items = []
    snap_dl = downloads.get("snapshot")
    if snap_dl:
        dl_items.append(
            f'<li><a href="{esc(snap_dl["href"])}" download>本次快照 JSON</a>'
            f'（{esc(snap_dl["name"])}，{snap_dl["kb"]:.1f} KB）：页面全部数字的唯一事实源，可下载后自行复算。</li>')
    hist_dl = downloads.get("history")
    if hist_dl:
        dl_items.append(
            f'<li><a href="{esc(hist_dl["href"])}" download>历史样本 JSONL</a>'
            f'（{esc(hist_dl["name"])}，{hist_dl.get("rows", 0)} 条，{hist_dl["kb"]:.1f} KB）：'
            '每个交易日一行，用于估值分位、ETF 份额环比与后续复核。</li>')
    csv_dl = downloads.get("csv")
    if csv_dl:
        dl_items.append(
            f'<li><a href="{esc(csv_dl["href"])}" download>历史样本 CSV</a>'
            f'（{esc(csv_dl["name"])}，{csv_dl.get("rows", 0)} 条，{csv_dl["kb"]:.1f} KB）：'
            '与 JSONL 同源平铺，空单元格表示当日缺失（不补 0），Excel 可直接打开。</li>')
    readme_dl = downloads.get("readme")
    if readme_dl:
        dl_items.append(
            f'<li><a href="{esc(readme_dl["href"])}" download>数据说明与校验</a>'
            f'（{esc(readme_dl["name"])}，{readme_dl["kb"]:.1f} KB）：'
            '文件清单与 sha256、字段口径与复算命令，下载后可核对文件完整性。</li>')
    schema_dl = downloads.get("schema")
    if schema_dl:
        dl_items.append(
            f'<li><a href="{esc(schema_dl["href"])}" download>字段定义</a>'
            f'（{esc(schema_dl["name"])}，{schema_dl["kb"]:.1f} KB）：'
            '快照与历史样本的机器可读字段说明。</li>')
    feed_dl = downloads.get("feed")
    if feed_dl:
        dl_items.append(
            f'<li><a href="{esc(feed_dl["href"])}">RSS 订阅</a>（feed.xml）：'
            '每个交易日一条状态分与估值读数（取自历史样本），可用订阅阅读器跟踪更新。</li>')
    if not dl_items:
        dl_items.append('<li>本次构建未发布数据文件；运行 <code>python -m market.build_site</code> '
                        '会在站点 <code>data/</code> 目录下生成快照与历史样本。</li>')
    body = f"""
<div class="panel-head">
  <div class="no">STOCKINTEL · MARKET LAB</div>
  <h1>市场实验室</h1>
  <div class="sub">八个面板：现在是什么状态、由哪些指标构成、有哪些可核对的阈值。</div>
</div>
{data_health(snap)}
{kv([
    ("数据源", f"{cov['sources_ok']}/{cov['sources_total']}", "本次采集逐条可查"),
    ("逐票样本", f"{cov['all_a_rows']:,} 只", "全 A 快照"),
    ("因子覆盖", f"{snap['regime']['coverage']:.0%}", "缺失因子不参与打分"),
    ("历史样本", f"{hist_samples} / {need} 天",
     "估值分位与估值因子已启用" if ready else "估值分位需 ≥%d 个交易日" % need),
])}
<h2><em>面板</em>按研究框架组织</h2>
<div class="cards-index">{''.join(cards)}</div>
<h2><em>怎么读</em>每一页的组织方式</h2>
<div class="trigger"><ol>
<li><b>先看状态</b>：每页顶部是一句话状态摘要，只描述当前读数。</li>
<li><b>再看因子</b>：读数由哪几个因子加权得出、权重多少、哪个因子这次没参与。</li>
<li><b>然后看观察阈值</b>：哪些数字跨过具体阈值会让页面状态描述改变，不预测方向。</li>
<li><b>最后看口径与局限</b>：每个面板都列出这些数字哪里可能不准，不把不确定性藏起来。</li>
<li><b>需要原始数据</b>：全站由一份快照 JSON 生成，见下方「开放数据」下载，可自行复算。</li>
</ol></div>
<h2><em>开放数据</em>下载与复核</h2>
<div class="trigger"><ul style="margin:6px 0 0;padding-left:20px;font-size:13.5px">{''.join(dl_items)}</ul>
<div class="note">站点全部页面零 JS、零外部请求；历史样本在本机写入 <code>data/market_history.jsonl</code>，
线上由 GitHub Actions 持久化到独立分支 <code>market-history</code>，再随站点发布。</div></div>
"""
    return page("市场实验室 · stockintel", body, active="", description=INDEX_DESCRIPTION)


# ------------------------------------------------------------------ 构建
def build(snapshot_path: str | Path, out_dir: str | Path | None = None) -> list[Path]:
    snapshot_path = Path(snapshot_path)
    snap = json.loads(snapshot_path.read_text(encoding="utf-8"))
    CURRENT.clear()
    CURRENT.update(snap)
    out = Path(out_dir) if out_dir else snapshot_path.parent / "site"
    out.mkdir(parents=True, exist_ok=True)
    downloads = _publish_data(snapshot_path, out)
    downloads["feed"] = {"href": "feed.xml", "name": "feed.xml"}
    renderers = {
        "breadth": panel_breadth, "rotation": panel_rotation, "valuation": panel_valuation,
        "rates": panel_rates, "cross": panel_cross, "backtest": panel_backtest,
        "etf": panel_etf, "watch": panel_watch,
    }
    written = []
    for p in PANELS:
        body = renderers[p["id"]](snap)
        html_text = page("%s · stockintel 市场实验室" % p["title"], body, active=p["id"],
                         description="%s：%s" % (p["title"], p["sub"]))
        path = out / f"{p['id']}.html"
        path.write_text(html_text, encoding="utf-8")
        written.append(path)
    index_path = out / "index.html"
    index_path.write_text(render_index(snap, downloads), encoding="utf-8")
    written.append(index_path)
    for key in ("snapshot", "history", "csv", "schema", "readme"):
        item = downloads.get(key)
        if item:
            written.append(out / item["href"])
    # 交互式 K 线页(依赖 market/web 下安装的 Vela;缺失时只跳过图表库文件)
    from . import chart_page
    written.extend(chart_page.build(snapshot_path, out))
    written.append(_write_feed(out, snap))
    written.append(_write_sitemap(out, snap))
    written.append(_write_robots(out))
    return written


def main(argv=None) -> int:
    import argparse
    parser = argparse.ArgumentParser(description="render the multi-panel market site")
    parser.add_argument("snapshot")
    parser.add_argument("--out")
    args = parser.parse_args(argv)
    files = build(args.snapshot, args.out)
    print(json.dumps({"pages": [str(f) for f in files],
                      "total_kb": round(sum(f.stat().st_size for f in files) / 1024, 1)},
                     ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
