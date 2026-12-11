# -*- coding: utf-8 -*-
"""用 Vela(@luxalgo/vela) 渲染交互式 K 线页。

Vela 是 LuxAlgo 的开源 WebGL2 图表库(Apache-2.0 + NOTICE 归属要求),这里用它画
沪深300 / 上证指数的日线,数据全部来自本地 snapshot,不联网取行情。

产物: data/site/chart.html + data/site/vela.global.min.js
"""

from __future__ import annotations

import argparse
import json
import shutil
from datetime import datetime
from pathlib import Path

from . import config
from .build_html import CSS, esc
from .build_site import EXTRA_CSS, PANELS

VELA_JS = Path(__file__).resolve().parent / "web" / "node_modules" / "@luxalgo" / "vela" / "dist" / "vela.global.min.js"

PAGE_CSS = """
#chart{height:520px;background:var(--card);border:1px solid var(--line);border-radius:10px;overflow:hidden}
.chart-note{color:var(--sub);font-size:12.5px;margin-top:10px}
.tabs{display:flex;gap:6px;margin:14px 0}
.tabs button{font:inherit;font-size:13.5px;padding:6px 12px;border-radius:8px;cursor:pointer;
  border:1px solid var(--line);background:var(--card);color:var(--sub)}
.tabs button.on{color:var(--ink);border-color:var(--accent);font-weight:600}
.kpi-row{display:grid;grid-template-columns:repeat(4,1fr);gap:10px;margin:14px 0}
@media(max-width:820px){.kpi-row{grid-template-columns:repeat(2,1fr)}}
.kpi-row div{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:12px 14px}
.kpi-row .k{font-size:12px;color:var(--sub)}
.kpi-row .v{font-size:20px;font-weight:700;margin-top:2px}
"""

SCRIPT = """
<script src="vela.global.min.js"></script>
<script>
(function () {
  var data = JSON.parse(document.getElementById('vela-data').textContent);
  var keys = Object.keys(data);
  var lib = window.Vela || {};
  var Chart = lib.Vela || lib.default || lib;
  var el = document.getElementById('chart');
  var status = document.getElementById('vela-status');
  if (typeof Chart !== 'function') {
    status.textContent = 'Vela 未加载成功（脚本被拦截或文件缺失），本页数据仍可在 JSON 中查看。';
    return;
  }
  function render(key) {
    var item = data[key];
    el.innerHTML = '';
    try {
      new Chart(el, {
        data: item.bars,
        timeframe: '1D',
        theme: window.matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light'
      });
      status.textContent = item.name + ' · ' + item.bars.length + ' 根日线 · 数据截至 ' + item.last_date;
    } catch (err) {
      status.textContent = '图表渲染失败：' + err.message;
    }
  }
  var first = keys[0];
  render(first);
  var tabs = document.querySelectorAll('.tabs button');
  Array.prototype.forEach.call(tabs, function (btn) {
    btn.addEventListener('click', function () {
      Array.prototype.forEach.call(tabs, function (b) { b.classList.remove('on'); });
      btn.classList.add('on');
      render(btn.getAttribute('data-key'));
    });
  });
})();
</script>
"""


def shell(title: str, body: str, snap: dict, active: str = "chart") -> str:
    """自己拼页面骨架。

    不复用 build_site.page():用 `python -m market.build_site` 运行时本模块会被
    以 `market.build_site` 再导入一次,那份模块的 CURRENT 是空的,复用会 KeyError。
    """
    nav = "".join(
        f'<a class="nav{" on" if p["id"] == active else ""}" href="{p["id"]}.html">'
        f'<b>{p["no"]}</b>{esc(p["title"])}</a>'
        for p in PANELS)
    return f"""<!DOCTYPE html>
<html lang="zh-CN"><head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<link rel="icon" href="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 16 16'%3E%3Crect width='16' height='16' rx='3' fill='%231d3f66'/%3E%3Cpath d='M3 11l3-4 3 2 4-6' stroke='%23fff' fill='none' stroke-width='1.6'/%3E%3C/svg%3E">
<title>{esc(title)}</title><style>{CSS}{EXTRA_CSS}{PAGE_CSS}</style></head>
<body><div class="wrap">
<nav class="topnav"><a class="home" href="index.html">stockintel · 市场实验室</a>{nav}
<a class="nav chart on" href="chart.html">K 线</a>
<a class="nav bench" href="benchmark.html">对标</a></nav>
{body}
<footer>
  由 stockintel.market 生成 · 数据日 <b>{esc(snap['trade_date'])}</b> ·
  {esc(config.DISCLAIMER)}
</footer></div></body></html>"""


