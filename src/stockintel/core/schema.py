"""数据契约：verify JSON / buy_signals CSV 的加载与校验。

比 v1 更严格：除字段存在外，还校验类型与取值（价格为正、布尔字段为布尔）。
"""

import csv
import json
from pathlib import Path

from .errors import BuildError
from .metrics import as_float

VERIFY_REQUIRED = ("code", "name", "data_date", "close", "ma233", "dist_pct", "holding_now")
POSITIVE_FIELDS = ("close", "ma233", "prev_close")
BOOL_FIELDS = ("holding_now", "stop_pending")


def validate_record(item):
    if not isinstance(item, dict):
        raise BuildError("verify item is not an object: %r" % item)
    code = item.get("code", "?")
    for key in VERIFY_REQUIRED:
        if key not in item:
            raise BuildError("verify item %s missing key: %s" % (code, key))
    if not (isinstance(code, str) and len(code) == 6 and code.isdigit()):
        raise BuildError("verify item code must be 6-digit string: %r" % code)
    for key in POSITIVE_FIELDS:
        if key in item and item[key] is not None:
            v = as_float(item[key])
            if v is not None and v <= 0:
                raise BuildError("verify item %s field %s must be > 0: %r" % (code, key, item[key]))
    for key in BOOL_FIELDS:
        if key in item and item[key] is not None and not isinstance(item[key], bool):
            raise BuildError("verify item %s field %s must be boolean: %r" % (code, key, item[key]))
    as_float(item.get("dist_pct"))
    as_float(item.get("unreal"))


def load_verify(path, expected_date=None):
    """读取并校验 verify JSON。expected_date（YYYY-MM-DD）给定时要求全表一致。"""
    if not Path(path).is_file():
        raise BuildError("verify file not found: %s" % path)
    with open(path, encoding="utf-8") as fh:
        data = json.load(fh)
    if not isinstance(data, list) or not data:
        raise BuildError("verify file must be a non-empty JSON list: %s" % path)
    dates = set()
    for item in data:
        validate_record(item)
        dates.add(str(item["data_date"]))
    if expected_date is not None and dates != {expected_date}:
        raise BuildError(
            "verify data_date mismatch: config=%s file=%s"
            % (expected_date, ",".join(sorted(dates)))
        )
    if expected_date is None and len(dates) != 1:
        raise BuildError("verify data_date inconsistent: %s" % ",".join(sorted(dates)))
    return data


def load_review(path):
    if not Path(path).is_file():
        raise BuildError("review file not found: %s" % path)
    text = Path(path).read_text(encoding="utf-8")
    if not text.strip():
        raise BuildError("review file is empty: %s" % path)
    return text


def load_buy_signals(path):
    """返回 (rows, pending_rows)。文件不存在时返回 (None, None)。"""
    path = Path(path)
    if not path.is_file():
        return None, None
    with open(path, encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh)
        if not reader.fieldnames:
            raise BuildError("buy_signals has no header: %s" % path)
        rows = list(reader)
    pending = [r for r in rows if (r.get("class") or "").strip() == "pending"]
    return rows, pending
