import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from stockintel.analysis import watch  # noqa: E402


def rows(closes):
    return [("2026-10-%02d" % (i + 1) if i < 31 else "2026-11-01", c) for i, c in enumerate(closes)]


class WatchTest(unittest.TestCase):
    def test_ma20_gap_and_side(self):
        closes = [100.0] * 19 + [90.0]
        c = watch.conditions({"沪深300": rows(closes)}, windows=(20,))[0]
        self.assertAlmostEqual(c["ma"], 99.5)
        self.assertAlmostEqual(c["gap_pct"], (99.5 / 90 - 1) * 100)
        self.assertEqual(c["side"], "下方")
        self.assertIn("20日均线 99.50", watch.describe(c))

    def test_short_history_skipped(self):
        self.assertEqual(watch.conditions({"x": rows([1.0] * 10)}), [])


if __name__ == "__main__":
    unittest.main()
