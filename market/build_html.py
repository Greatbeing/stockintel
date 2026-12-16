# -*- coding: utf-8 -*-
"""把 snapshot JSON 渲染成一个自包含 HTML(零外部请求、零 JS 依赖)。

为什么不用前端框架
- 页面要能在断网、脚本被拦、甚至邮件附件里正常阅读;所有数字在生成时就写进 HTML。
- 体积可控:整页 < 120 KB,gzip 后 < 30 KB,首屏不需要等任何接口。
"""

from __future__ import annotations

import argparse
import html
import json
from pathlib import Path

from . import config


def _source_names(snap: dict) -> list[str]:
    return [str(s.get("name", "")) for s in (snap.get("sources") or [])]


def all_a_source_label(snap: dict) -> str:
    """全 A 逐票快照的本次来源；优先读显式元数据，旧快照按来源记录推断。"""
    source = (snap.get("data_sources") or {}).get("all_a")
    if source == "eastmoney":
        return "东方财富"
    if source == "sina":
        return "新浪"
    names = _source_names(snap)
    if any(n.startswith("全A·东财") for n in names):
        return "东方财富"
    if any(n.startswith("全A·新浪") for n in names):
        return "新浪"
    return "公开行情接口"  # 兜底：未知来源不冒充具体接口


def industry_source_label(snap: dict) -> str:
    """行业分类的本次来源；逐票聚合与新浪板块口径不同，页面须分别标注。"""
    source = (snap.get("data_sources") or {}).get("industry")
    if source == "eastmoney":
        return "东方财富行业字段（逐票聚合）"
    if source == "sina":
        return "新浪行业板块"
    for rec in snap.get("sources") or []:
        if "行业板块" in str(rec.get("name", "")) and rec.get("ok"):
            return "新浪行业板块"
    if all_a_source_label(snap) == "东方财富":
        return "东方财富行业字段（逐票聚合）"
    return "公开行情接口"


