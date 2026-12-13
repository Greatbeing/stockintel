"""持仓文字复盘（v2）：口径复用 core.metrics，行为与 v1.1 review_lean 一致。

硬规则：模型只写文字点评，不给买卖建议、不写目标价、不编造数字；
免费额度耗尽即报错停止，绝不静默换模型。
"""

import json
import os
import subprocess
import time

from ..core.metrics import entry_basis, fmt_pct, pct_change

DEFAULT_MODEL = "magpie/nvidia/nvidia/nemotron-3-ultra-550b-a55b"
BATCH_SIZE = 3
MODEL_TIMEOUT = 240
QUOTA_MARKERS = ("free usage limit", "insufficient account funds", "quota")

PROMPT_HEAD = """你是 A 股持仓文字复盘助手，只做文字点评，不做交易决策。

硬规则（违反即不合格）：
1. 不给出买入、卖出、持有、加仓、减仓建议，不写目标价，不评价买卖时机，不改动任何既有交易规则。
2. 只使用下面给出的数据。不编造新闻、财报、公告、资金流、机构观点、行业数据或任何没有给出的数字。
3. 数据不支持的判断，写“数据不足”，不要猜测。
4. 不要声称识别出缠论买卖点（一买/二买/三买）、中枢或背驰——没有提供分型、笔、线段数据，无法判断。只描述价格相对 MA233 的位置。
5. “关注点/催化”只能写由给出的数据直接引出的问题（例如“能否站回 MA233”“止损线是否临近”），不要编造事件催化。
6. 每只股票不超过约 120 字。

数据（{date} 收盘，东财前复权）：
{data_lines}

输出格式（纯 Markdown，不要开场白、不要总结）：
按上面数据的顺序，每只股票一段；段首写【代码】，然后固定四行：
【600001】
- 趋势位置：
- 值得注意的风险点：
- 关注点/催化：
- 一句话结论：
"""


def stock_data_line(s):
    """每只一行、预先算好的数据（模型不做任何算术）。"""
    close, prev_close = s.get("close"), s.get("prev_close")
    ma233, dist = s.get("ma233"), s.get("dist_pct")
    entry_date, entry_price, _basis = entry_basis(s)
    above = "上方" if (dist is not None and dist >= 0) else "下方"
    parts = [
        "%s %s" % (s.get("code", "?"), s.get("name", "?")),
        "收盘 %.2f" % close if close is not None else "收盘 —",
        "昨收 %.2f" % prev_close if prev_close is not None else "昨收 —",
        "单日 %s" % fmt_pct(pct_change(close, prev_close)),
        "MA233 %.2f" % ma233 if ma233 is not None else "MA233 —",
        "收盘在 MA233 %s %s" % (above, fmt_pct(dist).replace("+", "") if dist is not None else "—"),
        "入场 %s @ %.2f" % (entry_date, entry_price) if entry_price else "入场 —",
        "入场以来浮盈 %s" % fmt_pct(pct_change(close, entry_price)),
        "持仓浮盈 %s" % fmt_pct(s.get("unreal")),
        "止损待触发 %s" % ("是" if s.get("stop_pending") else "否"),
        "状态 %s" % s.get("status", "?"),
    ]
    return "- " + "，".join(parts)


def build_prompt(stocks, date):
    return PROMPT_HEAD.format(date=date, data_lines="\n".join(stock_data_line(s) for s in stocks))


def call_model(prompt, model, timeout=MODEL_TIMEOUT):
    t0 = time.time()
    try:
        r = subprocess.run(["opencode", "run", "--model", model, prompt],
                           capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise RuntimeError("model call timed out after %ds" % timeout)
    el = time.time() - t0
    out, err = (r.stdout or "").strip(), (r.stderr or "").strip()
    if r.returncode != 0 or not out:
        raise RuntimeError("model call failed rc=%s elapsed=%.1fs stderr=%.300s" % (r.returncode, el, err))
    if any(m in (out + err).lower() for m in QUOTA_MARKERS):
        raise RuntimeError("model quota error: %s" % out[:300])
    return out, el


def load_verify(path):
    """宽松加载（review 阶段只要求是列表；严格校验在 core.schema）。"""
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, list):
        raise ValueError("verify file is not a JSON list: %s" % path)
    return data


def render_review(sections, date, model, n_stocks, verify_path, total_elapsed, n_batches):
    lines = [
        "# 每日文字复盘 %s" % date, "",
        "- 模型：%s" % model,
        "- 标的：%d 只（持仓跟踪）" % n_stocks,
        "- 数据：%s（东财前复权，AkShare）" % os.path.basename(str(verify_path)),
        "- 文字复盘，非交易信号。点评不改变 Buy3 / sell1 规则，不构成买卖建议。", "",
    ]
    for sec in sections:
        lines += [sec, ""]
    lines += ["---", "生成用时：模型调用合计 %.1f 秒，共 %d 批。" % (total_elapsed, n_batches)]
    return "\n".join(lines)
