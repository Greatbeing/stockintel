import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from stockintel.data import history  # noqa: E402


class HistoryTest(unittest.TestCase):
    def test_append_dedup_and_merge(self):
        with tempfile.TemporaryDirectory() as t:
            p = Path(t) / "h.jsonl"
            history.append({"date": "2026-12-10", "turnover": 1.0}, p)
            history.append({"date": "2026-12-11", "turnover": 2.0}, p)
            rows = history.append({"date": "2026-12-11", "turnover": 3.0}, p)
            self.assertEqual([r["turnover"] for r in rows], [1.0, 3.0])
            facts = {"turnover": {"value": 3.0, "history": []}}
            history.merge_into(facts, rows, "2026-12-11")
            self.assertEqual(facts["turnover"]["history"], [1.0])

    def test_merge_does_not_replace_source_history(self):
        facts = {"turnover": {"value": 5.0, "history": []},
                 "margin": {"value": 3.0, "history": [1.0, 2.0, 3.0], "data_date": "2026-12-11"}}
        rows = [{"date": "2026-12-10", "turnover": 4.0, "margin": 1.0}]
        history.merge_into(facts, rows, "2026-12-11")
        self.assertEqual(facts["turnover"]["history"], [4.0])
        self.assertEqual(facts["margin"]["history"], [1.0, 2.0, 3.0])


if __name__ == "__main__":
    unittest.main()