CSS = """
:root{
  --bg:#f5f1e8; --paper:#f5f1e8; --paper-2:#faf7f0; --card:#fffdf8;
  --ink:#15181d; --ink-2:#39404a; --sub:#6c7178;
  --line:#ddd6c6; --line-2:#eae4d6;
  --up:#ad2b21; --down:#0e6a4e; --flat:#7d828a;
  --ok:#1f7a45; --warn:#8f6500; --bad:#a3271d;
  --accent:#1c3b57; --accent-2:#2f5d80; --brass:#9a7434; --brass-2:#c8a05a;
  --bar:#e8e1d2; --nav-bg:rgba(245,241,232,.88);
  --sans:-apple-system,"Segoe UI","PingFang SC","Hiragino Sans GB","Microsoft YaHei",sans-serif;
  --serif:"Iowan Old Style","Palatino Linotype",Palatino,"Songti SC","Source Han Serif SC",
    "Noto Serif CJK SC",Georgia,serif;
  --mono:ui-monospace,"SFMono-Regular",Consolas,"Liberation Mono",monospace;
  --radius:4px;
}
@media (prefers-color-scheme:dark){
  :root{
    --bg:#0d1015; --paper:#0d1015; --paper-2:#11151b; --card:#151a21;
    --ink:#eceff3; --ink-2:#c2c8d1; --sub:#98a0ab;
    --line:#28303b; --line-2:#20262f;
    --up:#ff7266; --down:#4fd1a1; --flat:#9aa3ae;
    --ok:#5fd39a; --warn:#e2b060; --bad:#ff8377;
    --accent:#9dc3e6; --accent-2:#bcd7ef; --brass:#d2aa68; --brass-2:#e0c18c;
    --bar:#232b35; --nav-bg:rgba(13,16,21,.88);
  }
}
*{box-sizing:border-box}
html{scroll-behavior:smooth}
@media (prefers-reduced-motion:reduce){html{scroll-behavior:auto}*{transition:none!important}}
body{margin:0;background:var(--bg);color:var(--ink);font:15.5px/1.75 var(--sans);
  -webkit-font-smoothing:antialiased;text-rendering:optimizeLegibility;
  font-variant-numeric:tabular-nums}
body::before{content:"";position:fixed;inset:0;z-index:-1;pointer-events:none;
  background:
    radial-gradient(1100px 520px at 12% -8%,rgba(154,116,52,.07),transparent 62%),
    radial-gradient(900px 460px at 100% 0%,rgba(28,59,87,.06),transparent 58%),
    repeating-linear-gradient(0deg,transparent 0 31px,rgba(21,24,29,.018) 31px 32px)}
::selection{background:var(--brass-2);color:#15181d}
a{color:var(--accent);text-decoration:none;
  background-image:linear-gradient(var(--brass),var(--brass));background-repeat:no-repeat;
  background-size:0 1px;background-position:0 100%;transition:background-size .22s ease,color .22s ease}
a:hover{background-size:100% 1px}
a:focus-visible{outline:2px solid var(--brass);outline-offset:3px;border-radius:2px}
.wrap{max-width:1180px;margin:0 auto;padding:0 28px 72px}
header{padding:34px 0 18px;border-bottom:1px solid var(--ink);margin-bottom:20px}
.brand{font-size:27px;font-weight:700;letter-spacing:.01em}
.brand span{color:var(--brass);font-weight:400;font-size:19px;margin:0 7px}
.meta{color:var(--sub);font-size:12.5px;margin-top:8px;display:flex;gap:16px;flex-wrap:wrap}
.meta b{color:var(--ink);font-weight:600}
.banner{margin:18px 0;padding:11px 16px;border-radius:var(--radius);font-size:13.5px;
  border:1px solid var(--line);border-left:3px solid var(--line);background:var(--card);
  color:var(--ink-2)}
.banner.ok{border-left-color:var(--ok)}
.banner.warn{border-left-color:var(--warn)}
.banner.bad{border-left-color:var(--bad)}
h2{display:flex;align-items:center;gap:14px;margin:46px 0 16px;
  font-size:17.5px;font-weight:650;letter-spacing:.01em;color:var(--ink);line-height:1.3}
h2 em{font-style:normal;color:var(--brass);font-size:10.5px;font-weight:700;
  letter-spacing:.2em;text-transform:uppercase;white-space:nowrap;
  border:1px solid var(--line);border-radius:999px;padding:3px 9px;background:var(--card)}
h2::after{content:"";flex:1;height:1px;background:linear-gradient(90deg,var(--line),transparent)}
.grid{display:grid;gap:14px}
.g4{grid-template-columns:repeat(4,1fr)}
.g3{grid-template-columns:repeat(3,1fr)}
.g2{grid-template-columns:repeat(2,1fr)}
@media(max-width:900px){.g4,.g3,.g2{grid-template-columns:repeat(2,1fr)}}
@media(max-width:560px){.g4,.g3,.g2{grid-template-columns:1fr}}
.card{background:var(--card);border:1px solid var(--line);border-radius:var(--radius);
  padding:16px 18px}
.card .k{font-size:11px;color:var(--sub);letter-spacing:.14em;text-transform:uppercase}
.card .v{font-family:var(--serif);font-size:29px;font-weight:600;margin:6px 0 2px;
  line-height:1.15;font-variant-numeric:tabular-nums}
.card .s{font-size:12.5px;color:var(--sub);line-height:1.55}
.up{color:var(--up)} .down{color:var(--down)} .flat{color:var(--flat)}
.hero{background:linear-gradient(180deg,var(--card),var(--paper-2));
  border:1px solid var(--line);border-radius:var(--radius);padding:26px 28px}
.hero .score{font-family:var(--serif);font-size:64px;font-weight:600;line-height:1;
  letter-spacing:-.02em}
.hero .label{font-size:24px;font-weight:700;margin-left:14px}
.hero .hint{color:var(--sub);margin-top:8px;font-size:13.5px}
.factors{margin-top:20px;display:grid;gap:9px}
.factor{display:grid;grid-template-columns:124px 1fr 56px;gap:12px;align-items:center;
  font-size:13.5px}
.factor .track{height:6px;background:var(--bar);border-radius:99px;overflow:hidden}
.factor .fill{height:100%;border-radius:99px;
  background:linear-gradient(90deg,var(--accent),var(--brass))}
.factor.miss .fill{background:transparent;border:1px dashed var(--warn)}
.factor .num{text-align:right;font-family:var(--serif);font-size:15px}
table{width:100%;border-collapse:collapse;font-size:13.5px;font-variant-numeric:tabular-nums}
th,td{padding:9px 12px;text-align:right;border-bottom:1px solid var(--line-2);
  white-space:nowrap;vertical-align:top}
th:first-child,td:first-child{text-align:left}
thead th{color:var(--sub);font-weight:600;font-size:10.5px;letter-spacing:.12em;
  text-transform:uppercase;border-bottom:1px solid var(--line);background:var(--paper-2)}
tbody tr:hover{background:rgba(154,116,52,.055)}
tbody tr:last-child td{border-bottom:0}
.scroll{overflow-x:auto;background:var(--card);border:1px solid var(--line);
  border-radius:var(--radius)}
.badge{display:inline-block;padding:1px 8px;border-radius:999px;font-size:11px;
  border:1px solid var(--line);color:var(--sub);letter-spacing:.04em}
.badge.ok{color:var(--ok);border-color:var(--ok)}
.badge.warn{color:var(--warn);border-color:var(--warn)}
.badge.bad{color:var(--bad);border-color:var(--bad)}
.note{color:var(--sub);font-size:12.5px;margin-top:10px;line-height:1.7}
.split{display:grid;grid-template-columns:1fr 1fr;gap:14px}
@media(max-width:820px){.split{grid-template-columns:1fr}}
ul.tight{margin:8px 0 0;padding-left:20px;color:var(--sub);font-size:13px}
ul.tight li{margin:4px 0}
.spark{display:block;overflow:visible}
footer{margin-top:56px;padding-top:22px;border-top:3px double var(--line);
  color:var(--sub);font-size:12.5px;line-height:1.8}
code{font-family:var(--mono);font-size:12px;background:rgba(127,127,127,.12);
  padding:1px 5px;border-radius:3px}
@media print{
  body{background:#fff;color:#000;font-size:11.5px}
  body::before,.topnav,.skip,.no-print{display:none}
  .card,.verdict,.trigger,.scroll,.kv .item,.hero,.pcard,.index-list li,.files li{break-inside:avoid}
  .scroll{overflow:visible}
  a{color:#000;text-decoration:none;background:none}
  h2{margin-top:22px}
  footer{border-top:1px solid #999}
}
"""


