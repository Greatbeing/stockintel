# -*- coding: utf-8 -*-
"""market 质量回归:成本扣除、计数自洽、熔断、补抓、状态分检验、K 线标的一致性、缓存 TTL。全部离线。"""

from __future__ import annotations

import random
import unittest
from datetime import datetime
from unittest import mock

from market import backtest, chart_page, collect, config, serve, sources, validate


def _fail(name: str) -> sources.SourceError:
    exc = sources.SourceError(name + " 抓取失败")
    exc.record = sources.SourceRecord(name=name, url="u", ok=False, error="boom", attempts=3)
    return exc


class TestCostAccounting(unittest.TestCase):
    def test_hand_series_entry_and_exit_each_charged_once(self):
        eq, trades = backtest.equity_from_positions([100, 110, 121, 121, 110], [1, 1, 0, 0], 0.01, 1)
        self.assertEqual(trades, 2)
        expect = [1.0, 1.09, 1.09 * 1.1, 1.09 * 1.1 * 0.99, 1.09 * 1.1 * 0.99]
        for a, b in zip(eq, expect):
            self.assertAlmostEqual(a, b, places=12)

    def test_holding_is_not_charged_daily(self):
        eq, trades = backtest.equity_from_positions([100.0] * 6, [1] * 5, 0.01, 1)
        self.assertEqual(trades, 1)
        self.assertAlmostEqual(eq[-1], 0.99, places=12)

    def test_first_bar_entry_is_charged(self):
        closes = [float(i) for i in range(1, 200)]           # 单调上涨:第一根就满仓
        free = backtest.run_ma_strategy(closes, 5, 20, 0, 0, lag=0)
        paid = backtest.run_ma_strategy(closes, 5, 20, 50, 50, lag=0)
        self.assertEqual(free["stats"]["trades"], 1)
        self.assertEqual(free["stats"]["exposure"], 100.0)
        self.assertAlmostEqual(free["equity"][1] - paid["equity"][1], 0.01, places=12)

    def test_lag1_shifts_signal_by_one_bar(self):
        closes = [100 + ((i // 15) % 2) * 10 + i * 0.1 for i in range(200)]
        p0 = backtest.ma_positions(closes, 5, 20, start=30, lag=0)
        p1 = backtest.ma_positions(closes, 5, 20, start=30, lag=1)
        self.assertEqual(p1[1:], p0[:-1])
        self.assertNotEqual(p0, p1)

    def test_costs_only_reduce_and_trades_unchanged(self):
        closes = [100.0]
        for i in range(400):
            closes.append(closes[-1] * (1.004 if (i // 20) % 2 == 0 else 0.996))
        free = backtest.run_ma_strategy(closes, 10, 30, 0, 0)
        paid = backtest.run_ma_strategy(closes, 10, 30, 5, 2)
        self.assertGreater(free["stats"]["trades"], 2)
        self.assertEqual(free["stats"]["trades"], paid["stats"]["trades"])
        self.assertLess(paid["equity"][-1], free["equity"][-1])


class TestSourceAccounting(unittest.TestCase):
    def test_failed_fetch_enters_sources_and_warnings(self):
        s, w = [], []
        collect._record_failure(s, w, _fail("两融余额"), "两融失败")
        self.assertEqual(len(s), 1)
        self.assertFalse(s[0]["ok"])
        self.assertEqual(len(w), 1)

    def test_fetch_json_attaches_record_and_skips_final_sleep(self):
        with mock.patch("market.sources.urllib.request.urlopen", side_effect=OSError("refused")), \
                mock.patch("market.sources.time.sleep") as sleep:
            with self.assertRaises(sources.SourceError) as ctx:
                sources.fetch_json("http://x/", "本机", retries=3)
        backoff = [c.args[0] for c in sleep.call_args_list if c.args[0] >= 0.5]
        self.assertEqual(backoff, [0.8, 1.6])                 # 第 3 次失败后不再空等 3.2s
        rec = ctx.exception.record
        self.assertFalse(rec.ok)
        self.assertEqual(rec.attempts, 3)

    def test_etf_breaker_skips_after_consecutive_failures(self):
        calls = []

        def fetch_one(secid):
            calls.append(secid)
            raise _fail("ETF·" + secid)
        rows, recs, warns = collect.fetch_etfs(config.ETFS, fetch_one, 2, retry_delay=0)
        # 前 2 只失败触发熔断;每只恰好一条记录不变;补抓只探测 1 只(被跳过的首只)仍失败
        # 即收尾,不再逐只空等 -> 共 3 次调用、3 条失败告警(首轮 2 只+探测 1 只)+1 条熔断告警。
        self.assertEqual(len(calls), 3)
        self.assertEqual(rows, [])
        self.assertEqual(len(recs), len(config.ETFS))
        self.assertTrue(all(not r["ok"] for r in recs))
        self.assertEqual(len(warns), 4)
        self.assertTrue(any("熔断" in w for w in warns))

    def test_etf_success_resets_streak_and_retry_recovers(self):
        fail_once = {config.ETFS[i][0] for i in (0, 2, 4)}
        seen: set[str] = set()

        def fetch_one(secid):
            if secid in fail_once and secid not in seen:
                seen.add(secid)
                raise _fail("ETF·" + secid)
            return {"f43": 1000, "f84": 1e8}, sources.SourceRecord(
                name="ETF·" + secid, url="u", ok=True)
        rows, recs, warns = collect.fetch_etfs(config.ETFS, fetch_one, 2, retry_delay=0)
        # 成功交错重置连续失败计数,不触发熔断;补抓把 3 只首轮失败全部恢复 -> 无告警。
        self.assertEqual(len(rows), len(config.ETFS))
        self.assertEqual(sum(1 for r in recs if r["ok"]), len(config.ETFS))
        self.assertEqual(warns, [])
        self.assertFalse(any(r.get("error") == "熔断跳过" for r in recs))

    def test_etf_transient_outage_recovers_on_retry_pass(self):
        state = {"calls": 0}

        def fetch_one(secid):
            state["calls"] += 1
            if state["calls"] <= 2:      # 开头短时 502:前 2 只失败并触发熔断,其余被跳过
                raise _fail("ETF·" + secid)
            return {"f43": 1000, "f84": 1e8}, sources.SourceRecord(
                name="ETF·" + secid, url="u", ok=True)
        rows, recs, warns = collect.fetch_etfs(config.ETFS, fetch_one, 2, retry_delay=0)
        # 探测(首只被跳过的 ETF)成功后继续补抓全部被跳过者 -> 10 只齐全、无残留告警。
        self.assertEqual(len(rows), len(config.ETFS))
        self.assertEqual([r[0] for r in rows], [s for s, _ in config.ETFS])  # 保持池顺序
        self.assertEqual(warns, [])
        self.assertEqual(sum(1 for r in recs if r["ok"]), len(config.ETFS))

    def test_em_missing_page_is_refetched_and_counted_once(self):
        state = {"p2": 0}

        def fake(url, name, timeout=20, retries=3, parse=None):
            rec = sources.SourceRecord(name=name, url=url, ok=True, attempts=1)
            if "pn=1&" in url:
                return {"data": {"total": 300, "diff": [{"f12": str(i)} for i in range(100)]}}, rec
            if "pn=2&" in url:
                state["p2"] += 1
                if state["p2"] == 1:
                    raise _fail(name)
            return {"data": {"diff": [{"f12": "x"}] * 100}}, rec
        with mock.patch.object(sources, "fetch_json", fake), mock.patch("market.sources.time.sleep"):
            rows, recs = sources.fetch_all_a_em(workers=1)
        self.assertEqual(len(rows), 300)
        self.assertEqual(len(recs), 3)
        self.assertTrue(all(r.ok for r in recs))
        self.assertIn("补抓", recs[1].name)


class TestRegimeValidation(unittest.TestCase):
    def test_spearman_basic(self):
        self.assertAlmostEqual(validate.spearman([1, 2, 3, 4], [10, 20, 30, 40]), 1.0)
        self.assertAlmostEqual(validate.spearman([1, 2, 3, 4], [4, 3, 2, 1]), -1.0)

    def test_rank_ties(self):
        self.assertEqual(validate.rank([5, 1, 5]), [2.5, 1.0, 2.5])

    def test_short_series_unavailable(self):
        bars = [{"close": 100 + i, "volume": 1} for i in range(50)]
        self.assertFalse(validate.validate_regime_proxy(bars)["available"])

    def test_proxy_matches_collect_formula(self):
        bars = [{"close": 100.0, "volume": 100.0} for _ in range(60)] + [{"close": 120.0, "volume": 150.0}]
        self.assertAlmostEqual(validate.proxy_scores(bars)[-1], 100.0)

    def test_report_is_deterministic(self):
        rng = random.Random(7)
        c, bars = 100.0, []
        for i in range(600):
            c *= 1 + rng.gauss(0, 0.01)
            bars.append({"date": "d%d" % i, "close": c, "volume": 1e8 * (1 + rng.random())})
        a = validate.validate_regime_proxy(bars)
        self.assertTrue(a["available"])
        self.assertEqual(a, validate.validate_regime_proxy(bars))
        self.assertEqual(sum(x["n"] for x in a["buckets"]), a["n"])
        self.assertIn("verdict", a)


class TestChartAndApi(unittest.TestCase):
    def test_whitelist_matches_chart_symbols(self):
        self.assertEqual(serve.ALLOWED_SYMBOLS, set(config.CHART_SYMBOLS))
        self.assertTrue(set(config.CHART_EMBED) <= set(config.CHART_SYMBOLS))

    def test_chart_page_lists_every_api_symbol(self):
        snap = {"trade_date": "2026-12-11", "generated_at": "x", "charts": {"sh000300": {
            "name": "沪深300", "bars": [{"time": 1796918400000, "open": 1.0, "high": 2.0,
                                         "low": 0.5, "close": 1.5, "volume": 10.0}]}}}
        html = chart_page.render(snap)
        for code in config.CHART_SYMBOLS:
            self.assertIn('data-symbol="%s"' % code, html)
        self.assertIn("·联网", html)
        self.assertIn("vela-names", html)

    def test_bars_ttl_matches_period(self):
        open_, closed = datetime(2026, 12, 11, 10, 0), datetime(2026, 12, 12, 10, 0)
        self.assertLess(serve.bars_ttl(15, open_), serve.bars_ttl(240, open_))
        self.assertLess(serve.bars_ttl(240, open_), serve.bars_ttl(240, closed))
        self.assertLessEqual(serve.bars_ttl(5, open_), 15)

    def test_cache_with_failed_pages_is_not_reused(self):
        good = {"rows": [{}], "sources": [{"name": "全A·东财第1页", "ok": True}]}
        bad = {"rows": [{}] * 5635,
               "sources": [{"name": "全A·东财第33页", "ok": False}]}
        self.assertTrue(collect._cache_usable(good))
        self.assertFalse(collect._cache_usable(bad))
        self.assertFalse(collect._cache_usable({"rows": [], "sources": []}))
        self.assertFalse(collect._cache_usable({"rows": [{}], "sources": []}))


if __name__ == "__main__":
    unittest.main()
