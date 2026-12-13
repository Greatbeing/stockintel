#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""「零、市场环境」一节：有 inputs.market 才渲染；时点不一致进待核对；缺文件降级。"""
import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "src"))

from stockintel.core.config import load_config  # noqa: E402
from stockintel.core.schema import load_buy_signals, load_review, load_verify  # noqa: E402
from stockintel.report.markdown import build_report  # noqa: E402

EX = REPO / "examples"


def run(market=None):
    cfg = load_config(EX / "config.yaml")
    if market is not None:
        cfg["inputs"]["market"] = market
    rows, pend = load_buy_signals(EX / "buy_signals_example.csv")
    return build_report(cfg, load_verify(EX / "verify_example.json", "2026-11-06"),
                        load_review(EX / "review_example.md"), rows, pend)[0]


class MarketSectionTest(unittest.TestCase):
    def test_absent_config_no_section(self):
        self.assertNotIn("零、市场环境", run())

    def test_section_rendered_before_overview(self):
        r = run("market_example.json")
        self.assertIn("零、市场环境", r)
        self.assertLess(r.index("零、市场环境"), r.index("一、今日概览"))
        self.assertIn("不是概率", r)
        self.assertIn("防守", r)

    def test_stale_bond_date_audited(self):
        r = run("market_example.json")
        audit = r.split("口径差异与未覆盖项")[1]
        self.assertIn("bond10y", audit)
        self.assertIn("2026-11-03", audit)

    def test_missing_file_degrades(self):
        r = run("no_such_market.json")
        self.assertIn("数据不足，未生成", r)


if __name__ == "__main__":
    unittest.main(verbosity=2)