# ------------------------------------------------------------------ 小工具
def esc(text) -> str:
    return html.escape(str(text if text is not None else ""))


def pct(value, digits: int = 2, sign: bool = True) -> str:
    if value is None:
        return "—"
    cls = "up" if value > 0 else ("down" if value < 0 else "flat")
    text = ("%+.*f%%" if sign else "%.*f%%") % (digits, value)
    return f'<span class="{cls}">{text}</span>'


def num(value, digits: int = 2, unit: str = "") -> str:
    if value is None:
        return "—"
    return f"{value:,.{digits}f}{unit}"


def sparkline(values: list[float], width: int = 120, height: int = 26) -> str:
    if not values or len(values) < 2:
        return ""
    lo, hi = min(values), max(values)
    span = (hi - lo) or 1
    step = width / (len(values) - 1)
    points = " ".join(
        f"{i * step:.1f},{height - (v - lo) / span * (height - 4) - 2:.1f}"
        for i, v in enumerate(values))
    color = "var(--up)" if values[-1] >= values[0] else "var(--down)"
    return (f'<svg class="spark" width="{width}" height="{height}" viewBox="0 0 {width} {height}" '
            f'role="img" aria-label="近 60 日走势"><polyline points="{points}" fill="none" '
            f'stroke="{color}" stroke-width="1.4"/></svg>')


def card(title: str, value: str, sub: str = "") -> str:
    return (f'<div class="card"><div class="k">{esc(title)}</div>'
            f'<div class="v">{value}</div><div class="s">{sub}</div></div>')


# ------------------------------------------------------------------ 各区块
FACTOR_LABELS = {
    "breadth": "宽度",
    "volume": "量能",
    "trend": "趋势",
    "valuation": "估值",
    "sentiment": "情绪",
}


def render_header(snap: dict) -> str:
    cov = snap["coverage"]
    ok = cov["sources_ok"] == cov["sources_total"] and not snap["warnings"]
    cls = "ok" if ok else ("warn" if cov["sources_ok"] >= cov["sources_total"] * 0.7 else "bad")
    if ok:
        text = ("全部 <b>%d</b> 个数据源在本次采集中返回成功；逐票样本 <b>%s</b> 只。"
                % (cov["sources_total"], f"{cov['all_a_rows']:,}"))
    else:
        text = ("数据源 <b>%d/%d</b> 成功；以下指标可能缺失：<br>%s"
                % (cov["sources_ok"], cov["sources_total"],
                   "<br>".join(esc(w) for w in snap["warnings"]) or "无"))
    return f"""
<header>
  <div class="brand">stockintel<span>·</span>市场全景</div>
  <div class="meta">
    <span>数据日 <b>{esc(snap['trade_date'])}</b></span>
    <span>生成 <b>{esc(snap['generated_at'])}</b></span>
    <span>状态 <b>{esc(snap['session'])}</b></span>
    <span>采集耗时 <b>{snap['elapsed_s']}s</b></span>
    <span>逐票样本 <b>{cov['all_a_rows']:,}</b> 只</span>
    <span>schema <code>{esc(snap['schema'])}</code></span>
  </div>
</header>
<div class="banner {cls}">{text}</div>"""


def render_hero(snap: dict) -> str:
    regime = snap["regime"]
    label = regime["label"]
    score = regime["score"]
    rows = []
    for name, factor in regime["factors"].items():
        flabel = FACTOR_LABELS.get(name, name)
        weight = factor.get("weight", 0)
        if factor.get("available"):
            value = factor.get("score") or 0
            rows.append(
                f'<div class="factor"><div>{esc(flabel)} <span class="badge">{weight:.0%}</span></div>'
                f'<div class="track"><div class="fill" style="width:{value:.0f}%"></div></div>'
                f'<div class="num">{value:.0f}</div></div>'
                f'<div class="note" style="grid-column:1/-1;margin:-4px 0 6px">'
                f'{esc(factor.get("detail", ""))}</div>')
        else:
            rows.append(
                f'<div class="factor miss"><div>{esc(flabel)} <span class="badge warn">未参与</span></div>'
                f'<div class="track"><div class="fill" style="width:0%"></div></div>'
                f'<div class="num">—</div></div>'
                f'<div class="note" style="grid-column:1/-1;margin:-4px 0 6px">'
                f'{esc(factor.get("reason", "缺失"))} · {esc(factor.get("detail", ""))}</div>')
    score_text = f"{score:.1f}" if score is not None else "—"
    return f"""
<h2><em>01</em>市场状态</h2>
<div class="hero">
  <div><span class="score">{score_text}</span><span class="label">{esc(label['name'])}</span>
       <span class="hint">{esc(label.get('hint', ''))}</span></div>
  <div class="note">因子覆盖率 <b>{regime['coverage']:.0%}</b>（{len(regime['used'])}/{len(regime['factors'])} 个因子可用）。
    {esc(regime['note'])}{'' if '不构成择时' in regime['note'] else ' 状态分只作描述，不构成择时或配置建议。'}</div>
  <div class="factors">{''.join(rows)}</div>
</div>"""


