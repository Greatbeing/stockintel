"""快照类指标的本地历史累积（JSONL，一天一行，同日覆盖）。"""

import json
from pathlib import Path

from ..core.paths import workspace_root

# 只有快照类指标（无源自带历史）才用本地 JSONL 累积；median_pe / margin 自带历史
SNAPSHOT_FIELDS = ("turnover", "up_ratio", "above_ma20")
FIELDS = SNAPSHOT_FIELDS
HISTORY_PATH = workspace_root() / "data" / "history" / "market_daily.jsonl"


def load(path=HISTORY_PATH):
    p = Path(path)
    if not p.is_file():
        return []
    return [json.loads(line) for line in p.read_text(encoding="utf-8").splitlines() if line.strip()]


def append(row, path=HISTORY_PATH):
    """row: {date, turnover?, up_ratio?, ...}；同日已存在则替换。"""
    p = Path(path)
    rows = [r for r in load(p) if r.get("date") != row["date"]]
    rows.append(row)
    rows.sort(key=lambda r: r["date"])
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", encoding="utf-8")
    return rows


def merge_into(facts, rows, today):
    """用累积历史（不含当日）填充 facts 中各快照字段的 history。"""
    for f in FIELDS:
        if f in facts:
            facts[f]["history"] = [r[f] for r in rows if r.get("date") != today and r.get(f) is not None]
    return facts
