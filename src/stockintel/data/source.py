"""取数基础设施：惰性 import akshare、JSON 文件缓存、重试。"""

import json
import time
from pathlib import Path

from ..core.errors import DataUnavailable
from ..core.paths import workspace_root

CACHE_DIR = workspace_root() / "data" / "cache"


def akshare():
    try:
        import akshare as ak
    except ImportError as exc:
        raise DataUnavailable("akshare 未安装：pip install stockintel[data]") from exc
    return ak


def cached(key, fn, ttl_hours=12, retries=2, cache_dir=None):
    """key 对应的 JSON 缓存未过期则直接返回，否则调用 fn（失败重试）。"""
    d = Path(cache_dir) if cache_dir else CACHE_DIR
    path = d / ("%s.json" % key)
    if path.is_file() and time.time() - path.stat().st_mtime < ttl_hours * 3600:
        return json.loads(path.read_text(encoding="utf-8"))
    last = None
    for attempt in range(retries + 1):
        try:
            value = fn()
            d.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")
            return value
        except DataUnavailable:
            raise
        except Exception as exc:  # 接口变动/网络
            last = exc
            time.sleep(1.5 * (attempt + 1))
    raise DataUnavailable("%s 取数失败：%s" % (key, last))