def render_kpis(snap: dict) -> str:
    m = snap["market"]
    b, v, lim = m["breadth"], m["valuation"], m["limit"]
    cards = [
        card("上涨家数占比", f"{b['adv_ratio']:.1f}%" if b.get("adv_ratio") is not None else "—",
             f"上涨 {b['adv']:,} / 下跌 {b['dec']:,} / 平盘 {b['flat']:,}"),
        card("个股中位涨跌", pct(b.get("median_pct")), f"均值 {pct(b.get('mean_pct'))}"),
        card("两市成交额", f"{b['amount_yi']:,.0f} 亿" if b.get("amount_yi") else "—",
             f"沪深300 量能 {m['amount_ratio']:.2f}x（20 日均）" if m.get("amount_ratio") else esc(m.get("amount_basis", ""))),
        card("涨停 / 跌停", f"{lim['up']} / {lim['down']}",
             ("交易所口径" if lim.get("method") == "exchange" else "按涨跌幅阈值近似")
             + f" · 最高 {lim.get('max_streak', 1)} 连板"),
        card("全 A 中位 PE", num(v.get("pe_median")), f"有效样本 {v.get('pe_n', 0):,} 只（剔除亏损与极端值）"),
        card("全 A 中位 PB", num(v.get("pb_median")), f"有效样本 {v.get('pb_n', 0):,} 只"),
        card("破净率", f"{v['below_book_ratio']:.1f}%" if v.get("below_book_ratio") is not None else "—",
             "PB &lt; 1 的个股占比"),
        card("股债相对溢价 ERP", f"{m['erp']['value']:.2f}%" if m["erp"].get("available") else "—",
             "100 / 中位PE − 10Y 国债" if m["erp"].get("available") else esc(m["erp"].get("reason", ""))),
    ]
    return f'<h2><em>02</em>核心指标</h2><div class="grid g4">{"".join(cards)}</div>'


def render_indices(snap: dict) -> str:
    rows = []
    for item in snap["market"]["indices"]:
        if not item.get("available"):
            rows.append(f"<tr><td>{esc(item['name'])}</td><td colspan='7' class='note'>"
                        f"未取到数据（{esc(item['asset'])}）</td></tr>")
            continue
        perc = item.get("percentile") or {}
        perc_text = (f"{perc['value']:.1f}% <span class='badge'>n={perc['n']}</span>"
                     if perc.get("available") else
                     f"<span class='note'>样本不足 n={perc.get('n', 0)}</span>")
        rows.append(
            f"<tr><td>{esc(item['name'])}</td>"
            f"<td>{num(item.get('close'))}</td>"
            f"<td>{pct(item.get('pct'))}</td>"
            f"<td>{pct(item.get('r5'))}</td>"
            f"<td>{pct(item.get('r20'))}</td>"
            f"<td>{pct(item.get('r60'))}</td>"
            f"<td>{perc_text}</td>"
            f"<td>{sparkline(item.get('spark') or [])}</td></tr>")
    return f"""
<h2><em>03</em>跨市场指数</h2>
<div class="scroll"><table>
<thead><tr><th>指数</th><th>收盘</th><th>当日</th><th>5 日</th><th>20 日</th><th>60 日</th>
<th>收盘分位（样本内）</th><th>近 60 日</th></tr></thead>
<tbody>{''.join(rows)}</tbody></table></div>
<div class="note">分位为当前收盘价在自身可得历史中的百分位；样本数 n 即实际使用的交易日数量，
不足 {config.MIN_PERCENTILE_SAMPLES} 个交易日时不给分位。港股/美股仅取实时报价，无日线，故不显示区间涨跌与分位。</div>"""


def render_breadth(snap: dict) -> str:
    b = snap["market"]["breadth"]
    total = max(b["total"], 1)
    adv_w = b["adv"] / total * 100
    flat_w = b["flat"] / total * 100
    dec_w = b["dec"] / total * 100
    return f"""
<h2><em>04</em>市场宽度</h2>
<div class="card">
  <div style="display:flex;height:14px;border-radius:7px;overflow:hidden">
    <div style="width:{adv_w:.1f}%;background:var(--up)"></div>
    <div style="width:{flat_w:.1f}%;background:var(--bar)"></div>
    <div style="width:{dec_w:.1f}%;background:var(--down)"></div>
  </div>
  <div class="note">上涨 {b['adv']:,}（{adv_w:.1f}%）· 平盘 {b['flat']:,}（{flat_w:.1f}%）·
    下跌 {b['dec']:,}（{dec_w:.1f}%）· 样本 {b['total']:,} 只</div>
  <div class="grid g4" style="margin-top:12px">
    {card("涨幅 ≥5%", f"{b['up_5pct']:,} 只", "强势股数量")}
    {card("跌幅 ≤-5%", f"{b['down_5pct']:,} 只", "弱势股数量")}
    {card("中位涨跌", pct(b.get('median_pct')), "比均值更抗极端值")}
    {card("停牌/无报价", f"{b['suspended']:,} 只", "接口未返回有效价格")}
  </div>
</div>"""


