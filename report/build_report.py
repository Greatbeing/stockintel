#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""兼容入口（v1 路径）：实现已迁至 src/stockintel。等价于 `stockintel build`。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from stockintel.core.config import load_config, parse_scalar, require, resolve_under  # noqa: E402,F401
from stockintel.core.crosscheck import REVIEW_BLOCK_RE, review_facts  # noqa: E402,F401
from stockintel.core.errors import BuildError  # noqa: E402,F401
from stockintel.core.metrics import as_float, daily_pct, fmt_num, fmt_pct  # noqa: E402,F401
from stockintel.core.schema import load_buy_signals, load_review, load_verify  # noqa: E402,F401
from stockintel.report.context import DIST_TOLERANCE, risk_thresholds  # noqa: E402,F401
from stockintel.report.markdown import build_report  # noqa: E402,F401
from stockintel.report.sections import risk_table  # noqa: E402,F401


def main(argv=None):
    from stockintel.cli import main as cli_main
    return cli_main(["build"] + list(sys.argv[1:] if argv is None else argv))


if __name__ == "__main__":
    sys.exit(main())
