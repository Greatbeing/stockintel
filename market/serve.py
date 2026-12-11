# -*- coding: utf-8 -*-
"""本地预览服务:gzip + ETag + 缓存头,用来证明"静态页面也能秒开"。

用法
    python -m market.serve                 # http://127.0.0.1:8791
    python -m market.serve --port 8800 --dir data

与常见的 `python -m http.server` 区别
- 按 Accept-Encoding 返回 gzip,大页面传输量降到 1/5 左右;
- 带 ETag 与 304,重复打开不再重传;
- 目录根路径自动跳到当天最新的 market_*.html。
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import mimetypes
import sys
import threading
import time
import urllib.parse
from datetime import datetime
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import config, sina

# 只允许看板里出现的标的与周期,避免把本地服务变成任意 URL 代理
ALLOWED_SYMBOLS = set(config.CHART_SYMBOLS)          # 与 K 线页按钮同源,避免两处各写一份
ALLOWED_SCALES = {240, 60, 30, 15, 5}

# /api/bars 进程内缓存:(symbol, scale, limit) -> (写入时间, 响应体)。TTL 与周期匹配。
_BARS_CACHE: dict[tuple, tuple[float, bytes]] = {}
_BARS_LOCK = threading.Lock()


def bars_ttl(scale: int, now: datetime | None = None) -> int:
    """缓存秒数:盘中分钟线 15s(与页面实时轮询一致)、日线 60s;非交易时段日线 30 分钟、分钟线 10 分钟。"""
    now = now or datetime.now()
    hm = now.hour * 100 + now.minute
    trading = now.weekday() < 5 and (925 <= hm <= 1135 or 1255 <= hm <= 1505)
    if scale == 240:
        return 60 if trading else 1800
    return 15 if trading else 600


def latest_html(root: Path) -> Path | None:
    site = root / "site" / "index.html"
    if site.is_file():
        return site
    files = sorted(root.glob("market_*.html"))
    return files[-1] if files else None


def latest_json(root: Path) -> Path | None:
    files = sorted(root.glob("market_*.json"))
    return files[-1] if files else None


class Handler(BaseHTTPRequestHandler):
    server_version = "stockintel-market/1.0"
    root: Path = config.DATA_DIR

    def _resolve(self) -> Path | None:
        path = self.path.split("?", 1)[0]
        if path in ("/", "/index.html"):
            return latest_html(self.root)
        if path in ("/api/snapshot.json", "/snapshot.json"):
            return latest_json(self.root)
        rel = path.lstrip("/")
        candidate = (self.root / rel).resolve()
        try:
            candidate.relative_to(self.root.resolve())
        except ValueError:
            return None
        return candidate if candidate.is_file() else None

    def _send_json(self, payload: dict, status: int = 200) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _api_bars(self) -> None:
        """实时 K 线:浏览器只打本机接口,由 Python 侧去取新浪,避免 CORS 与多源口径漂移。"""
        raw = self.path.split("?", 1)[1] if "?" in self.path else ""
        qs = urllib.parse.parse_qs(raw)
        symbol = (qs.get("symbol") or ["sh000300"])[0]
        try:
            scale = int((qs.get("scale") or ["240"])[0])
            limit = min(int((qs.get("limit") or ["300"])[0]), 1000)
        except ValueError:
            self._send_json({"error": "scale/limit 必须是数字"}, 400)
            return
        if symbol not in ALLOWED_SYMBOLS:
            self._send_json({"error": "不支持的标的: %s" % symbol}, 400)
            return
        if scale not in ALLOWED_SCALES:
            self._send_json({"error": "不支持的周期: %s" % scale}, 400)
            return
        key = (symbol, scale, limit)
        ttl = bars_ttl(scale)
        now = time.time()
        with _BARS_LOCK:
            hit = _BARS_CACHE.get(key)
        if hit and now - hit[0] < ttl:
            stored_at, body, state = hit[0], hit[1], "hit"
        else:
            try:
                bars, rec = sina.fetch_kline_sina(symbol, length=limit, scale=scale)
            except Exception as exc:                        # noqa: BLE001
                self._send_json({"error": "上游取数失败: %s" % str(exc)[:160]}, 502)
                return
            if not bars:
                self._send_json({"error": "上游返回空数据"}, 502)
                return
            body = json.dumps({
                "symbol": symbol, "scale": scale, "bars": bars,
                "source": "新浪 K 线", "fetched_at": rec.fetched_at, "upstream_ms": rec.ms,
                "as_of": bars[-1]["date"], "count": len(bars), "cache_ttl": ttl,
            }, ensure_ascii=False).encode("utf-8")
            stored_at, state = now, "miss"
            with _BARS_LOCK:
                _BARS_CACHE[key] = (stored_at, body)
        etag = '"%s"' % hashlib.sha1(body).hexdigest()[:16]
        cache_control = "public, max-age=%d" % max(1, int(ttl - (now - stored_at)))
        if self.headers.get("If-None-Match") == etag:
            self.send_response(HTTPStatus.NOT_MODIFIED)
            self.send_header("ETag", etag)
            self.send_header("Cache-Control", cache_control)
            self.end_headers()
            return
        out = body
        gz = "gzip" in (self.headers.get("Accept-Encoding") or "").lower()
        if gz:
            out = gzip.compress(body, 6)
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", cache_control)
        self.send_header("ETag", etag)
        self.send_header("X-Cache", state)
        if gz:
            self.send_header("Content-Encoding", "gzip")
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)

    def do_GET(self):                                        # noqa: N802
        path = self.path.split("?", 1)[0]
        if path == "/api/bars":
            self._api_bars()
            return
        target = self._resolve()
        if target is None:
            body = b"not found"
            self.send_response(HTTPStatus.NOT_FOUND)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        raw = target.read_bytes()
        etag = '"%s"' % hashlib.sha1(raw).hexdigest()[:16]
        if self.headers.get("If-None-Match") == etag:
            self.send_response(HTTPStatus.NOT_MODIFIED)
            self.send_header("ETag", etag)
            self.end_headers()
            return
        ctype = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
        if target.suffix in (".html", ".json", ".txt", ".md", ".csv"):
            ctype += "; charset=utf-8"
        accept = (self.headers.get("Accept-Encoding") or "").lower()
        body = raw
        encoding = None
        if "gzip" in accept and len(raw) > 1024:
            body = gzip.compress(raw, 6)
            encoding = "gzip"
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", ctype)
        self.send_header("ETag", etag)
        self.send_header("Cache-Control", "public, max-age=60, must-revalidate")
        self.send_header("X-Content-Source", str(target.name))
        if encoding:
            self.send_header("Content-Encoding", encoding)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, fmt, *args):                       # noqa: A003
        sys.stderr.write("[serve] %s\n" % (fmt % args))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="local preview server with gzip + ETag")
    parser.add_argument("--port", type=int, default=8791)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--dir", default=str(config.DATA_DIR))
    args = parser.parse_args(argv)
    Handler.root = Path(args.dir)
    httpd = ThreadingHTTPServer((args.host, args.port), Handler)
    page = latest_html(Handler.root)
    print(json.dumps({
        "url": "http://%s:%d/" % (args.host, args.port),
        "root": str(Handler.root),
        "latest": page.name if page else None,
    }, ensure_ascii=False), flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