def render_industries(snap: dict) -> str:
    inds = snap["market"]["industries"]
    if not inds:
        return ('<h2><em>05</em>行业轮动</h2><div class="banner warn">行业板块接口本次未返回数据，'
                '本节缺失（不做插补）。</div>')

    def table(items):
        rows = "".join(
            f"<tr><td>{esc(i['industry'])}</td><td>{i['members']}</td>"
            f"<td>{pct(i['pct'])}</td><td>{num(i['amount_yi'], 0)}</td>"
            f"<td class='note'>{esc(i.get('leader') or '—')}</td></tr>"
            for i in items)
        return (f"<div class='scroll'><table><thead><tr><th>行业</th><th>成分</th>"
                f"<th>涨跌</th><th>成交额(亿)</th><th>领涨</th></tr></thead><tbody>{rows}</tbody></table></div>")

    return f"""
<h2><em>05</em>行业轮动（{esc(industry_source_label(snap))}，共 {len(inds)} 个）</h2>
<div class="split">
  <div><div class="note">领涨 8 个</div>{table(inds[:8])}</div>
  <div><div class="note">领跌 8 个</div>{table(list(reversed(inds[-8:])))}</div>
</div>"""


def render_cross_asset(snap: dict) -> str:
    m = snap["market"]
    rows = []
    for item in m["commodities"]:
        rows.append(f"<tr><td>{esc(item['name'])}</td><td>{num(item['price'])}</td>"
                    f"<td>{pct(item['pct'])}</td><td class='note'>{esc(item['unit'])}</td></tr>")
    for item in m["fx"]:
        rows.append(f"<tr><td>{esc(item['name'])}</td><td>{num(item['value'], 4)}</td>"
                    f"<td>{pct(item['pct'])}</td><td class='note'>{esc(item['unit'])}</td></tr>")
    missing = [c["name"] for c in m["commodities"] if not c.get("available")]
    note = f"<div class='note'>未取到：{esc('、'.join(missing))}</div>" if missing else ""
    return f"""
<h2><em>06</em>商品与汇率</h2>
<div class="scroll"><table>
<thead><tr><th>品种</th><th>最新</th><th>涨跌</th><th>单位</th></tr></thead>
<tbody>{''.join(rows)}</tbody></table></div>{note}"""


def render_rates(snap: dict) -> str:
    m = snap["market"]
    y = m["yields"]
    if not y.get("available"):
        rate_html = (f"<div class='banner warn'>国债收益率未取到：{esc(y.get('reason', '未知'))}</div>")
    else:
        curve = y["curve"]
        cells = "".join(
            f"<td>{num(curve.get(k))}{'%' if curve.get(k) is not None else ''}</td>"
            for k in ("cn_1y", "cn_2y", "cn_5y", "cn_10y", "cn_30y"))
        us_cells = "".join(
            f"<td>{num(curve.get(k))}{'%' if curve.get(k) is not None else ''}</td>"
            for k in ("us_2y", "us_5y", "us_10y", "us_30y"))
        filled = y.get("filled_from_prev") or []
        note = (f"<div class='note'>美债收益率缺失的期限已用前一交易日（{esc(y.get('prev_as_of'))}）补齐："
                f"{esc('、'.join(filled))}</div>" if filled else "")
        rate_html = f"""
<div class="scroll"><table>
<thead><tr><th>中债（{esc(y.get('as_of'))}）</th><th>1Y</th><th>2Y</th><th>5Y</th><th>10Y</th><th>30Y</th></tr></thead>
<tbody><tr><td>收益率</td>{cells}</tr></tbody></table></div>
<div class="scroll" style="margin-top:10px"><table>
<thead><tr><th>美债（{esc(y.get('prev_as_of') or y.get('as_of'))}）</th><th>2Y</th><th>5Y</th><th>10Y</th><th>30Y</th></tr></thead>
<tbody><tr><td>收益率</td>{us_cells}</tr></tbody></table></div>{note}
<div class="note">中美 10Y 利差 <b>{num(y.get('spread_cn_us_10y'))}pct</b>；
  中国 10Y-2Y 期限差 <b>{num(y.get('cn_slope_10y_2y'))}pct</b>。</div>"""

    mg = m["margin"]
    if mg.get("available"):
        balance_text = "{:,.1f} 亿".format(mg["balance_yi"]) if mg.get("balance_yi") is not None else "—"
        chg_text = ("{:+,.1f} 亿".format(mg["chg_yi"])) if mg.get("chg_yi") is not None else "—"
        share_text = ("%.2f%%" % mg["share_of_float"]) if mg.get("share_of_float") else "—"
        margin_html = (
            "<div class='grid g3'>"
            + card("两融余额", balance_text, "截至 " + esc(mg["as_of"]))
            + card("较前值", chg_text, "单日变动")
            + card("占流通市值", share_text, "两融余额 / 流通市值")
            + "</div>")
    else:
        margin_html = f"<div class='banner warn'>两融数据缺失：{esc(mg.get('reason', '未知'))}</div>"

    nb = m["northbound"]
    north_html = (f"<div class='banner warn'>北向资金：{esc(nb.get('reason', ''))}</div>")

    return f"""
<h2><em>07</em>利率与资金</h2>
{rate_html}
<div style="margin-top:14px">{margin_html}</div>
<div style="margin-top:14px">{north_html}</div>"""