def render(snap: dict) -> str:
    charts = snap.get("charts") or {}
    if not charts:
        return shell("图表 · 市场实验室", "<h1>图表</h1><p>本次快照没有 K 线数据。</p>", snap)
    payload = {}
    for key, item in charts.items():
        bars = item["bars"]
        payload[key] = {
            "name": item["name"],
            "last": bars[-1]["time"],
            "last_date": datetime.fromtimestamp(bars[-1]["time"] / 1000).strftime("%Y-%m-%d"),
            "bars": bars,
        }
    payload_json = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))

    tabs = "".join(
        f'<button data-key="{esc(k)}" class="{"on" if i == 0 else ""}">{esc(v["name"])}</button>'
        for i, (k, v) in enumerate(payload.items()))

    # 顶部四个数字:取最后一个交易日
    first_key = next(iter(payload))
    bars = payload[first_key]["bars"]
    last, prev = bars[-1], (bars[-2] if len(bars) > 1 else bars[-1])
    chg = (last["close"] / prev["close"] - 1) * 100 if prev["close"] else 0
    high = max(b["high"] for b in bars[-20:])
    low = min(b["low"] for b in bars[-20:])
    vol = last.get("volume") or 0
    body = f"""
<div class="panel-head">
  <div class="no">CHART · VELA</div>
  <h1>K 线（交互）</h1>
  <div class="sub">用 LuxAlgo 的 Vela™ 渲染，数据来自本地 snapshot，不联网取行情。</div>
  <div class="qt">主图：{esc(payload[first_key]['name'])} 日线 · 最近 {len(bars)} 根 ·
    可缩放拖动、切换标的、悬停查看 OHLCV</div>
</div>
<div class="banner ok">数据日 <b>{esc(snap['trade_date'])}</b> · 生成 {esc(snap['generated_at'])} ·
  来源：新浪日线（本页只读本地 JSON，图表库文件同样本地加载）</div>
<div class="tabs">{tabs}</div>
<div id="chart"></div>
<div class="chart-note" id="vela-status">正在加载图表…</div>
<div class="kpi-row">
  <div><div class="k">最新收盘</div><div class="v">{last['close']:,.2f}</div></div>
  <div><div class="k">当日涨跌</div><div class="v">{chg:+.2f}%</div></div>
  <div><div class="k">20 日区间</div><div class="v">{low:,.0f} – {high:,.0f}</div></div>
  <div><div class="k">成交量</div><div class="v">{vol / 1e8:,.1f} 亿股</div></div>
</div>
<div class="chart-note">
  图表由 <b>Vela™</b>（LuxAlgo，Apache-2.0）渲染，其归属水印保留在图表内。
  本页不含任何外部请求：<code>vela.global.min.js</code> 与数据都来自本机。
  若脚本被拦截，上方数字与 <code>data/market_*.json</code> 仍可独立使用。
</div>
<div id="vela-data" type="application/json" style="display:none">{payload_json}</div>
{SCRIPT}"""

    return shell("K 线 · 市场实验室", body, snap, active="chart")


def build(snapshot_path: str | Path, out_dir: str | Path | None = None) -> list[Path]:
    snapshot_path = Path(snapshot_path)
    snap = json.loads(snapshot_path.read_text(encoding="utf-8"))
    out = Path(out_dir) if out_dir else snapshot_path.parent / "site"
    out.mkdir(parents=True, exist_ok=True)
    written = []
    if VELA_JS.is_file():
        target = out / "vela.global.min.js"
        shutil.copyfile(VELA_JS, target)
        written.append(target)
    path = out / "chart.html"
    path.write_text(render(snap), encoding="utf-8")
    written.append(path)
    return written


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="render the Vela chart page")
    parser.add_argument("snapshot")
    parser.add_argument("--out")
    args = parser.parse_args(argv)
    files = build(args.snapshot, args.out)
    print(json.dumps({"files": [str(f) for f in files]}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
