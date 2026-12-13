"""分节渲染：每节一个函数，输入 ctx，输出行列表。新增模块 = 新增一个函数。"""

from datetime import datetime

from ..core.metrics import as_float, fmt_num, fmt_pct


def risk_table(items):
    if not items:
        return "- 名单：无（0 只）\n"
    lines = ["| 代码 | 名称 | 收盘 | 距 MA233 | 单日涨跌 | 浮盈/亏 | 止损待触发 |",
             "|---|---|---:|---:|---:|---:|---|"]
    for stock, day in items:
        lines.append("| %s | %s | %s | %s | %s | %s | %s |" % (
            stock.get("code"), stock.get("name"), fmt_num(as_float(stock.get("close"))),
            fmt_pct(as_float(stock.get("dist_pct"))), fmt_pct(day),
            fmt_pct(as_float(stock.get("unreal"))), "是" if stock.get("stop_pending") is True else "否"))
    return "\n".join(lines) + "\n"


def header(ctx):
    return [
        "# 智能股票分析日报 %s" % ctx["date"], "",
        "- 生成时间：%s" % datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "- 数据日期：%s 收盘" % ctx["expected_date"],
        "- 数据来源：`%s`；`%s`；`%s`" % (ctx["verify_path"].name, ctx["review_path"].name, ctx["signals_path"].name),
        "- 本报告为纯组装：不调用模型、不算新指标、不构成投资建议。", "",
    ]


def overview(ctx):
    d, hu, hd = ctx["daily"], ctx["max_up"], ctx["max_down"]
    rows = ctx["signals_rows"]
    return [
        "## 一、今日概览", "",
        "- 持仓数量：**%d 只**（verify JSON 共 %d 条，非持仓 %d 条）。"
        % (len(ctx["holdings"]), len(ctx["verify"]), len(ctx["non_holdings"])),
        "- MA233 位置：上方 **%d 只** / 下方 **%d 只** / 持平 **%d 只**（逐只按收盘价与 MA233 比较，合计 %d）。"
        % (len(ctx["above"]), len(ctx["below"]), len(ctx["flat"]), len(ctx["holdings"])),
        "- 单日涨跌：上涨 %d 只 / 下跌 %d 只 / 平盘 %d 只；最大涨幅 **%s**（%s %s），最大跌幅 **%s**（%s %s）。"
        % (len(ctx["up"]), len(ctx["down"]), len(ctx["day_flat"]),
           fmt_pct(d[str(hu["code"])]), hu["code"], hu["name"],
           fmt_pct(d[str(hd["code"])]), hd["code"], hd["name"]),
        "- 数据来源与日期：",
        "  - `%s`：东财前复权，AkShare；%s 收盘，%d 条核实记录。"
        % (ctx["verify_path"].name, ctx["expected_date"], len(ctx["verify"])),
        "  - `%s`：LLM 文字复盘，模型 `%s`；%d 段持仓点评。"
        % (ctx["review_path"].name, ctx["model_name"], len(ctx["facts"]["codes"])),
        "  - `%s`：Buy3 信号；%s，共 %s 行。"
        % (ctx["signals_path"].name, ctx["expected_date"], len(rows) if rows is not None else "缺失"),
        "",
    ]


def review(ctx):
    return ["## 二、持仓复盘", "",
            "> 以下为 `%s` 全文引用，未删改。文字复盘只做点评，不是交易信号。" % ctx["review_path"].name, "",
            ctx["review_text"].rstrip(), ""]


def pending(ctx):
    rows, pend, name, ed = ctx["signals_rows"], ctx["pending_rows"], ctx["signals_path"].name, ctx["expected_date"]
    lines = ["## 三、明日待执行", ""]
    if rows is None:
        return lines + ["数据不足，未生成。", ""]
    lines += ["筛选口径：`%s` 中 `class == \"pending\"`，即 Buy3 在 %s 收盘确认、尚未持仓、下一交易日开盘执行。" % (name, ed), ""]
    if not pend:
        return lines + ["今日无 class=pending 的 Buy3 信号（数据源共 %d 行）。" % len(rows), ""]
    lines += ["命中 **%d 只**；`recent_buy3` 均包含 %s。" % (len(pend), ed), "",
              "| 代码 | 名称 | 收盘 | MA233 | 距 MA233 | 量比 | 信号日 | verify 覆盖 |",
              "|---|---|---:|---:|---:|---:|---|---|"]
    vcodes = {str(x["code"]) for x in ctx["verify"]}
    for r in pend:
        code = str(r.get("code"))
        lines.append("| %s | %s | %s | %s | %s | %s | %s | %s |" % (
            code, r.get("name"), fmt_num(as_float(r.get("close"))), fmt_num(as_float(r.get("ma233"))),
            fmt_pct(as_float(r.get("dist_pct"))), fmt_num(as_float(r.get("vol_ratio"))),
            r.get("buy3_date"), "是" if code in vcodes else "否"))
    return lines + ["", "说明：pending 是信号状态，不代表已成交；明日执行价以开盘为准，本报告不预测。", ""]


def risk(ctx):
    n, dp, lp = ctx["near_pct"], ctx["drop_pct"], ctx["loss_pct"]
    lines = ["## 四、风险提示", "", "> 以下名单全部由 verify JSON 的数字直接筛选，不引入外部数据，不做推断。", ""]
    for title, key in (("### 1. 止损待触发（stop_pending = true）", "stop_items"),
                       ("### 2. 距 MA233 正负 %g%% 以内（|dist_pct| ≤ %g）" % (n, n), "near_items"),
                       ("### 3. 单日跌幅 ≥ %g%%（由 close/prev_close 重算）" % dp, "drop_items"),
                       ("### 4. 浮亏 ≤ -%g%%（verify.unreal 口径）" % lp, "loss_items")):
        lines += [title, "", "- 计数：%d 只" % len(ctx[key]), risk_table(ctx[key])]
    if ctx["facts"]["entry_basis_diffs"]:
        lines += ["> 注：若按 review 的 prev_entry_price 口径，浮亏名单会不同；口径差异见末尾「待核对」。", ""]
    return lines


def audit(ctx):
    a = ctx["audit"]
    lines = ["## 待核对", "", "### 自动核对通过项", ""]
    lines += ["- %s" % c for c in a.checks]
    lines += ["", "### 口径差异与未覆盖项（不做推断，仅列出）", ""]
    lines += ["%d. %s" % (i, t) for i, t in enumerate(a.issues, 1)] if a.issues else ["无。"]
    return lines + [""]


from .market_section import market  # noqa: E402
from .position_section import position  # noqa: E402
from .watch_section import watch  # noqa: E402

DEFAULT_SECTIONS = (header, market, overview, review, pending, risk, position, watch, audit)
