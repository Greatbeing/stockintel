# -*- coding: utf-8 -*-
"""用 Vela(@luxalgo/vela) 渲染交互式 K 线页,支持联网取数。

两条数据通路
1. 离线:页面内联 snapshot 里的日线(打开即画,断网也能看)。
2. 联网:浏览器打本机 /api/bars,由 Python 侧去新浪取日线/分钟线。
   浏览器不直连行情源,避免 CORS 与"两个源口径不一致"。

Vela 是 LuxAlgo 的开源 WebGL2 图表库(Apache-2.0 + NOTICE 归属要求),图内水印保留。
"""

from __future__ import annotations

import argparse
import json
import shutil
from datetime import datetime
from pathlib import Path

from . import config
from .build_html import CSS, esc
from .build_site import EXTRA_CSS, PANELS, SITE_BASE

VELA_JS = (Path(__file__).resolve().parent / "web" / "node_modules"
           / "@luxalgo" / "vela" / "dist" / "vela.global.min.js")

PAGE_CSS = """
#chart{height:520px;background:var(--card);border:1px solid var(--line);
  border-radius:var(--radius);overflow:hidden;margin-top:4px}
.chart-note{color:var(--sub);font-size:12.5px;margin-top:10px;line-height:1.75}
.toolbar{display:flex;gap:10px;flex-wrap:wrap;align-items:center;margin:18px 0 12px}
.toolbar .grp{display:flex;gap:2px;background:var(--card);border:1px solid var(--line);
  border-radius:var(--radius);padding:3px}
.toolbar button{font:inherit;font-size:12.5px;padding:6px 11px;border-radius:3px;cursor:pointer;
  border:1px solid transparent;background:transparent;color:var(--sub)}
.toolbar button:hover{color:var(--ink)}
.toolbar button.on{background:rgba(154,116,52,.14);color:var(--ink);font-weight:650}
.toolbar .live{border:1px solid var(--line);background:var(--card);color:var(--sub)}
.toolbar .live.on{border-color:var(--ok);color:var(--ok);font-weight:600}
.toolbar .hint{color:var(--sub);font-size:12px}
.kpi-row{display:grid;grid-template-columns:repeat(4,1fr);gap:16px;margin:18px 0}
@media(max-width:820px){.kpi-row{grid-template-columns:repeat(2,1fr)}}
.kpi-row div{border-top:1px solid var(--ink);padding:12px 2px 0}
.kpi-row .k{font-size:10.5px;color:var(--sub);letter-spacing:.14em;text-transform:uppercase}
.kpi-row .v{font-family:var(--serif);font-size:26px;font-weight:600;margin-top:4px;
  line-height:1.2}
#vela-status.err{color:var(--bad)}
"""

SCALES = [(240, "日线"), (60, "60 分"), (15, "15 分"), (5, "5 分")]
TIMEFRAME = {240: "1D", 60: "1h", 15: "15m", 5: "5m"}

