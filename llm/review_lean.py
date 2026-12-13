#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""兼容入口（v1 路径）：实现已迁至 src/stockintel/llm/review.py。等价于 `stockintel review`。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from stockintel.llm.review import (  # noqa: E402,F401
    BATCH_SIZE, DEFAULT_MODEL, MODEL_TIMEOUT, PROMPT_HEAD,
    build_prompt, call_model, load_verify, stock_data_line,
)
from stockintel.core.metrics import fmt_pct, pct_change as pct  # noqa: E402,F401


def main(argv=None):
    from stockintel.cli import main as cli_main
    return cli_main(["review"] + list(sys.argv[1:] if argv is None else argv))


if __name__ == "__main__":
    sys.exit(main())
