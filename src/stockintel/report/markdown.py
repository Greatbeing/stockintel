"""Markdown 日报：上下文 → 分节 → 拼接。"""

from .context import build_context
from .market_section import attach_market
from .position_section import attach_position
from .watch_section import attach_watch
from .sections import DEFAULT_SECTIONS


def render(ctx, sections=DEFAULT_SECTIONS):
    lines = []
    for section in sections:
        lines.extend(section(ctx))
    return "\n".join(lines)


def build_report(cfg, verify, review_text, signals_rows, pending_rows, logger=None):
    """与 v1 同签名同返回：(report_text, report_path, expected_date)。"""
    ctx = build_context(cfg, verify, review_text, signals_rows, pending_rows)
    attach_market(ctx)
    attach_position(ctx)
    attach_watch(ctx)
    return render(ctx), ctx["report_path"], ctx["expected_date"]
