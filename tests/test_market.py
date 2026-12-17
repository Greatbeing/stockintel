# -*- coding: utf-8 -*-
"""market 模块单测:全部离线运行,不依赖网络与真实行情。

覆盖点
- 缺失值处理:接口返回 '-' 时必须是 None,不能被当成 0。
- 状态打分:缺失因子不按 0 分计入,权重自动归一化。
- 涨跌停近似:按板块价格笼子识别。
- 回测:成本必须真实减少收益;随机基准可复现。
- 渲染:关键区块存在、页面不引用任何外部资源、体积在预算内。
"""

from __future__ import annotations

import json
import unittest

from market import backtest, build_html, config, metrics


class TestBasics(unittest.TestCase):
    def test_to_float_handles_missing(self):
        self.assertIsNone(metrics.to_float("-"))
        self.assertIsNone(metrics.to_float(None))
        self.assertIsNone(metrics.to_float(""))
        self.assertIsNone(metrics.to_float("nan"))
        self.assertEqual(metrics.to_float("12.5"), 12.5)

    def test_median_ignores_none(self):
        self.assertEqual(metrics.median([1, None, 3]), 2)
        self.assertIsNone(metrics.median([None, None]))


class TestBreadthValuation(unittest.TestCase):
    def test_breadth_counts(self):
        stocks = [
            {"price": 10, "pct": 2.0, "amount": 1e8},
            {"price": 10, "pct": -1.0, "amount": 2e8},
            {"price": 10, "pct": 0.0, "amount": 3e8},
            {"price": None, "pct": None, "amount": 0},        # 停牌
            {"price": 10, "pct": 6.0, "amount": 4e8},
        ]
        out = metrics.breadth(stocks)
        self.assertEqual((out["adv"], out["dec"], out["flat"]), (2, 1, 1))
        self.assertEqual(out["suspended"], 1)
        self.assertEqual(out["total"], 4)
        self.assertAlmostEqual(out["adv_ratio"], 50.0, places=1)
        self.assertAlmostEqual(out["amount_yi"], 10.0, places=1)
        self.assertEqual(out["up_5pct"], 1)

    def test_valuation_excludes_negative_and_extreme(self):
        stocks = [
            {"pe": 10, "pb": 1.0},
            {"pe": 20, "pb": 2.0},
            {"pe": -5, "pb": 0.5},        # 亏损股,PE 剔除;PB 保留且破净
            {"pe": 999, "pb": 80},        # 极端值剔除
        ]
        out = metrics.valuation(stocks)
        self.assertEqual(out["pe_n"], 2)
        self.assertAlmostEqual(out["pe_median"], 15.0)
        self.assertEqual(out["pb_n"], 3)
        self.assertAlmostEqual(out["below_book_ratio"], 33.3, places=1)


class TestPercentileFreshness(unittest.TestCase):
    def test_percentile_needs_samples(self):
        out = metrics.percentile_or_none([1, 2, 3], 3, min_samples=10)
        self.assertFalse(out["available"])
        self.assertEqual(out["n"], 3)
        out = metrics.percentile_or_none(list(range(1, 101)), 100, min_samples=10)
        self.assertTrue(out["available"])
        self.assertGreater(out["value"], 95)

    def test_freshness_levels(self):
        ok = metrics.freshness("2026-12-11", "2026-12-11", 1, 3)
        self.assertEqual(ok["level"], "ok")
        # T-1(如两融)在容忍范围内:滞后 1 个交易日仍算最新
        self.assertEqual(metrics.freshness("2026-12-10", "2026-12-11", 1, 3)["level"], "ok")
        # 滞后 2 个交易日 -> 黄
        warn = metrics.freshness("2026-12-09", "2026-12-11", 1, 3)
        self.assertEqual(warn["level"], "warn")
        self.assertEqual(warn["lag_days"], 2)
        bad = metrics.freshness("2026-12-03", "2026-12-11", 1, 3)
        self.assertEqual(bad["level"], "bad")
        self.assertEqual(metrics.freshness(None, "2026-12-11", 1, 3)["level"], "bad")

    def test_trading_days_skips_weekend(self):
        # 2026-12-04 周五 -> 2026-12-07 周一 = 1 个交易日
        self.assertEqual(metrics.trading_days_between("2026-12-04", "2026-12-07"), 1)


class TestRegime(unittest.TestCase):
    def test_missing_factor_is_not_zero(self):
        factors = {
            "breadth": {"weight": 0.5, "available": True, "score": 80},
            "valuation": {"weight": 0.5, "available": False, "reason": "样本不足"},
        }
        out = metrics.regime_score(factors)
        self.assertEqual(out["score"], 80.0)          # 不是 (80*0.5 + 0*0.5)/1 = 40
        self.assertEqual(out["coverage"], 0.5)
        self.assertEqual(out["missing"], ["valuation"])

    def test_all_missing_returns_none(self):
        out = metrics.regime_score({"a": {"weight": 1.0, "available": False}})
        self.assertIsNone(out["score"])

    def test_label_bands(self):
        bands = [(0, 25, "防御", ""), (25, 45, "防守", ""), (45, 60, "中性", "")]
        self.assertEqual(metrics.regime_label(30, bands)["name"], "防守")
        self.assertEqual(metrics.regime_label(None, bands)["name"], "无法判定")


