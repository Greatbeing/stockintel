"""开箱即用的合成示例工作区：写出可编辑的示例输入与配置。"""

from __future__ import annotations

from importlib import resources
from pathlib import Path

# 与仓库根目录 examples/ 下的同名文件保持一致（tests/test_cli.py 守护）
DEMO_FILES = (
    "verify_example.json",
    "review_example.md",
    "buy_signals_example.csv",
    "market_example.json",
    "position_example.json",
    "watch_example.json",
)

CONFIG_TEMPLATE = """# stockintel 合成示例配置（由 stockintel demo 生成，可直接编辑）
# 数据均为虚构的合成示例，日期统一为 2026-11-06，用于演示报告结构。
project: stockintel
version: M1
date: "20261106"
quant_root: "{root}"

inputs:
  verify: verify_example.json
  review: review_example.md
  buy_signals: buy_signals_example.csv
  market: market_example.json
  position: position_example.json
  watch: watch_example.json

output:
  report: .build/report.md
  log: "{log}"

model:
  name: opencode/deepseek-v4.1-flash-free
  used_in_m1: false
"""


def read_demo_file(name: str) -> str:
    """读取随包分发的示例文件（wheel 安装后同样可用）。"""
    if name not in DEMO_FILES:
        raise KeyError(name)
    return resources.files("stockintel").joinpath("demo_data", name).read_text(encoding="utf-8")


def materialize(out_dir, force: bool = False) -> tuple[Path, Path]:
    """把示例输入与配置写入 out_dir，返回 (out_dir, config_path)。"""
    out = Path(out_dir).expanduser().resolve()
    if out.exists() and not out.is_dir():
        raise FileExistsError("output path is not a directory: %s" % out)
    if out.is_dir() and any(out.iterdir()) and not force:
        raise FileExistsError(
            "output directory not empty: %s (use --force to overwrite demo files)" % out
        )
    out.mkdir(parents=True, exist_ok=True)
    for name in DEMO_FILES:
        (out / name).write_text(read_demo_file(name), encoding="utf-8", newline="\n")
    config_text = CONFIG_TEMPLATE.format(
        root=out.as_posix(),
        log=(out / "logs" / "build.log").as_posix(),
    )
    cfg = out / "config.yaml"
    cfg.write_text(config_text, encoding="utf-8", newline="\n")
    return out, cfg
