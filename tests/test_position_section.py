import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "src"))

from stockintel.core.config import load_config  # noqa: E402
from stockintel.core.schema import load_buy_signals, load_review, load_verify  # noqa: E402
from stockintel.report.markdown import build_report  # noqa: E402

EX = REPO / "examples"


def run(position=None):
    cfg = load_config(EX / "config.yaml")
    if position:
        cfg["inputs"]["position"] = position
    rows, pend = load_buy_signals(EX / "buy_signals_example.csv")
    return build_report(cfg, load_verify(EX / "verify_example.json", "2026-11-06"),
                        load_review(EX / "review_example.md"), rows, pend)[0]


class PositionSectionTest(unittest.TestCase):
    def test_absent(self):
        self.assertNotIn("持仓排雷", run())

    def test_rendered(self):
        r = run("position_example.json")
        self.assertIn("四之二、持仓排雷与行业位置", r)
        self.assertIn("股权质押比例 45.00%", r)
        self.assertIn("逆风", r)
        self.assertLess(r.index("四之二"), r.index("## 待核对"))
        self.assertIn("未覆盖类别：业绩预亏", r.split("口径差异与未覆盖项")[1])

    def test_missing_file(self):
        self.assertIn("数据不足，未生成", run("nope.json"))


if __name__ == "__main__":
    unittest.main()