class TestLimitAndIndustry(unittest.TestCase):
    def test_limit_rules_by_board(self):
        stocks = [
            {"code": "600000", "name": "浦发银行", "pct": 10.0},   # 主板涨停
            {"code": "300001", "name": "特锐德", "pct": 10.0},     # 创业板未涨停
            {"code": "300002", "name": "神州泰岳", "pct": 20.0},   # 创业板涨停
            {"code": "688001", "name": "华兴源创", "pct": -20.0},  # 科创板跌停
            {"code": "830799", "name": "艾融软件", "pct": 30.0},   # 北交所涨停
            {"code": "600001", "name": "*ST 某某", "pct": 5.0},    # ST 涨停
        ]
        out = metrics.limit_from_pct(stocks)
        self.assertEqual(out["up"], 4)
        self.assertEqual(out["down"], 1)

    def test_parse_sina_industry(self):
        text = ('var S_Finance_bankuai_sinaindustry = {'
                '"new_a":"new_a,玻璃行业,19,12.8,0.06,0.49,390513566,6491094613,sz002623,10.0,20.3,1.8,亚玛顿",'
                '"new_b":"new_b,银行,40,7.5,-0.16,-1.2,191009399,3316581692,sz002608,1.4,7.9,0.1,江苏国信"}')
        rows = metrics.parse_sina_industry(text)
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["industry"], "玻璃行业")
        self.assertGreater(rows[0]["pct"], rows[1]["pct"])
        self.assertEqual(rows[0]["leader"], "亚玛顿")


