#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""CLI 与开箱示例测试：--version / doctor / build / demo / 参数校验 / 默认输出路径。

全程离线、不调用模型；运行：python -m unittest discover -s tests -v
"""
import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "src"))

from stockintel import __version__, cli, demo  # noqa: E402

EXAMPLES = REPO_ROOT / "examples"


def run_cli(argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        rc = cli.main(argv)
    return rc, out.getvalue(), err.getvalue()


class VersionAndDoctorTest(unittest.TestCase):
    def test_version_flag(self):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf), self.assertRaises(SystemExit) as cm:
            cli.main(["--version"])
        self.assertEqual(cm.exception.code, 0)
        self.assertEqual(buf.getvalue().strip(), "stockintel %s" % __version__)

    def test_doctor_reports_environment(self):
        rc, out, err = run_cli(["doctor"])
        self.assertEqual(rc, 0, err)
        self.assertIn("stockintel %s" % __version__, out)
        self.assertIn("python ", out)
        self.assertIn("workspace ", out)
        self.assertIn(str(REPO_ROOT).replace("\\", "/"), out.replace("\\", "/"))
        self.assertIn("akshare", out)
        self.assertIn("opencode", out)


class DemoTest(unittest.TestCase):
    def test_demo_generates_report_and_html(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "demo"
            rc, out, err = run_cli(["demo", "--dir", str(target)])
            self.assertEqual(rc, 0, out + err)
            for name in demo.DEMO_FILES:
                self.assertTrue((target / name).is_file(), name)
            cfg_text = (target / "config.yaml").read_text(encoding="utf-8")
            self.assertIn("market: market_example.json", cfg_text)
            self.assertIn("position: position_example.json", cfg_text)
            self.assertIn("watch: watch_example.json", cfg_text)
            md = (target / ".build" / "report.md").read_text(encoding="utf-8")
            html = (target / ".build" / "report.html").read_text(encoding="utf-8")
            self.assertIn("# 智能股票分析日报 20261106", md)
            for heading in ("## 零、市场环境", "## 一、今日概览", "## 二、持仓复盘",
                            "## 三、明日待执行", "## 四、风险提示",
                            "## 四之二、持仓排雷与行业位置", "## 五、明日观察", "## 待核对"):
                self.assertIn(heading, md)
            self.assertIn("<html", html)
            self.assertIn("智能股票分析日报 20261106", html)
            # 日志落在 demo 目录内，而不是仓库 logs/
            self.assertTrue((target / "logs" / "build.log").is_file())

    def test_demo_default_dir_is_cwd(self):
        old = os.getcwd()
        with tempfile.TemporaryDirectory() as tmp:
            os.chdir(tmp)
            try:
                rc, out, err = run_cli(["demo"])
            finally:
                os.chdir(old)
            self.assertEqual(rc, 0, out + err)
            target = Path(tmp) / "stockintel-demo"
            self.assertTrue((target / ".build" / "report.md").is_file())
            self.assertTrue((target / ".build" / "report.html").is_file())

    def test_demo_refuses_non_empty_dir_and_force_overwrites(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "demo"
            target.mkdir()
            (target / "keep.txt").write_text("keep", encoding="utf-8")
            (target / "verify_example.json").write_text("stale", encoding="utf-8")
            rc, _out, err = run_cli(["demo", "--dir", str(target)])
            self.assertEqual(rc, 1)
            self.assertIn("DEMO STOPPED", err)
            self.assertEqual((target / "verify_example.json").read_text(encoding="utf-8"), "stale")
            self.assertEqual((target / "keep.txt").read_text(encoding="utf-8"), "keep")

            rc, out, err = run_cli(["demo", "--dir", str(target), "--force"])
            self.assertEqual(rc, 0, out + err)
            self.assertNotEqual((target / "verify_example.json").read_text(encoding="utf-8"), "stale")
            self.assertEqual((target / "keep.txt").read_text(encoding="utf-8"), "keep")
            self.assertTrue((target / ".build" / "report.md").is_file())


class BuildAndArgValidationTest(unittest.TestCase):
    def test_build_examples_with_html(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            shutil.copytree(EXAMPLES, work / "examples",
                            ignore=shutil.ignore_patterns(".build", "logs"))
            out = work / "out" / "report.md"
            old = os.getcwd()
            os.chdir(work)
            try:
                with mock.patch.object(cli, "REPO_ROOT", work):
                    rc, stdout, err = run_cli(
                        ["build", "--config", "examples/config.yaml", "--out", str(out), "--html"])
            finally:
                os.chdir(old)
            self.assertEqual(rc, 0, stdout + err)
            self.assertTrue(out.is_file())
            self.assertTrue(out.with_suffix(".html").is_file())
            self.assertIn("# 智能股票分析日报 20261106", out.read_text(encoding="utf-8"))
            self.assertIn("<html", out.with_suffix(".html").read_text(encoding="utf-8"))
            self.assertTrue((work / "logs" / "build.log").is_file())

    def test_build_missing_config_stops(self):
        with tempfile.TemporaryDirectory() as tmp:
            missing = Path(tmp) / "nope.yaml"
            with mock.patch.object(cli, "REPO_ROOT", Path(tmp)):
                rc, out, err = run_cli(["build", "--config", str(missing)])
            self.assertEqual(rc, 1)
            self.assertNotIn("Traceback", out + err)

    def test_invalid_date_rejected_before_importing_data_layer(self):
        cases = [
            ["market", "--date", "2026-12-15"],
            ["market", "--date", "2026121"],
            ["position", "--date", "2026-12-15", "--codes", "600000"],
            ["watch", "--date", "2026-12-15"],
            ["review", "--date", "2026-12-15", "--dry-run"],
        ]
        for argv in cases:
            with self.subTest(argv=argv):
                rc, _out, err = run_cli(argv)
                self.assertEqual(rc, 2)
                self.assertIn("date must be YYYYMMDD", err)

    def test_position_requires_non_empty_codes(self):
        rc, _out, err = run_cli(["position", "--date", "20261215", "--codes", " , "])
        self.assertEqual(rc, 2)
        self.assertIn("--codes must contain at least one code", err)


class DefaultOutputPathTest(unittest.TestCase):
    """默认输出写到 data/facts/，不与市场实验室快照 data/market_*.json 重名。"""

    def test_market_position_watch_default_to_facts_dir(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with mock.patch.object(cli, "REPO_ROOT", root):
                with mock.patch("stockintel.data.market.collect", return_value={
                        "up_ratio": {"value": 51.2, "data_date": "2026-12-15"}, "errors": []}), \
                     mock.patch("stockintel.data.history.append", return_value=[]) as h_append, \
                     mock.patch("stockintel.data.history.load", return_value=[]), \
                     mock.patch("stockintel.data.history.merge_into") as h_merge:
                    rc, _out, err = run_cli(["market", "--date", "20261215"])
                self.assertEqual(rc, 0, err)
                h_append.assert_called_once()
                h_merge.assert_called_once()
                market_out = root / "data" / "facts" / "market_20261215.json"
                self.assertTrue(market_out.is_file())
                self.assertEqual(json.loads(market_out.read_text(encoding="utf-8"))["up_ratio"]["value"], 51.2)
                self.assertFalse((root / "data" / "market_20261215.json").exists())

                with mock.patch("stockintel.data.position.collect", return_value={
                        "cats": {"st": []}, "errors": []}):
                    rc, _out, err = run_cli(
                        ["position", "--date", "20261215", "--codes", "600000,000001"])
                self.assertEqual(rc, 0, err)
                pos_out = root / "data" / "facts" / "position_20261215.json"
                self.assertTrue(pos_out.is_file())
                self.assertEqual(json.loads(pos_out.read_text(encoding="utf-8"))["cats"], {"st": []})

                with mock.patch("stockintel.data.watch.collect", return_value={
                        "series": {}, "errors": []}):
                    rc, _out, err = run_cli(["watch", "--date", "20261215"])
                self.assertEqual(rc, 0, err)
                self.assertTrue((root / "data" / "facts" / "watch_20261215.json").is_file())

    def test_explicit_out_overrides_default(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "custom" / "watch.json"
            with mock.patch("stockintel.data.watch.collect", return_value={
                    "series": {}, "errors": []}):
                rc, _out, err = run_cli(
                    ["watch", "--date", "20261215", "--out", str(target)])
            self.assertEqual(rc, 0, err)
            self.assertTrue(target.is_file())


if __name__ == "__main__":
    unittest.main()
