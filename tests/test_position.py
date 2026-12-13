import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from stockintel.analysis import position as pos  # noqa: E402

D = "2026-11-06"
FACTS = {
    "st": {"codes": ["600002"], "data_date": D, "source": "syn"},
    "pledge": {"ratio": {"600001": 45.0, "600003": 10.0}, "data_date": D, "source": "syn"},
    "unlock": {"events": {"600003": [{"date": "2026-11-20", "ratio_pct": 5.0},
                                      {"date": "2027-03-01", "ratio_pct": 9.0}]},
               "data_date": D, "source": "syn"},
    "industry": {"map": {"600001": "银行", "600002": "传媒", "600003": "电子"},
                 "perf": {"银行": {"d20": 1.0}, "电子": {"d20": -7.5}, "传媒": {"d20": -18.6}},
                 "data_date": D, "source": "syn"},
}
CODES = ["600001", "600002", "600003"]


class RedflagTest(unittest.TestCase):
    def test_hits_with_provenance(self):
        hits, uncovered = pos.redflags(CODES, FACTS, D)
        self.assertEqual([h["cat"] for h in hits["600001"]], ["pledge"])
        self.assertEqual([h["cat"] for h in hits["600002"]], ["st"])
        self.assertEqual(len(hits["600003"]), 1)  # 远期解禁不计
        self.assertEqual(hits["600001"][0]["data_date"], D)
        self.assertEqual(uncovered, ["forecast"])

    def test_unknown_unlock_ratio_still_flagged(self):
        f = {"unlock": {"events": {"600001": [{"date": "2026-11-10", "ratio_pct": None}]},
                        "data_date": D, "source": "syn"}}
        hits, _u = pos.redflags(["600001"], f, D)
        self.assertIn("占比未知", hits["600001"][0]["text"])

    def test_stale_category_is_uncovered(self):
        f = {"pledge": {"ratio": {"600001": 80.0}, "data_date": "2024-09-06", "source": "syn"}}
        hits, uncovered = pos.redflags(["600001"], f, D)
        self.assertEqual(hits["600001"], [])
        self.assertIn("pledge", uncovered)

    def test_missing_category_is_uncovered_not_safe(self):
        _h, uncovered = pos.redflags(CODES, {}, D)
        self.assertEqual(uncovered, list(pos.CATEGORIES))


class IndustryTest(unittest.TestCase):
    def test_wind(self):
        r = pos.industry_position(CODES, FACTS)
        self.assertEqual(r["600001"]["wind"], "顺风")
        self.assertEqual(r["600003"]["wind"], "中性")
        self.assertEqual(r["600002"]["wind"], "逆风")
        self.assertEqual(r["600002"]["rank20"], 3)

    def test_no_data(self):
        self.assertEqual(pos.industry_position(CODES, {}), {})


if __name__ == "__main__":
    unittest.main()