SCRIPT = """
<script src="vela.global.min.js"></script>
<script>
(function () {
  var embedded = JSON.parse(document.getElementById('vela-data').textContent);
  var names = JSON.parse(document.getElementById('vela-names').textContent);
  var lib = window.Vela || {};
  var Chart = lib.Vela || lib.default || lib;
  var el = document.getElementById('chart');
  var status = document.getElementById('vela-status');
  var liveBtn = document.getElementById('live-btn');
  var refreshBtn = document.getElementById('refresh-btn');
  var state = { symbol: Object.keys(embedded)[0], scale: 240, live: false, timer: null };

  function dark() {
    return window.matchMedia('(prefers-color-scheme: dark)').matches;
  }
  function label(scale) {
    return ({240: '日线', 60: '60 分', 15: '15 分', 5: '5 分'})[scale] || scale;
  }
  function draw(bars, info) {
    if (typeof Chart !== 'function') { return false; }
    el.innerHTML = '';
    try {
      new Chart(el, { data: bars, timeframe: ({240: '1D', 60: '1h', 15: '15m', 5: '5m'})[state.scale], theme: dark() ? 'dark' : 'light' });
    } catch (err) {
      status.textContent = '图表渲染失败：' + err.message;
      status.className = 'chart-note err';
      return false;
    }
    var name = names[state.symbol] || (embedded[state.symbol] ? embedded[state.symbol].name : state.symbol);
    status.className = 'chart-note';
    status.textContent = name + ' · ' + bars.length + ' 根 · ' + label(state.scale) +
      (info && info.as_of ? ' · 数据截至 ' + info.as_of : '') +
      (info && info.fetched_at ? ' · 取自 ' + info.source + ' ' + info.fetched_at : ' · 本地快照');
    return true;
  }
  function setOn(sel, attr, value) {
    Array.prototype.forEach.call(document.querySelectorAll(sel), function (b) {
      b.classList.toggle('on', b.getAttribute(attr) === String(value));
    });
  }
  function renderLocal() {
    var item = embedded[state.symbol];
    if (!item) { fetchBars(); return; }
    draw(item.bars, null);
  }
  function fetchBars() {
    status.className = 'chart-note';
    status.textContent = '正在取数…';
    var url = '/api/bars?symbol=' + encodeURIComponent(state.symbol) +
              '&scale=' + state.scale + '&limit=300';
    fetch(url, { cache: 'no-store' })
      .then(function (r) { return r.json(); })
      .then(function (data) {
        if (data.error) { throw new Error(data.error); }
        draw(data.bars, data);
      })
      .catch(function (err) {
        var has = !!embedded[state.symbol];
        if (has) { renderLocal(); }
        status.className = 'chart-note err';
        status.textContent = '联网取数失败：' + err.message +
          (has ? '（继续显示本地快照）' : '（该标的无离线数据，需由 python -m market.serve 提供联网取数）');
      });
  }
  function load() {
    if (state.live || state.scale !== 240 || !embedded[state.symbol]) { fetchBars(); } else { renderLocal(); }
  }
  function setLive(on) {
    state.live = on;
    liveBtn.classList.toggle('on', on);
    liveBtn.textContent = on ? '实时：开（15s）' : '实时：关';
    if (state.timer) { clearInterval(state.timer); state.timer = null; }
    if (on) {
      fetchBars();
      state.timer = setInterval(fetchBars, 15000);
    } else {
      load();
    }
  }

  Array.prototype.forEach.call(document.querySelectorAll('[data-symbol]'), function (btn) {
    btn.addEventListener('click', function () {
      state.symbol = btn.getAttribute('data-symbol');
      setOn('[data-symbol]', 'data-symbol', state.symbol);
      load();
    });
  });
  Array.prototype.forEach.call(document.querySelectorAll('[data-scale]'), function (btn) {
    btn.addEventListener('click', function () {
      state.scale = parseInt(btn.getAttribute('data-scale'), 10);
      setOn('[data-scale]', 'data-scale', state.scale);
      load();
    });
  });
  liveBtn.addEventListener('click', function () { setLive(!state.live); });
  refreshBtn.addEventListener('click', function () { fetchBars(); });

  if (typeof Chart !== 'function') {
    status.className = 'chart-note err';
    status.textContent = 'Vela 未加载成功（脚本被拦截或文件缺失），上方数字与 JSON 仍可用。';
    return;
  }
  renderLocal();
})();
</script>
"""


