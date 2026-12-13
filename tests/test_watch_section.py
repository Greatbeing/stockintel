import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "src"))

from stockintel.core.config import load_config  # noqa: E402
from stockintel.core.schema import load_buy_signals, load_review, load_verify  # noqa: E402
from stockintel.report.markdown import build_report  # noqa: E402

EX = REPO / "examples"


def run(w=None):
    cfg = load_config(EX / "config.yaml")
    if w:
        cfg["inputs"]["watch"] = w
    rows, pend = load_buy_signals(EX / "buy_signals_example.csv")
    return build_report(cfg, load_verify(EX / "verify_example.json", "2026-11-06"),
                        load_review(EX / "review_example.md"), rows, pend)[0]


class WatchSectionTest(unittest.TestCase):
    def test_absent(self):
        self.assertNotIn("明日观察", run())

    def test_rendered(self):
        r = run("watch_example.json")
        self.assertIn("五、明日观察", r)
        self.assertIn("沪深300 20日均线 99.50", r)
        self.assertIn("不是预测", r)
        self.assertLess(r.index("五、明日观察"), r.index("## 待核对"))

    def test_missing(self):
        self.assertIn("数据不足，未生成", run("nope.json"))


if __name__ == "__main__":
    unittest.main()