def render_backtest(snap: dict) -> str:
    bt = snap.get("backtest") or {}
    if not bt.get("enabled"):
        return ('<h2><em>08</em>策略回测</h2><div class="banner warn">本次未运行回测。</div>')
    ma, hold, seg = bt["ma"]["stats"], bt["hold"], bt["segments"]
    rnd = bt.get("random") or {}

    def row(label, stats):
        if not stats:
            return f"<tr><td>{esc(label)}</td><td colspan='6'>—</td></tr>"
        return (f"<tr><td>{esc(label)}</td><td>{pct(stats.get('total_return'))}</td>"
                f"<td>{pct(stats.get('cagr'))}</td><td>{num(stats.get('vol'))}%</td>"
                f"<td>{num(stats.get('sharpe'))}</td><td>{pct(stats.get('mdd'))}</td>"
                f"<td>{stats.get('trades', '—')}</td></tr>")

    seg_rows = ""
    if seg:
        seg_rows = ("<div class='scroll' style='margin-top:12px'><table>"
                    "<thead><tr><th>分段</th><th>区间</th><th>策略年化</th><th>买入持有年化</th>"
                    "<th>策略夏普</th><th>持有夏普</th><th>策略回撤</th></tr></thead><tbody>")
        for name, label in (("is", "样本内"), ("oos", "样本外")):
            part = seg.get(name)
            if not part:
                continue
            sm, hm = part["ma"] or {}, part["hold"] or {}
            seg_rows += (f"<tr><td>{label}</td><td>{esc(part['range'][0])} → {esc(part['range'][1])}</td>"
                         f"<td>{pct(sm.get('cagr'))}</td><td>{pct(hm.get('cagr'))}</td>"
                         f"<td>{num(sm.get('sharpe'))}</td><td>{num(hm.get('sharpe'))}</td>"
                         f"<td>{pct(sm.get('mdd'))}</td></tr>")
        seg_rows += "</tbody></table></div>"

    grid_rows = ""
    if bt.get("grid"):
        fasts = sorted({g["fast"] for g in bt["grid"]})
        slows = sorted({g["slow"] for g in bt["grid"]})
        head = "".join(f"<th>慢线 {s}</th>" for s in slows)
        body = ""
        for f in fasts:
            cells = ""
            for s in slows:
                item = next((g for g in bt["grid"] if g["fast"] == f and g["slow"] == s), None)
                if not item:
                    cells += "<td>—</td>"
                else:
                    shade = max(0.0, min(1.0, (item["sharpe"] + 0.5) / 1.5))
                    cells += (f'<td style="background:rgba(29,63,102,{shade*0.35:.2f})">'
                              f'{num(item["sharpe"])}<br><span class="note">{pct(item["cagr"])}</span></td>')
            body += f"<tr><td>快线 {f}</td>{cells}</tr>"
        grid_rows = (f"<div class='scroll' style='margin-top:12px'><table><thead><tr><th>参数网格（夏普 / 年化）</th>"
                     f"{head}</tr></thead><tbody>{body}</tbody></table></div>")

    rnd_text = "随机基准未生成。"
    if rnd.get("available"):
        rnd_text = (f"同交易次数（{ma.get('trades')} 次）的 {rnd['n']} 条随机择时，夏普分布 "
                    f"p5 {rnd['p05']} / 中位 {rnd['p50']} / p95 {rnd['p95']}；"
                    f"本策略夏普 <b>{ma.get('sharpe')}</b>。"
                    + ("落在随机分布 p5–p95 区间内，未显示超出随机基准的区分度。"
                       if ma.get("sharpe") is not None and rnd["p05"] <= ma["sharpe"] <= rnd["p95"]
                       else "落在随机分布 p5–p95 区间之外，超出随机基准区间（仍只基于单一指数与单一样本区间）。"))

    return f"""
<h2><em>08</em>策略回测（{esc(bt['index'])}，成本内建）</h2>
<div class="scroll"><table>
<thead><tr><th>策略</th><th>累计收益</th><th>年化</th><th>年化波动</th><th>夏普</th><th>最大回撤</th><th>交易次数</th></tr></thead>
<tbody>
{row('双均线 20/60 择时', ma)}
{row('买入持有', hold)}
</tbody></table></div>
<div class="note">区间 {esc(bt['range'][0])} → {esc(bt['range'][1])}；单边手续费 {bt['cost_bps']}bp +
滑点 {bt['slip_bps']}bp，T 日收盘出信号、T+1 日收盘成交，入场离场各扣一次；样本内截止 {esc(bt['is_end'])}。</div>
{seg_rows}
<div class="note">{rnd_text}</div>
{grid_rows}
<div class="note">参数网格全部列出，不挑最优参数展示；样本外与样本内分开报告，避免"全样本最优"的假象。</div>"""


def render_sources(snap: dict) -> str:
    rows = []
    ok_count = 0
    for s in snap["sources"]:
        badge = "ok" if s.get("ok") else "bad"
        ok_count += 1 if s.get("ok") else 0
        rows.append(
            f"<tr><td>{esc(s.get('name'))}</td>"
            f"<td><span class='badge {badge}'>{'成功' if s.get('ok') else '失败'}</span></td>"
            f"<td>{s.get('http') or '—'}</td>"
            f"<td>{s.get('bytes', 0):,}</td>"
            f"<td>{s.get('ms', 0)}</td>"
            f"<td>{s.get('rows') if s.get('rows') is not None else '—'}</td>"
            f"<td class='note'>{esc((s.get('error') or '')[:80])}</td></tr>")
    return f"""
<h2><em>09</em>数据血缘（本次采集逐条记录）</h2>
<div class="scroll"><table>
<thead><tr><th>接口</th><th>结果</th><th>HTTP</th><th>字节</th><th>耗时(ms)</th><th>行数</th><th>错误</th></tr></thead>
<tbody>{''.join(rows)}</tbody></table></div>
<div class="note">共 {len(snap['sources'])} 次请求，成功 {ok_count} 次。
每个数字都能对应到这张表里的一行，没有来路不明的数据。</div>"""


