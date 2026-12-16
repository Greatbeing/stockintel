# -*- coding: utf-8 -*-
"""把旧快照回填进历史样本:扫描 data/market_*.json,按当日读数补齐 market_history.jsonl。

用途:市场实验室接入初期或中断期间攒下的旧快照不该白白浪费——把它们的
中位 PE/PB、上涨占比、成交额、ERP、状态分、ETF 份额等原始读数按交易日
合并进同一份历史样本(同日覆盖、坏文件跳过),让分位与 ETF 环比尽早可用。
默认只预览不落盘;加 --apply 才写入。只处理快照里已有的真实读数,不外推、不插补。
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from . import history as hist


def records_from_snapshots(snapshot_dir: str | Path) -> list[dict]:
    """从快照目录的 market_*.json 抽取历史记录(按文件名升序);坏快照跳过。"""
    rows: list[dict] = []
    for path in sorted(Path(snapshot_dir).glob("market_*.json")):
        try:
            snap = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        trade_date = snap.get("trade_date")
        market = snap.get("market")
        if not trade_date or not isinstance(market, dict):
            continue
        rows.append(hist.build_record(str(trade_date), market, snap.get("regime") or {}))
    return rows


def backfill(snapshot_dir: str | Path, history_file: str | Path, apply: bool = False) -> dict:
    """合并旧快照记录进历史样本;apply=True 才落盘。返回合并摘要。"""
    history_file = Path(history_file)
    fresh = records_from_snapshots(snapshot_dir)
    existing = hist.load_history(history_file)
    merged = list(existing)
    for record in fresh:
        merged = hist.merge_record(merged, record)
    before = {str(r.get("date")) for r in existing}
    after = {str(r.get("date")) for r in merged}
    if apply:
        for record in fresh:
            hist.append_history(history_file, record)
    return {
        "snapshots": len(fresh),
        "before": len(existing),
        "after": len(merged),
        "added": sorted(after - before),
        "applied": apply,
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="backfill market_history.jsonl from old snapshots")
    parser.add_argument("--dir", default="data", help="快照目录(默认 data)")
    parser.add_argument("--history", default="data/market_history.jsonl", help="历史样本文件")
    parser.add_argument("--apply", action="store_true", help="真正写入(默认只预览)")
    args = parser.parse_args(argv)
    summary = backfill(args.dir, args.history, apply=args.apply)
    print(json.dumps(summary, ensure_ascii=False))
    if not args.apply:
        print("预览模式:加 --apply 才写入历史样本")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
