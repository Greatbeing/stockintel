import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "src"))

from stockintel.report.html import markdown_to_html  # noqa: E402


class HtmlTest(unittest.TestCase):
    def test_example_report_converts_self_contained(self):
        md = (REPO / "examples" / "report_example.md").read_text(encoding="utf-8")
        h = markdown_to_html(md)
        self.assertIn("<table>", h)
        self.assertIn("<h2>四、风险提示</h2>", h)
        self.assertNotIn("http://", h)
        self.assertNotIn("https://", h)
        self.assertNotIn("<script", h)

    def test_escapes_html(self):
        self.assertIn("&lt;b&gt;", markdown_to_html("<b>x</b>"))


if __name__ == "__main__":
    unittest.main()