def render_method(snap: dict) -> str:
    m = snap["market"]
    mh = snap.get("market_history") or {}
    hist_samples = mh.get("samples", snap.get("history_samples", 1))
    need = mh.get("need", config.MIN_PERCENTILE_SAMPLES)
    if hist_samples >= need:
        hist_note = ("全A中位 PE 的历史分位来自自建逐日快照，当前样本 %d 天，已启用（≥%d 天）；"
                     "分位越高表示相对历史越高。" % (hist_samples, need))
    else:
        hist_note = ("全A中位 PE 的历史分位需要逐日快照积累，当前样本 %d 天，"
                     "%d 天以内不给分位（估值因子暂不参与）。" % (hist_samples, need))
    return f"""
<h2><em>10</em>方法与口径</h2>
<div class="split">
  <div class="card">
    <b>计算口径</b>
    <ul class="tight">
      <li>宽度：逐票涨跌幅 &gt; 0 / = 0 / &lt; 0 计数，样本为接口返回的全部 A 股（本次 {m['breadth']['total']:,} 只）。</li>
      <li>估值：PE(TTM)、PB 取中位数，剔除负值及 PE&gt;500、PB&gt;50 的极端值；破净率 = PB&lt;1 占比。</li>
      <li>涨跌停：优先用交易所口径的涨跌停池；接口不可用时按板块价格笼子近似（主板 ±10%、双创 ±20%、北交所 ±30%、ST ±5%）。</li>
      <li>股债性价比 ERP = 100 / 全A中位PE − 10Y 国债收益率。</li>
      <li>市场状态分：5 因子加权，<b>只对可用因子归一化</b>，缺失因子不按 0 分计入。</li>
      <li>回测：双均线 T 日信号、T+1 日收盘成交，单边成本 {config.BACKTEST['cost_bps']}bp + 滑点 {config.BACKTEST['slip_bps']}bp。</li>
    </ul>
  </div>
  <div class="card">
    <b>已知限制（不做隐藏）</b>
    <ul class="tight">
      <li>{esc(hist_note)}</li>
      <li>北向资金自 2024-08-19 起停止实时披露，本页不提供该指标，也不拿旧值充数。</li>
      <li>港股/美股仅取实时报价，无日线，因此不给区间涨跌与分位。</li>
      <li>逐票样本来自{esc(all_a_source_label(snap))}（东财优先、新浪兜底），与交易所公布家数存在差异（停牌、退市整理、代码迁移等）。</li>
      <li>交易日判定按工作日估算，未接入节假日日历；长假附近滞后天数会偏高。</li>
      <li>回测为规则演示，不含冲击成本与容量约束，不构成任何投资建议。</li>
    </ul>
  </div>
</div>"""


def render(snap: dict) -> str:
    return f"""<!DOCTYPE html>
<html lang="zh-CN"><head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<link rel="icon" href="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 16 16'%3E%3Crect width='16' height='16' rx='3' fill='%231d3f66'/%3E%3Cpath d='M3 11l3-4 3 2 4-6' stroke='%23fff' fill='none' stroke-width='1.6'/%3E%3C/svg%3E">
<title>市场全景 · {esc(snap['trade_date'])} · stockintel</title>
<meta name="description" content="{esc('stockintel 市场全景：A 股市场状态、宽度、估值、利率、跨资产、回测与数据血缘的静态快照，数据日 ' + str(snap['trade_date']) + '。')}">
<style>{CSS}</style>
</head><body><div class="wrap">
{render_header(snap)}
{render_hero(snap)}
{render_kpis(snap)}
{render_indices(snap)}
{render_breadth(snap)}
{render_industries(snap)}
{render_cross_asset(snap)}
{render_rates(snap)}
{render_backtest(snap)}
{render_sources(snap)}
{render_method(snap)}
<footer>
  由 stockintel.market 生成于 {esc(snap['generated_at'])} ·
  数据日 {esc(snap['trade_date'])} · 采集 {snap['elapsed_s']}s ·
  页面无外部请求、无 JS 依赖、无第三方字体 ·
  {esc(config.DISCLAIMER)}
</footer>
</div></body></html>"""


