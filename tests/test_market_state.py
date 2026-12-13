#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""市场环境分位打分、ERP、时点核对：纯计算，不联网。"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from stockintel.analysis import market_state as ms  # noqa: E402
from stockintel.core.audit import Audit  # noqa: E402
from stockintel.core.metrics import erp, percentile_rank  # noqa: E402

D = "2026-12-11"


def item(value, hist=None, date=D):
    return {"value": value, "history": hist if hist is not None else list(range(100)), "data_date": date}


class PercentileTest(unittest.TestCase):
    def test_bounds(self):
        self.assertEqual(percentile_rank([1, 2, 3, 4], 0), 0.0)
        self.assertEqual(percentile_rank([1, 2, 3, 4], 5), 100.0)

    def test_ties_half(self):
        self.assertEqual(percentile_rank([1, 2, 2, 3], 2), 50.0)

    def test_empty(self):
        self.assertIsNone(percentile_rank([], 1))


class ErpTest(unittest.TestCase):
    def test_formula(self):
        # 1/31.8 - 1.558% ≈ 1.59%（与 QT 页面口径可对照）
        self.assertAlmostEqual(erp(31.8, 1.558), 100 / 31.8 - 1.558, places=9)
        self.assertAlmostEqual(round(erp(31.8, 1.558), 2), 1.59)

    def test_invalid(self):
        self.assertIsNone(erp(0, 1.5))
        self.assertIsNone(erp(-5, 1.5))
        self.assertIsNone(erp(30, None))


class ScoreTest(unittest.TestCase):
    def facts(self, **over):
        f = {"data_date": D, "turnover": item(3), "up_ratio": item(19), "above_ma20": item(20),
             "median_pe": item(28), "margin": item(10), "bond10y": {"value": 1.558, "data_date": D}}
        f.update(over)
        return f

    def test_cold_market_is_defensive(self):
        r = ms.score_market(self.facts())
        self.assertEqual(r["dims"]["heat"]["label"], "冰点")
        self.assertEqual(r["regime"], "防守")
        self.assertEqual(r["coverage"], "3/3")

    def test_missing_dimension_degrades_not_fails(self):
        r = ms.score_market(self.facts(margin=None))
        self.assertIsNone(r["dims"]["leverage"]["score"])
        self.assertEqual(r["dims"]["leverage"]["label"], "数据不足")
        self.assertEqual(r["coverage"], "2/3")

    def test_short_history_flagged(self):
        r = ms.score_market(self.facts(turnover=item(5, hist=[1, 2, 3])))
        self.assertIsNone(r["dims"]["heat"]["score"])
        self.assertTrue(r["dims"]["heat"]["reasons"])

    def test_hot_market(self):
        r = ms.score_market(self.facts(turnover=item(95), up_ratio=item(90), above_ma20=item(85), margin=item(90)))
        self.assertEqual(r["regime"], "进攻")


class DateCheckTest(unittest.TestCase):
    def test_stale_field_goes_to_audit(self):
        a = Audit()
        f = {"turnover": item(3), "bond10y": {"value": 1.5, "data_date": "2026-12-03"}}
        ms.date_checks(f, D, a)
        self.assertEqual(len(a.issues), 1)
        self.assertIn("2026-12-03", a.issues[0])
        self.assertEqual(len(a.checks), 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
