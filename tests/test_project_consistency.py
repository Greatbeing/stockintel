#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""项目一致性与口径守护：demo 数据、面板文案、文档命令、来源标签。

运行：python -m unittest discover -s tests -v
"""
import re
import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "src"))

from market import build_html, build_site, config  # noqa: E402
from stockintel import demo  # noqa: E402
from stockintel.core.paths import workspace_root  # noqa: E402

EXAMPLES = REPO_ROOT / "examples"
DOCS = REPO_ROOT / "docs"

# 市场实验室文案只描述状态与阈值，不出现交易/仓位/概率式措辞
ADVICE_WORDS = (
    "建议", "仓位", "抄底", "逃顶", "加仓", "减仓", "买入", "卖出",
    "目标价", "进攻", "防守", "配置价值", "稳赚", "必涨", "必跌", "概率",
)


def _norm(text: str) -> str:
    return text.replace("\r\n", "\n")


class DemoDataTest(unittest.TestCase):
    def test_demo_data_matches_examples(self):
        self.assertEqual(len(demo.DEMO_FILES), 6)
        for name in demo.DEMO_FILES:
            with self.subTest(name=name):
                shipped = REPO_ROOT / "src" / "stockintel" / "demo_data" / name
                self.assertTrue(shipped.is_file(), name)
                self.assertEqual(
                    _norm(shipped.read_text(encoding="utf-8")),
                    _norm((EXAMPLES / name).read_text(encoding="utf-8")),
                )
                self.assertEqual(
                    _norm(demo.read_demo_file(name)),
                    _norm((EXAMPLES / name).read_text(encoding="utf-8")),
                )

    def test_demo_rejects_unknown_file(self):
        with self.assertRaises(KeyError):
            demo.read_demo_file("../config.yaml")

    def test_workspace_root_is_repo_in_source_checkout(self):
        self.assertEqual(workspace_root().resolve(), REPO_ROOT.resolve())


class SiteCopyTest(unittest.TestCase):
    def test_eight_panels_registered_and_documented(self):
        ids = [p["id"] for p in build_site.PANELS]
        self.assertEqual(ids, ["breadth", "rotation", "valuation", "rates",
                               "cross", "backtest", "etf", "watch"])
        self.assertEqual([p["no"] for p in build_site.PANELS],
                         ["01", "02", "03", "04", "05", "06", "07", "08"])
        readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
        market_doc = (DOCS / "MARKET.md").read_text(encoding="utf-8")
        self.assertIn("八个面板", readme)
        self.assertIn("八个面板", market_doc)
        for panel in build_site.PANELS:
            with self.subTest(panel=panel["id"]):
                self.assertIn(panel["title"], readme)
                self.assertIn(panel["title"], market_doc)

    def test_factor_framework_matches_config(self):
        weights = {name: w for name, (w, _desc) in config.REGIME_FACTORS.items()}
        self.assertEqual(set(weights), {"breadth", "volume", "trend", "valuation", "sentiment"})
        self.assertAlmostEqual(sum(weights.values()), 1.0, places=9)
        framework = build_site.PANELS[0]["framework"]
        for name, title in build_site._FACTOR_NAMES.items():
            self.assertIn("%s %d%%" % (title, round(weights[name] * 100)), framework)
        self.assertIn("5 因子", framework)

    def test_regime_bands_are_descriptive(self):
        names = [band[2] for band in config.REGIME_BANDS]
        self.assertEqual(names, ["低位", "偏低", "中性", "偏高", "高位"])
        self.assertEqual(config.REGIME_BANDS[0][0], 0)
        self.assertGreaterEqual(config.REGIME_BANDS[-1][1], 100)
        self.assertIn("不构成", config.DISCLAIMER)

    def test_site_copy_has_no_advice_wording(self):
        texts = []
        for panel in build_site.PANELS:
            texts.extend([panel["sub"], panel["framework"]])
        for _name, (weight, desc) in config.REGIME_FACTORS.items():
            texts.append(desc)
        for band in config.REGIME_BANDS:
            texts.extend([band[2], band[3]])
        for text in texts:
            for word in ADVICE_WORDS:
                self.assertNotIn(word, text, "禁用措辞 %r 出现在 %r" % (word, text))

    def test_removed_advice_copy_absent_from_site_sources(self):
        source = "".join(
            (REPO_ROOT / "market" / name).read_text(encoding="utf-8")
            for name in ("build_site.py", "build_html.py", "config.py")
        )
        for phrase in ("深度防御", "优先控制回撤", "降低仓位", "资金迁到哪", "资金在买什么",
                       "先保命", "该进攻还是防守", "贵不贵", "越低越安全", "判断策略是否只是运气"):
            self.assertNotIn(phrase, source)


class SourceLabelTest(unittest.TestCase):
    def test_all_a_label_prefers_explicit_then_infers(self):
        self.assertEqual(build_html.all_a_source_label({"data_sources": {"all_a": "sina"}}), "新浪")
        self.assertEqual(build_html.all_a_source_label({"data_sources": {"all_a": "eastmoney"}}), "东方财富")
        self.assertEqual(build_html.all_a_source_label({"sources": [{"name": "全A·东财首页"}]}), "东方财富")
        self.assertEqual(build_html.all_a_source_label({"sources": [{"name": "全A·新浪第1页"}]}), "新浪")
        self.assertEqual(build_html.all_a_source_label({}), "公开行情接口")
        snap = {
            "data_sources": {"all_a": "sina"},
            "sources": [{"name": "全A·东财首页", "ok": True}],
        }
        self.assertEqual(build_html.all_a_source_label(snap), "新浪")

    def test_industry_label_prefers_explicit_then_infers(self):
        self.assertEqual(build_html.industry_source_label({"data_sources": {"industry": "sina"}}), "新浪行业板块")
        self.assertEqual(build_html.industry_source_label({"data_sources": {"industry": "eastmoney"}}),
                         "东方财富行业字段（逐票聚合）")
        self.assertEqual(build_html.industry_source_label({"sources": [{"name": "行业板块·新浪", "ok": True}]}),
                         "新浪行业板块")
        self.assertEqual(build_html.industry_source_label({"sources": [{"name": "全A·东财首页"}]}),
                         "东方财富行业字段（逐票聚合）")
        self.assertEqual(build_html.industry_source_label({}), "公开行情接口")
        snap = {
            "data_sources": {"industry": "eastmoney"},
            "sources": [{"name": "行业板块·新浪", "ok": True}],
        }
        self.assertEqual(build_html.industry_source_label(snap), "东方财富行业字段（逐票聚合）")


class DocsConsistencyTest(unittest.TestCase):
    def test_readme_links_exist(self):
        readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
        links = re.findall(r"\]\(([^)#]+\.md)\)", readme)
        self.assertTrue(links)
        for rel in links:
            self.assertTrue((REPO_ROOT / rel).is_file(), rel)

    def test_commands_and_paths_documented(self):
        readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
        self.assertIn("stockintel --version", readme)
        self.assertIn("stockintel demo", readme)
        self.assertIn("data/facts/market_YYYYMMDD.json", readme)

        arch = (DOCS / "ARCHITECTURE.md").read_text(encoding="utf-8")
        self.assertIn("data/facts/market_YYYYMMDD.json", arch)
        self.assertIn("stockintel demo", arch)
        self.assertIn("workspace_root()", arch)

        cfg_example = (REPO_ROOT / "config.example.yaml").read_text(encoding="utf-8")
        self.assertIn("data/facts/market_", cfg_example)
        self.assertIn("data/facts/position_", cfg_example)
        self.assertIn("data/facts/watch_", cfg_example)

        free = (DOCS / "FREE.md").read_text(encoding="utf-8")
        self.assertIn("stockintel review", free)
        self.assertIn("stockintel build", free)
        self.assertIn("stockintel demo", free)

        trouble = (DOCS / "TROUBLESHOOTING.md").read_text(encoding="utf-8")
        self.assertIn("stockintel review", trouble)
        self.assertIn("stockintel build", trouble)
        self.assertIn("stockintel demo", trouble)

    def test_historical_assessment_marked_as_snapshot(self):
        text = (DOCS / "MARKET_ASSESSMENT.md").read_text(encoding="utf-8")
        self.assertIn("历史快照说明", text)
        self.assertIn("8 个面板", text)

    def test_market_doc_states_current_panels_and_disclaimer(self):
        doc = (DOCS / "MARKET.md").read_text(encoding="utf-8")
        self.assertIn("低位 / 偏低 / 中性 / 偏高 / 高位", doc)
        self.assertIn("data/facts/market_YYYYMMDD.json", doc)
        self.assertNotIn("配置盘的钱从申赎进", doc)

    def test_history_persistence_documented_and_wired_in_workflow(self):
        market_doc = (DOCS / "MARKET.md").read_text(encoding="utf-8")
        method = (DOCS / "METHODOLOGY.md").read_text(encoding="utf-8")
        readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
        for text in (market_doc, method, readme):
            self.assertIn("market-history", text)
        self.assertIn("market_history.jsonl", market_doc)
        self.assertIn("240 个交易日后启用", method)
        self.assertIn("market/history.py", (DOCS / "ARCHITECTURE.md").read_text(encoding="utf-8"))

        workflow = (REPO_ROOT / ".github" / "workflows" / "pages.yml").read_text(encoding="utf-8")
        self.assertIn("contents: write", workflow)
        self.assertIn("market-history", workflow)
        self.assertIn("Restore market history", workflow)
        self.assertIn("Persist market history", workflow)
        self.assertIn("continue-on-error: true", workflow)
        self.assertIn("test -f _site/data/market_snapshot.json", workflow)
        self.assertIn("test -f _site/data/market_history.jsonl", workflow)
        self.assertIn("test -f _site/data/market_history.csv", workflow)
        self.assertIn("test -f _site/history.html", workflow)
        self.assertIn("test -f _site/about.html", workflow)
        self.assertIn("test -f _site/feed.xml", workflow)
        self.assertIn('cron: "37 12 * * 1-5"', workflow)      # 第三个兜底时段(北京 20:37)
        self.assertIn("feed.xml", market_doc)
        self.assertIn("market_history.csv", market_doc)
        self.assertIn("market/backfill.py", market_doc)
        self.assertIn("market/backfill.py", (DOCS / "ARCHITECTURE.md").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