def shell(title: str, body: str, snap: dict, active: str = "chart") -> str:
    nav = "".join(
        f'<a class="nav{" on" if p["id"] == active else ""}" href="{p["id"]}.html">'
        f'<b>{p["no"]}</b>{esc(p["title"])}</a>'
        for p in PANELS)
    for pid, label in (("history", "历史"), ("chart", "K 线"), ("about", "关于")):
        on = " on" if active == pid else ""
        aria = ' aria-current="page"' if active == pid else ""
        nav += f'<a class="nav extra{on}"{aria} href="{pid}.html">{label}</a>'
    trade_date = esc(snap.get("trade_date") or "—")
    generated = esc(snap.get("generated_at") or "—")
    canonical = f"{SITE_BASE}/chart.html"
    return f"""<!DOCTYPE html>
<html lang="zh-CN"><head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="color-scheme" content="light dark">
<link rel="canonical" href="{canonical}">
<meta property="og:url" content="{canonical}">
<meta property="og:site_name" content="stockintel 市场实验室">
<meta name="twitter:card" content="summary">
<meta name="theme-color" content="#f5f1e8" media="(prefers-color-scheme:light)">
<meta name="theme-color" content="#0d1015" media="(prefers-color-scheme:dark)">
<link rel="alternate" type="application/rss+xml" title="stockintel 市场实验室订阅源" href="feed.xml">
<link rel="icon" href="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 32 32'%3E%3Crect width='32' height='32' rx='4' fill='%231c3b57'/%3E%3Cpath d='M6 22l6-8 5 4 7-11' stroke='%23e0c18c' fill='none' stroke-width='2.4' stroke-linecap='round' stroke-linejoin='round'/%3E%3C/svg%3E">
<title>{esc(title)}</title><style>{CSS}{EXTRA_CSS}{PAGE_CSS}</style></head>
<body><a class="skip" href="#main">跳到正文</a><div class="wrap" id="main">
<nav class="topnav" aria-label="站点导航">
  <a class="home" href="index.html"><span class="mark">stockintel</span><i>市场实验室</i></a>
  {nav}
</nav>
{body}
<footer>
  <div class="foot-grid">
    <div class="foot-brand">
      <div class="fb">stockintel · 市场实验室</div>
      <p>{esc(config.DISCLAIMER)}</p>
    </div>
    <div class="foot-col">
      <div class="fh">数据</div>
      <a href="data/market_snapshot.json" download>本次快照 JSON</a>
      <a href="data/market_history.csv" download>历史样本 CSV</a>
      <a href="data/README.md" download>数据说明与校验</a>
      <a href="feed.xml">RSS 订阅</a>
    </div>
    <div class="foot-col">
      <div class="fh">站点</div>
      <a href="history.html">历史档案</a>
      <a href="about.html">关于这个实验室</a>
      <a href="https://github.com/Greatbeing/stockintel">GitHub 仓库</a>
      <a href="chart.html">交互 K 线</a>
      <a href="sitemap.xml">站点地图</a>
    </div>
  </div>
  <div class="colophon">数据日 <b>{trade_date}</b> · 生成 <b>{generated}</b> ·
    由 stockintel.market 从一份快照静态生成 · 零外部请求</div>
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

    # 按钮与 /api/bars 白名单同源(config.CHART_SYMBOLS);未内嵌的标的标注「联网」
    names = dict(config.CHART_SYMBOLS)
    for k, v in payload.items():
        names.setdefault(k, v["name"])
    order = list(payload) + [k for k in names if k not in payload]
    tabs = []
    for i, k in enumerate(order):
        cls = "on" if i == 0 else ""
        if k in payload:
            tabs.append(f'<button data-symbol="{esc(k)}" class="{cls}">{esc(names[k])}</button>')
        else:
            tabs.append(f'<button data-symbol="{esc(k)}" class="{cls}" '
                        f'title="离线快照未内嵌，点击即经本机服务联网取数">{esc(names[k])} ·联网</button>')
    symbol_tabs = "".join(tabs)
    names_json = json.dumps(names, ensure_ascii=False, separators=(",", ":"))
    online_only = [names[k] for k in order if k not in payload]
    scale_tabs = "".join(
        f'<button data-scale="{s}" class="{"on" if s == 240 else ""}">{esc(name)}</button>'
        for s, name in SCALES)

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
  <div class="sub">本地快照打开即画；点「实时」或切换分钟周期时，由本机 /api/bars 联网取新浪行情。</div>
  <div class="qt">数据通路：浏览器 → 127.0.0.1:8791/api/bars → 新浪 K 线（浏览器不直连行情源，避免 CORS）</div>
</div>
<div class="banner ok">数据日 <b>{esc(snap['trade_date'])}</b> · 生成 {esc(snap['generated_at'])} ·
  离线数据来自本地 snapshot；联网数据按需拉取，不写入快照</div>
<div class="toolbar">
  <div class="grp">{symbol_tabs}</div>
  <div class="grp">{scale_tabs}</div>
  <button id="live-btn" class="live" type="button">实时：关</button>
  <button id="refresh-btn" type="button">刷新</button>
  <span class="hint">实时模式每 15 秒拉一次；日线在收盘后才有变化</span>
</div>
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
  <code>vela.global.min.js</code> 本地加载；联网只发生在点「实时」/切分钟周期时，
  请求发往本机 <code>/api/bars</code>，可随时断开。
</div>
<div class="chart-note">离线内嵌 {len(payload)} 个标的（{esc('、'.join(names[k] for k in payload))}）；
  {esc('、'.join(online_only)) or '无'} 只能联网查看（需本机 <code>python -m market.serve</code>）。</div>
<div id="vela-data" type="application/json" style="display:none">{payload_json}</div>
<div id="vela-names" type="application/json" style="display:none">{names_json}</div>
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