class TestBacktest(unittest.TestCase):
    def _series(self):
        closes = [100.0]
        for i in range(400):
            closes.append(closes[-1] * (1.004 if (i // 20) % 2 == 0 else 0.996))
        return closes

    def test_costs_reduce_returns(self):
        closes = self._series()
        free = backtest.run_ma_strategy(closes, 10, 30, 0.0, 0.0)["stats"]
        paid = backtest.run_ma_strategy(closes, 10, 30, 5.0, 2.0)["stats"]
        self.assertGreater(free["trades"], 0)
        self.assertLess(paid["total_return"], free["total_return"])

    def test_buy_and_hold_matches_price_change(self):
        closes = [100, 110, 121]
        out = backtest.buy_and_hold(closes)
        self.assertAlmostEqual(out["stats"]["total_return"], 21.0, places=2)

    def test_random_baseline_reproducible(self):
        closes = self._series()
        a = backtest.random_baseline(closes, 10, 50, 42, 5.0, 2.0)
        b = backtest.random_baseline(closes, 10, 50, 42, 5.0, 2.0)
        self.assertTrue(a["available"])
        self.assertEqual(a["p50"], b["p50"])

    def test_split_is_oos(self):
        dates = ["2024-01-01", "2024-06-01", "2025-01-01", "2026-01-01"]
        out = backtest.split_is_oos([1, 2, 3, 4], dates, "2024-12-31")
        self.assertTrue(out["ok"])
        self.assertEqual(out["oos"][0], 2)


class TestBeijingTime(unittest.TestCase):
    """UTC runner 上不能用本机时间判 A 股时段。"""

    def test_now_cn_is_utc_plus_8(self):
        from datetime import datetime, timedelta, timezone
        from market import collect
        before = datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(hours=8)
        got = collect._now_cn()
        after = datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(hours=8)
        self.assertTrue(before - timedelta(seconds=2) <= got <= after + timedelta(seconds=2))

    def test_session_labels(self):
        from datetime import datetime
        from market import collect

        def tue(h, m):
            return datetime(2026, 12, 15, h, m)

        self.assertEqual(collect._session_now(tue(9, 0)), "盘前")
        self.assertEqual(collect._session_now(tue(9, 30)), "盘中")
        self.assertEqual(collect._session_now(tue(12, 0)), "午间休市")
        self.assertEqual(collect._session_now(tue(13, 30)), "盘中")
        self.assertEqual(collect._session_now(tue(22, 42)), "收盘后")
        self.assertEqual(collect._session_now(datetime(2026, 12, 19, 10, 0)), "休市")


class TestRender(unittest.TestCase):
    def _snapshot(self):
        return {
            "schema": "stockintel.market/1",
            "generated_at": "2026-12-11 20:00:00",
            "trade_date": "2026-12-11",
            "session": "收盘后",
            "elapsed_s": 12.3,
            "coverage": {"all_a_rows": 5582, "sources_total": 3, "sources_ok": 3,
                         "factors_used": 1, "factors_total": 2},
            "market": {
                "breadth": {"adv": 3000, "dec": 2500, "flat": 82, "total": 5582,
                            "suspended": 0, "adv_ratio": 53.7, "median_pct": 0.2,
                            "mean_pct": 0.1, "amount_yi": 17000.0, "up_5pct": 100, "down_5pct": 90},
                "valuation": {"pe_median": 33.0, "pb_median": 2.3, "pe_n": 4000,
                              "pb_n": 5400, "below_book_ratio": 10.0},
                "limit": {"up": 50, "down": 5, "max_streak": 4, "up_top": [], "method": "exchange",
                          "date": "2026-12-11", "available": True},
                "amount_yi": 17000.0, "amount_ratio": 1.1, "amount_basis": "沪深300 量能",
                "indices": [{"name": "沪深300", "asset": "A股", "available": True, "close": 3989.75,
                             "pct": -0.68, "r5": -0.4, "r20": -1.0, "r60": 2.0,
                             "percentile": {"available": True, "value": 57.6, "n": 1022},
                             "as_of": "2026-12-11", "spark": [1, 2, 3], "ma20": 4000, "ma60": 3950}],
                "industries": [{"industry": "银行", "members": 40, "pct": 1.0,
                                "amount_yi": 300.0, "leader": "江苏银行"}],
                "commodities": [{"name": "沪金主连", "unit": "元/克", "price": 789.0,
                                 "pct": -1.8, "available": True}],
                "fx": [{"name": "美元/离岸人民币", "unit": "元", "value": 6.68, "pct": None,
                        "available": True}],
                "margin": {"available": True, "as_of": "2026-12-10", "balance_yi": 22059.8,
                           "chg_yi": 87.2, "share_of_float": 2.48, "history": []},
                "northbound": {"available": False, "reason": "已停止披露"},
                "yields": {"available": True, "as_of": "2026-12-11", "prev_as_of": "2026-12-10",
                           "curve": {"cn_1y": 0.4, "cn_2y": 1.1, "cn_5y": 1.3, "cn_10y": 1.52,
                                     "cn_30y": 1.98, "us_2y": 4.7, "us_5y": 4.7, "us_10y": 4.9,
                                     "us_30y": 5.3},
                           "filled_from_prev": [], "spread_cn_us_10y": -3.4,
                           "cn_slope_10y_2y": 0.41},
                "erp": {"available": True, "value": 1.5, "pe_median": 33.0, "cn10y": 1.52,
                        "formula": "100 / PE - 10Y"},
                "freshness": {},
            },
            "regime": {"score": 46.3, "coverage": 0.85, "used": ["breadth"],
                       "missing": ["valuation"], "contributions": {"breadth": 53.7},
                       "label": {"name": "中性", "hint": "多空混合"},
                       "note": "缺失因子不参与打分",
                       "factors": {
                           "breadth": {"weight": 0.3, "available": True, "score": 53.7,
                                       "detail": "上涨 3000 / 下跌 2500 家"},
                           "valuation": {"weight": 0.15, "available": False,
                                         "reason": "样本不足", "detail": "中位 PE 33.0"}}},
            "backtest": {"enabled": True, "index": "沪深300", "range": ["2022-09-21", "2026-12-11"],
                         "is_end": "20241231", "cost_bps": 5.0, "slip_bps": 2.0,
                         "ma": {"fast": 20, "slow": 60, "stats": {"total_return": -1.9, "cagr": -0.5,
                                                                  "vol": 11.8, "sharpe": 0.02,
                                                                  "mdd": -22.8, "trades": 20}},
                         "hold": {"total_return": 2.2, "cagr": 0.5, "vol": 17.6, "sharpe": 0.12,
                                  "mdd": -24.8},
                         "segments": {}, "grid": [{"fast": 20, "slow": 60, "cagr": -0.5,
                                                   "sharpe": 0.02, "mdd": -22.8, "trades": 20}],
                         "random": {"available": True, "n": 200, "p05": -0.5, "p50": 0.11, "p95": 0.62},
                         "equity_ma": [], "equity_hold": []},
            "sources": [{"name": "全A快照", "ok": True, "http": 200, "bytes": 1000, "ms": 200,
                         "rows": 5582, "error": None}],
            "warnings": [], "history_samples": 1, "log": [],
        }

    def test_render_has_sections_and_no_external_assets(self):
        html = build_html.render(self._snapshot())
        for marker in ("市场状态", "核心指标", "跨市场指数", "市场宽度", "行业轮动",
                       "商品与汇率", "利率与资金", "策略回测", "数据血缘", "方法与口径"):
            self.assertIn(marker, html)
        self.assertNotIn("<script", html)
        # 不允许引用任何外部资源(只允许 data: 内联图标与 svg 命名空间)
        self.assertNotIn('src="http', html)
        self.assertNotIn('href="http', html)
        self.assertNotIn("@import", html)
        self.assertNotIn("fonts.googleapis", html)
        self.assertLess(len(html.encode("utf-8")), 200 * 1024)

    def test_missing_factor_rendered_as_missing(self):
        html = build_html.render(self._snapshot())
        self.assertIn("未参与", html)
        self.assertIn("样本不足", html)

    def test_json_snapshot_roundtrip(self):
        snap = self._snapshot()
        text = json.dumps(snap, ensure_ascii=False)
        self.assertEqual(json.loads(text)["trade_date"], "2026-12-11")

    def test_chart_page_renders_without_js_runtime(self):
        from market import chart_page
        snap = self._snapshot()
        snap["charts"] = {"sh000300": {"name": "沪深300", "bars": [
            {"time": 1796918400000, "open": 1.0, "high": 2.0, "low": 0.5, "close": 1.5, "volume": 10.0}]}}
        html = chart_page.render(snap)
        self.assertIn("vela-data", html)
        self.assertIn("沪深300", html)
        self.assertIn("vela.global.min.js", html)
        self.assertIn("Vela", html)                 # 归属声明必须在页面上
        self.assertIn("1796918400000", html)        # 数据内联,不依赖接口
        self.assertIn("/api/bars", html)            # 联网入口
        self.assertIn("实时：关", html)              # 默认离线,显式开启

    def test_etf_panel_first_day_is_honest(self):
        from market import build_site
        snap = self._snapshot()
        snap["market"]["etf"] = {
            "available": True, "as_of": "2026-12-11", "has_prev": False, "prev_date": None,
            "inflow_yi": None, "total_scale_yi": 10361.0, "total_shares_yi": 3969.0,
            "amount_yi": 418.0,
            "rows": [{"secid": "1.510300", "code": "510300", "name": "沪深300ETF",
                      "price": 4.067, "pct": -0.64, "amount_yi": 44.5, "shares_yi": 594.5,
                      "scale_yi": 2418.0, "inflow_yi": None}],
        }
        html = build_site.panel_etf(snap)
        self.assertIn("首日快照", html)
        self.assertIn("需要两日份额", html)
        self.assertIn("成交额不等于净流入", html.replace("<b>", "").replace("</b>", ""))

    def test_etf_inflow_when_prev_exists(self):
        from market import build_site
        snap = self._snapshot()
        snap["market"]["etf"] = {
            "available": True, "as_of": "2026-12-11", "has_prev": True, "prev_date": "2026-12-10",
            "inflow_yi": 128.5, "total_scale_yi": 10361.0, "total_shares_yi": 3969.0,
            "amount_yi": 418.0,
            "rows": [{"secid": "1.510300", "code": "510300", "name": "沪深300ETF",
                      "price": 4.067, "pct": -0.64, "amount_yi": 44.5, "shares_yi": 594.5,
                      "scale_yi": 2418.0, "inflow_yi": 128.5}],
        }
        html = build_site.panel_etf(snap)
        self.assertIn("净申购", html)
        self.assertIn("2026-12-10", html)

    def test_watch_panel_conditions_formula(self):
        from market import build_site
        snap = self._snapshot()
        rows = build_site.watch_conditions(snap)
        self.assertEqual([(r["name"], r["window"]) for r in rows],
                         [("沪深300", 20), ("沪深300", 60)])
        ma20 = rows[0]
        self.assertAlmostEqual(ma20["gap_pct"], (4000 / 3989.75 - 1) * 100, places=6)
        self.assertEqual(ma20["side"], "下方")             # 3989.75 < 4000
        self.assertEqual(rows[1]["side"], "上方")           # 3989.75 > 3950
        html = build_site.panel_watch(snap)
        self.assertIn("沪深300", html)
        self.assertIn("4,000.00", html)
        self.assertIn("3,950.00", html)
        self.assertIn("+0.26%", html)
        self.assertIn("不预测方向", html)
        self.assertIn("未取得指数日线", html)                # 其余 4 个指数缺失要明说
        self.assertNotIn("按各自数据日列出", html)            # 数据日一致时不出现待核对横幅

    def test_watch_panel_missing_and_stale(self):
        from market import build_site
        snap = self._snapshot()
        snap["market"]["indices"][0]["as_of"] = "2026-12-10"
        html = build_site.panel_watch(snap)
        self.assertIn("按各自数据日列出", html)
        self.assertIn("2026-12-10", html)
        snap["market"]["indices"] = []
        html = build_site.panel_watch(snap)
        self.assertIn("指数均线数据缺失", html)

    def test_site_build_includes_watch_panel(self):
        import tempfile
        from pathlib import Path
        from market import build_site
        snap = self._snapshot()
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "market_20261211.json"
            src.write_text(json.dumps(snap, ensure_ascii=False), encoding="utf-8")
            files = build_site.build(src, Path(tmp) / "site")
            names = {f.name for f in files}
            self.assertIn("watch.html", names)
            self.assertIn("index.html", names)
            self.assertIn("about.html", names)
            index = (Path(tmp) / "site" / "index.html").read_text(encoding="utf-8")
            self.assertIn('href="watch.html"', index)
            self.assertIn('href="about.html"', index)
            self.assertIn("八个面板", index)

    def test_render_uses_explicit_source_labels(self):
        snap = self._snapshot()
        snap["data_sources"] = {"all_a": "eastmoney", "industry": "eastmoney"}
        html = build_html.render(snap)
        self.assertIn("逐票样本来自东方财富", html)
        self.assertIn("东方财富行业字段（逐票聚合）", html)
        self.assertNotIn("逐票样本来自新浪", html)

    def test_breadth_panel_handles_missing_score_and_labels(self):
        from market import build_site
        snap = self._snapshot()
        snap["regime"]["score"] = None
        snap["regime"]["label"] = {"name": "无法判定", "hint": ""}
        snap["market"]["breadth"]["adv_ratio"] = None
        snap["market"]["amount_ratio"] = None
        snap["data_sources"] = {"all_a": "sina", "industry": "sina"}
        html = build_site.panel_breadth(snap)
        self.assertIn("状态分 — · 无法判定", html)
        self.assertIn("上涨占比 —", html)
        self.assertIn("样本来自新浪", html)

    def test_valuation_panel_history_progress_and_ready_percentile(self):
        from market import build_site
        snap = self._snapshot()
        html = build_site.panel_valuation(snap)
        self.assertIn("样本不足（需 ≥240 个交易日，当前 1 天）", html)
        self.assertIn("1 / 240 天", html)
        self.assertNotIn('href="data/market_history.jsonl"', html)  # 旧快照没有历史块时不放死链
        self.assertNotIn('<svg class="spark"', build_site.panel_breadth(snap))  # 无历史块不画轨迹
        tail = [{"date": "2026-12-%02d" % (i % 28 + 1), "pe_median": 30 + i * 0.1,
                 "pb_median": 2 + i * 0.01, "erp": 1.5 + i * 0.01, "adv_ratio": 45 + i % 10,
                 "regime_score": 40 + i, "amount_yi": 15000 + i * 10, "amount_ratio": 0.9 + i * 0.01,
                 "margin_balance_yi": 22000 + i, "cn_10y": 1.5 + i * 0.001}
                for i in range(12)]
        snap["market_history"] = {
            "samples": 300, "need": 240, "remaining": 0, "ready": True,
            "percentiles": {
                "pe_median": {"available": True, "value": 72.5, "n": 300},
                "pb_median": {"available": True, "value": 55.0, "n": 300},
                "erp": {"available": True, "value": 68.0, "n": 300},
            },
            "tail": tail,
        }
        snap["history_samples"] = 300
        html = build_site.panel_valuation(snap)
        self.assertIn("72.5%", html)
        self.assertIn("300 / 240 天", html)
        self.assertIn('<svg class="spark"', html)
        self.assertIn('href="data/market_history.jsonl"', html)
        self.assertIn("估值分位与估值因子已启用", html)
        self.assertNotIn("样本不足（需", html)
        breadth_html = build_site.panel_breadth(snap)
        self.assertIn("近 12 个样本（共 300 天）", breadth_html)
        self.assertIn('<svg class="spark"', breadth_html)          # 状态分/上涨占比轨迹
        self.assertIn("状态分</div>", breadth_html)
        rates_html = build_site.panel_rates(snap)
        self.assertIn("两融余额（亿）", rates_html)
        self.assertIn('<svg class="spark"', rates_html)

    def test_site_build_publishes_open_data_and_meta(self):
        import tempfile
        from pathlib import Path
        from market import build_site
        snap = self._snapshot()
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "market_20261211.json"
            src.write_text(json.dumps(snap, ensure_ascii=False), encoding="utf-8")
            (Path(tmp) / "market_history.jsonl").write_text(
                '{"date":"2026-12-11"}\n{"date":"2026-12-12"}\n', encoding="utf-8")
            out = Path(tmp) / "site"
            files = build_site.build(src, out)
            names = {f.name for f in files}
            self.assertIn("market_snapshot.json", names)
            self.assertIn("market_history.jsonl", names)
            index = (out / "index.html").read_text(encoding="utf-8")
            self.assertIn('href="data/market_snapshot.json"', index)
            self.assertIn('href="data/market_history.jsonl"', index)
            self.assertIn("2 条", index)
            self.assertIn("开放数据", index)
            self.assertIn('name="description"', index)
            self.assertIn('property="og:title"', index)
            page = (out / "breadth.html").read_text(encoding="utf-8")
            self.assertIn('<meta name="description" content="市场状态与宽度：', page)
            self.assertTrue((out / "data" / "market_snapshot.json").is_file())
            self.assertEqual(
                (out / "data" / "market_history.jsonl").read_text(encoding="utf-8").count("\n"), 2)
            for extra in ("market_history.csv", "README.md", "schema.json",
                          "feed.xml", "sitemap.xml", "robots.txt"):
                self.assertIn(extra, names)
                self.assertTrue((out / ("data/" + extra) if extra in
                                 ("market_history.csv", "README.md", "schema.json")
                                 else out / extra).is_file())
            import hashlib
            digest = hashlib.sha256((out / "data" / "market_snapshot.json").read_bytes()).hexdigest()
            readme = (out / "data" / "README.md").read_text(encoding="utf-8")
            self.assertIn(digest, readme)
            self.assertIn("sha256", readme)
            csv_text = (out / "data" / "market_history.csv").read_text(encoding="utf-8-sig")
            self.assertIn("date,pe_median,pb_median", csv_text.splitlines()[0])
            self.assertIn("etf_shares_json", csv_text.splitlines()[0])
            self.assertEqual(len([ln for ln in csv_text.splitlines() if ln.strip()]), 3)
            schema = json.loads((out / "data" / "schema.json").read_text(encoding="utf-8"))
            self.assertIn("pe_median", schema["history_fields"])
            feed = (out / "feed.xml").read_text(encoding="utf-8")
            self.assertIn("<rss", feed)
            self.assertIn("2026-12-11", feed)
            sitemap = (out / "sitemap.xml").read_text(encoding="utf-8")
            self.assertIn("breadth.html", sitemap)
            self.assertIn("sitemaps.org/schemas/sitemap/0.9", sitemap)
            self.assertIn("Sitemap:", (out / "robots.txt").read_text(encoding="utf-8"))
            self.assertIn('href="data/market_history.csv"', index)
            self.assertIn('href="feed.xml"', index)
            self.assertIn("RSS 订阅", index)
            self.assertIn('rel="alternate" type="application/rss+xml"', page)
            self.assertIn('class="skip"', page)
            self.assertIn("@media print", page)

    def test_site_about_page_links_site_and_repo(self):
        import tempfile
        from pathlib import Path
        from market import build_site
        snap = self._snapshot()
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "market_20261211.json"
            src.write_text(json.dumps(snap, ensure_ascii=False), encoding="utf-8")
            out = Path(tmp) / "site"
            build_site.build(src, out)
            about = (out / "about.html").read_text(encoding="utf-8")
            self.assertIn("本站永久地址", about)
            self.assertIn("https://greatbeing.github.io/stockintel/", about)
            self.assertIn("https://github.com/Greatbeing/stockintel", about)
            self.assertIn("开放数据说明", about)
            self.assertIn("关于这个实验室", about)
            self.assertNotIn("<script", about)
            self.assertNotIn("@import", about)
            sitemap = (out / "sitemap.xml").read_text(encoding="utf-8")
            self.assertIn("about.html", sitemap)
            for name in ("breadth.html", "chart.html"):
                page = (out / name).read_text(encoding="utf-8")
                self.assertIn('href="about.html"', page)
                self.assertIn("关于这个实验室", page)          # 页脚入口
            index = (out / "index.html").read_text(encoding="utf-8")
            self.assertIn('class="masthead"', index)
            self.assertIn('class="index-list"', index)
            self.assertIn('class="files"', index)
            self.assertIn('class="breadth-strip"', index)

    def test_site_build_publishes_history_archive(self):
        import tempfile
        from pathlib import Path
        from market import build_site
        snap = self._snapshot()
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "market_20261211.json"
            src.write_text(json.dumps(snap, ensure_ascii=False), encoding="utf-8")
            (Path(tmp) / "market_history.jsonl").write_text(
                '{"date":"2026-12-11","regime_score":42,"adv_ratio":51.2,'
                '"pe_median":31.5,"pb_median":2.2,"erp":1.6,"amount_yi":17000,'
                '"margin_balance_yi":22000,"cn_10y":1.5,"etf":{"1.510300":594.5}}\n'
                '{"date":"2026-12-12","regime_score":46,"adv_ratio":55.0,'
                '"pe_median":31.6,"pb_median":2.2,"erp":1.5,"amount_yi":16800,'
                '"margin_balance_yi":22010,"cn_10y":1.5,"etf":{}}\n',
                encoding="utf-8")
            out = Path(tmp) / "site"
            names = {f.name for f in build_site.build(src, out)}
            self.assertIn("history.html", names)
            index = (out / "index.html").read_text(encoding="utf-8")
            self.assertIn('href="history.html"', index)
            history = (out / "history.html").read_text(encoding="utf-8")
            self.assertIn("历史档案", history)
            self.assertIn("全部样本的趋势", history)
            self.assertIn("2026-12-11", history)
            self.assertIn("2026-12-12", history)
            self.assertIn('class="pager"', history)
            self.assertIn('href="about.html"', history)          # 下一页接到关于
            self.assertIn('href="data/market_history.csv"', history)
            self.assertIn('href="https://greatbeing.github.io/stockintel/history.html"', history)
            self.assertIn('aria-current="page"', history)
            self.assertIn('href="rotation.html"',
                          (out / "breadth.html").read_text(encoding="utf-8"))  # 面板翻页
            self.assertIn('href="history.html"',
                          (out / "watch.html").read_text(encoding="utf-8"))    # 最后一页接历史
            sitemap = (out / "sitemap.xml").read_text(encoding="utf-8")
            self.assertIn("history.html", sitemap)
            self.assertIn('rel="canonical"', (out / "index.html").read_text(encoding="utf-8"))


class TestHistory(unittest.TestCase):
    def test_load_and_append_dedupes_by_date(self):
        import tempfile
        from pathlib import Path
        from market import history
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "market_history.jsonl"
            self.assertEqual(history.load_history(path), [])
            path.write_text(
                '{"date":"2026-12-12","pe_median":30}\nbad-line\n\n{"date":"2026-12-11","pe_median":31}\n',
                encoding="utf-8")
            rows = history.load_history(path)
            self.assertEqual([r["date"] for r in rows], ["2026-12-11", "2026-12-12"])
            history.append_history(path, {"date": "2026-12-12", "pe_median": 33})
            rows = history.load_history(path)
            self.assertEqual([r["date"] for r in rows], ["2026-12-11", "2026-12-12"])
            self.assertEqual(rows[-1]["pe_median"], 33)

    def test_build_record_extracts_raw_readings_and_etf(self):
        from market import history
        market = {
            "valuation": {"pe_median": 31.61, "pb_median": 2.29, "below_book_ratio": 10.5},
            "breadth": {"adv_ratio": 52.4, "amount_yi": 17247.2},
            "amount_ratio": 1.12,
            "limit": {"up": 60, "down": 5},
            "margin": {"available": False, "balance_yi": 22000.0},
            "yields": {"available": False, "curve": {"cn_10y": 1.5}},
            "erp": {"available": True, "value": 1.65},
            "etf": {"available": True, "rows": [
                {"secid": "1.510300", "shares_yi": 594.5}, {"secid": "0.159919"}]},
        }
        row = history.build_record("2026-12-16", market, {"score": 46.3})
        self.assertEqual(row["date"], "2026-12-16")
        self.assertEqual(row["pe_median"], 31.61)
        self.assertEqual(row["erp"], 1.65)
        self.assertIsNone(row["margin_balance_yi"])   # 缺失写 null，不补 0
        self.assertIsNone(row["cn_10y"])
        self.assertEqual(row["etf"], {"1.510300": 594.5})

    def test_percentile_for_requires_samples_and_excludes_same_date(self):
        from market import history
        hist = [{"date": "2026-12-01", "pe_median": 10.0},
                {"date": "2026-12-02", "pe_median": 20.0},
                {"date": "2026-12-16", "pe_median": 99.0}]       # 同一交易日旧记录应被排除
        short = history.percentile_for(hist, "pe_median", 30.0,
                                       trade_date="2026-12-16", min_samples=4)
        self.assertFalse(short["available"])
        self.assertEqual((short["n"], short["need"]), (3, 4))
        self.assertNotIn("value", short)
        full = history.percentile_for(hist, "pe_median", 30.0,
                                      trade_date="2026-12-16", min_samples=3)
        self.assertTrue(full["available"])
        self.assertEqual((full["n"], full["value"]), (3, 83.3))
        missing = history.percentile_for(hist, "pe_median", None,
                                         trade_date="2026-12-16", min_samples=3)
        self.assertFalse(missing["available"])
        self.assertEqual(missing["reason"], "当前值缺失")

    def test_snapshot_block_counts_distinct_days_and_caps_tail(self):
        from market import history
        hist = [{"date": "2026-12-%02d" % (i + 1), "pe_median": 20 + i} for i in range(30)]
        record = {"date": "2026-12-30", "pe_median": 99.0, "pb_median": 2.0, "erp": 1.0}
        block = history.snapshot_block(hist, record, trade_date="2026-12-30")
        self.assertEqual(block["samples"], 30)          # 同日期替换，不重复计数
        self.assertEqual(block["need"], config.MIN_PERCENTILE_SAMPLES)
        self.assertFalse(block["ready"])
        self.assertEqual(block["remaining"], config.MIN_PERCENTILE_SAMPLES - 30)
        self.assertEqual(block["tail"][-1]["date"], "2026-12-30")
        self.assertLessEqual(len(block["tail"]), history.TAIL_SIZE)
        self.assertNotIn("etf", block["tail"][-1])
        self.assertIn("margin_balance_yi", block["tail"][-1])   # 面板04轨迹依赖这两个字段
        self.assertIn("cn_10y", block["tail"][-1])
        self.assertFalse(block["percentiles"]["pe_median"]["available"])
        self.assertEqual(block["percentiles"]["pe_median"]["n"], 30)

    def test_snapshot_block_ready_after_240_days(self):
        from market import history
        hist = [{"date": "2025-%02d-%02d" % (1 + i // 28, 1 + i % 28), "pe_median": 20 + (i % 10)}
                for i in range(239)]
        record = {"date": "2026-12-16", "pe_median": 25.0, "pb_median": 2.0, "erp": 1.2}
        block = history.snapshot_block(hist, record, trade_date="2026-12-16")
        self.assertEqual(block["samples"], 240)
        self.assertTrue(block["ready"])
        self.assertEqual(block["remaining"], 0)
        self.assertTrue(block["percentiles"]["pe_median"]["available"])
        self.assertEqual(block["percentiles"]["pe_median"]["n"], 240)


class TestValuationFactor(unittest.TestCase):
    def test_previous_etf_skips_same_day_and_empty_rows(self):
        from market import collect
        hist = [
            {"date": "2026-12-14", "etf": {"1.510300": 590.0}},
            {"date": "2026-12-15", "etf": {}},
            {"date": "2026-12-16", "etf": {"1.510300": 600.0}},
        ]
        prev = collect._previous_etf(hist, "2026-12-16")
        self.assertEqual(prev["date"], "2026-12-14")
        self.assertIsNone(collect._previous_etf(
            [{"date": "2026-12-16", "etf": {"x": 1}}], "2026-12-16"))

    def test_snapshot_block_feeds_valuation_factor_after_threshold(self):
        from market import collect, history
        hist = [{"date": "2025-%02d-%02d" % (1 + i // 28, 1 + i % 28), "pe_median": 20 + (i % 10)}
                for i in range(239)]
        record = {"date": "2026-12-16", "pe_median": 25.0, "pb_median": 2.0, "erp": 1.2}
        block = history.snapshot_block(hist, record, trade_date="2026-12-16")
        factor = collect._valuation_factor(record["pe_median"], block["percentiles"]["pe_median"])
        self.assertTrue(factor["available"])
        self.assertEqual(factor["score"], block["percentiles"]["pe_median"]["value"])
        self.assertTrue(block["ready"])

    def test_missing_or_insufficient_does_not_fake_score(self):
        from market import collect
        self.assertEqual(collect._valuation_factor(None, {}), {})
        factor = collect._valuation_factor(31.6, {"available": False, "n": 5})
        self.assertFalse(factor["available"])
        self.assertNotIn("score", factor)
        self.assertIn("当前 5 天", factor["reason"])
        self.assertAlmostEqual(factor["weight"], config.REGIME_FACTORS["valuation"][0])

    def test_available_uses_pe_percentile_as_score(self):
        from market import collect
        factor = collect._valuation_factor(31.6, {"available": True, "n": 300, "value": 72.5})
        self.assertTrue(factor["available"])
        self.assertEqual(factor["score"], 72.5)
        self.assertIn("72.5 分位", factor["detail"])
        self.assertIn("300 个交易日", factor["detail"])


class TestBackfill(unittest.TestCase):
    def test_records_from_snapshots_preview_and_apply(self):
        import tempfile
        from pathlib import Path
        from market import backfill, history
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            snap = {
                "trade_date": "2026-12-11", "regime": {"score": 46.3},
                "market": {
                    "valuation": {"pe_median": 31.61, "pb_median": 2.29, "below_book_ratio": 10.2},
                    "breadth": {"adv_ratio": 52.4, "amount_yi": 17247.2},
                    "amount_ratio": 1.12, "limit": {"up": 60, "down": 5},
                    "erp": {"available": True, "value": 1.65},
                    "margin": {"available": True, "balance_yi": 22000.0},
                    "yields": {"available": True, "curve": {"cn_10y": 1.52}},
                    "etf": {"available": True, "rows": [{"secid": "1.510300", "shares_yi": 594.5}]},
                },
            }
            (root / "market_20261211.json").write_text(
                json.dumps(snap, ensure_ascii=False), encoding="utf-8")
            (root / "market_bad.json").write_text("{broken", encoding="utf-8")  # 坏快照应跳过
            rows = backfill.records_from_snapshots(root)
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["pe_median"], 31.61)
            self.assertEqual(rows[0]["etf"], {"1.510300": 594.5})
            hist_file = root / "market_history.jsonl"
            preview = backfill.backfill(root, hist_file, apply=False)
            self.assertEqual((preview["snapshots"], preview["before"], preview["after"]), (1, 0, 1))
            self.assertEqual(preview["added"], ["2026-12-11"])
            self.assertFalse(preview["applied"])
            self.assertFalse(hist_file.exists())                 # 预览绝不落盘
            applied = backfill.backfill(root, hist_file, apply=True)
            self.assertTrue(applied["applied"])
            self.assertEqual(len(history.load_history(hist_file)), 1)
            again = backfill.backfill(root, hist_file, apply=True)  # 同日重跑不重复
            self.assertEqual(again["after"], 1)
            self.assertEqual(again["added"], [])


if __name__ == "__main__":
    unittest.main()
