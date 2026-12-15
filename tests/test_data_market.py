#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""数据层 market：两融余额 = 融资余额 + 融券余额（亿元），自带历史不被本地快照覆盖。"""
import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "src"))

from stockintel.data import history, market  # noqa: E402


class FakeFrame(dict):
    pass


class FakeAk:
    def stock_margin_account_info(self):
        return FakeFrame({
            "日期": ["2026-12-11", "2026-12-10", "2026-12-09"],
            "融资余额": [22000.0, 21900.0, None],
            "融券余额": [300.0, 290.0, 10.0],
        })


class TestFetchMargin(unittest.TestCase):
    def test_sums_fin_and_loan_skips_missing_sorts_asc(self):
        rows = market.fetch_margin(FakeAk())
        self.assertEqual(rows, [("2026-12-10", 22190.0), ("2026-12-11", 22300.0)])


class TestCollectMargin(unittest.TestCase):
    def setUp(self):
        self._orig = (market.akshare, market.cached, market.fetch_median_pe,
                      market.fetch_bond10y, market.fetch_breadth)

    def tearDown(self):
        (market.akshare, market.cached, market.fetch_median_pe,
         market.fetch_bond10y, market.fetch_breadth) = self._orig

    def test_collect_keeps_margin_history(self):
        market.akshare = lambda: FakeAk()
        market.cached = lambda key, fn, ttl_hours=12, cache_dir=None: fn()
        market.fetch_median_pe = lambda ak: []
        market.fetch_bond10y = lambda ak: []
        market.fetch_breadth = lambda ak: {"up_ratio": 33.3, "turnover": 9000.0, "n": 3}
        facts = market.collect("20261211")
        self.assertEqual(facts["margin"]["value"], 22300.0)
        self.assertEqual(facts["margin"]["data_date"], "2026-12-11")
        self.assertEqual(facts["margin"]["history"], [22190.0, 22300.0])
        self.assertEqual(facts["errors"], [])
        # 只有快照字段进入本地累积，margin 由源自带历史
        self.assertNotIn("margin", history.FIELDS)


if __name__ == "__main__":
    unittest.main(verbosity=2)