def render_markdown(snap: dict) -> str:
    """同一份快照的 Markdown 版,方便直接贴进日报或微信。"""
    m = snap["market"]
    b, v, lim, y = m["breadth"], m["valuation"], m["limit"], m["yields"]
    regime = snap["regime"]
    score_text = "%.1f" % regime["score"] if regime.get("score") is not None else "—"
    lines = [
        "# 市场全景 %s" % snap["trade_date"],
        "",
        "> 数据日 %s · 生成 %s · %s · 采集 %ss · 数据源 %d/%d · 逐票样本 %s 只"
        % (snap["trade_date"], snap["generated_at"], snap["session"], snap["elapsed_s"],
           snap["coverage"]["sources_ok"], snap["coverage"]["sources_total"],
           "{:,}".format(snap["coverage"]["all_a_rows"])),
        "",
        "## 状态",
        "",
        "**%s**（%s 分，因子覆盖率 %.0f%%）%s"
        % (regime["label"]["name"], score_text, regime["coverage"] * 100,
           "：" + regime["label"].get("hint", "")),
        "",
    ]
    for name, factor in regime["factors"].items():
        label = {"breadth": "宽度", "volume": "量能", "trend": "趋势",
                 "valuation": "估值", "sentiment": "情绪"}.get(name, name)
        if factor.get("available"):
            lines.append("- %s：%.0f 分（权重 %.0f%%）— %s"
                         % (label, factor.get("score") or 0, factor["weight"] * 100,
                            factor.get("detail", "")))
        else:
            lines.append("- %s：未参与（%s）" % (label, factor.get("reason", "缺失")))
    lines += [
        "",
        "## 关键指标",
        "",
        "| 指标 | 数值 | 说明 |",
        "|---|---|---|",
        "| 上涨占比 | %.1f%% | 上涨 %s / 下跌 %s / 平盘 %s |"
        % (b["adv_ratio"], "{:,}".format(b["adv"]), "{:,}".format(b["dec"]), "{:,}".format(b["flat"])),
        "| 个股中位涨跌 | %+.2f%% | 均值 %+.2f%% |" % (b["median_pct"], b["mean_pct"]),
        "| 两市成交额 | %s 亿 | %s |"
        % ("{:,.0f}".format(b["amount_yi"]), m.get("amount_basis", "")),
        "| 涨停 / 跌停 | %d / %d | %s |"
        % (lim["up"], lim["down"], "交易所口径" if lim.get("method") == "exchange" else "近似口径"),
        "| 全 A 中位 PE | %.2f | 有效样本 %s 只 |" % (v["pe_median"], "{:,}".format(v["pe_n"])),
        "| 全 A 中位 PB | %.2f | 破净率 %.1f%% |" % (v["pb_median"], v["below_book_ratio"]),
    ]
    if m["erp"].get("available"):
        lines.append("| 股债相对溢价 ERP | %.2f%% | 100/中位PE − 10Y 国债 |" % m["erp"]["value"])
    if y.get("available"):
        lines.append("| 10Y 国债 | %.2f%% | 中债 %s |" % (y["curve"]["cn_10y"], y["as_of"]))
        if y.get("spread_cn_us_10y") is not None:
            lines.append("| 中美 10Y 利差 | %.2fpct | 美债 %s |"
                         % (y["spread_cn_us_10y"], y.get("prev_as_of") or y["as_of"]))
    if m["margin"].get("available"):
        lines.append("| 两融余额 | %s 亿 | 截至 %s |"
                     % ("{:,.1f}".format(m["margin"]["balance_yi"]), m["margin"]["as_of"]))
    lines += ["", "## 指数", "", "| 指数 | 收盘 | 当日 | 5 日 | 20 日 | 60 日 |",
              "|---|---|---|---|---|---|"]
    for item in m["indices"]:
        if not item.get("available"):
            lines.append("| %s | — | 未取到 | — | — | — |" % item["name"])
            continue
        def fmt(x):
            return "—" if x is None else "%+.2f%%" % x
        lines.append("| %s | %s | %s | %s | %s | %s |"
                     % (item["name"], "{:,.2f}".format(item["close"]), fmt(item.get("pct")),
                        fmt(item.get("r5")), fmt(item.get("r20")), fmt(item.get("r60"))))
    bt = snap.get("backtest") or {}
    if bt.get("enabled"):
        ma, hold = bt["ma"]["stats"], bt["hold"]
        lines += ["", "## 回测（%s，含成本）" % bt["index"], "",
                  "| 策略 | 年化 | 夏普 | 最大回撤 | 交易次数 |", "|---|---|---|---|---|",
                  "| 双均线 20/60 | %.2f%% | %.2f | %.2f%% | %s |"
                  % (ma["cagr"], ma["sharpe"], ma["mdd"], ma["trades"]),
                  "| 买入持有 | %.2f%% | %.2f | %.2f%% | — |"
                  % (hold["cagr"], hold["sharpe"], hold["mdd"]), ""]
        rnd = bt.get("random") or {}
        if rnd.get("available"):
            lines.append("随机基准（同交易次数 %d 条）：夏普 p5 %.2f / 中位 %.2f / p95 %.2f；"
                         "本策略 %.2f。" % (rnd["n"], rnd["p05"], rnd["p50"], rnd["p95"], ma["sharpe"]))
    if snap["warnings"]:
        lines += ["", "## 缺失与告警", ""] + ["- %s" % w for w in snap["warnings"]]
    lines += ["", "---", "", config.DISCLAIMER]
    return "\n".join(lines)


def build(snapshot_path: str | Path, out_path: str | Path | None = None) -> Path:
    snapshot_path = Path(snapshot_path)
    snap = json.loads(snapshot_path.read_text(encoding="utf-8"))
    html_text = render(snap)
    out_path = Path(out_path) if out_path else snapshot_path.with_suffix(".html")
    out_path.write_text(html_text, encoding="utf-8")
    # 同时落一份 Markdown,方便贴进日报
    snapshot_path.with_suffix(".md").write_text(render_markdown(snap), encoding="utf-8")
    return out_path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="render market snapshot to self-contained HTML")
    parser.add_argument("snapshot", help="data/market_YYYYMMDD.json")
    parser.add_argument("--out", help="输出 HTML 路径")
    args = parser.parse_args(argv)
    path = build(args.snapshot, args.out)
    size = path.stat().st_size / 1024
    print(json.dumps({"html": str(path), "kb": round(size, 1)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
