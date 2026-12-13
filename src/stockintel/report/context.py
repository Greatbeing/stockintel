"""报告上下文：所有计数、重算、核对、风险名单在这里算好，渲染层只读不算。"""

from pathlib import Path

from ..core.audit import Audit
from ..core.config import require, resolve_under
from ..core.crosscheck import review_facts
from ..core.errors import BuildError
from ..core.metrics import as_float, daily_pct, fmt_num, fmt_pct

DIST_TOLERANCE = 0.02  # 个百分点


def risk_thresholds(cfg):
    """风险提示阈值，可由 config 的 risk 段覆盖；缺省 2 / 6 / 20。"""

    def _get(name, default):
        try:
            raw = require(cfg, "risk.%s" % name, None)
        except BuildError:
            return default
        value = as_float(raw)
        if value is None:
            raise BuildError("risk.%s must be a number, got %r" % (name, raw))
        return value

    return (_get("near_ma233_pct", 2.0), _get("daily_drop_pct", 6.0), _get("loss_pct", 20.0))


def build_context(cfg, verify, review_text, signals_rows, pending_rows):
    quant_root = Path(str(require(cfg, "quant_root", str)))
    date = str(require(cfg, "date", str))
    ctx = {
        "cfg": cfg,
        "date": date,
        "expected_date": "%s-%s-%s" % (date[0:4], date[4:6], date[6:8]),
        "model_name": str(require(cfg, "model.name", str)),
        "verify_path": resolve_under(quant_root, require(cfg, "inputs.verify", str)),
        "review_path": resolve_under(quant_root, require(cfg, "inputs.review", str)),
        "signals_path": resolve_under(quant_root, require(cfg, "inputs.buy_signals", str)),
        "report_path": resolve_under(quant_root, require(cfg, "output.report", str)),
        "verify": verify,
        "review_text": review_text,
        "signals_rows": signals_rows,
        "pending_rows": pending_rows,
    }
    expected_date = ctx["expected_date"]
    holdings = [x for x in verify if x.get("holding_now") is True]
    non_holdings = [x for x in verify if x.get("holding_now") is not True]
    if not holdings:
        raise BuildError("verify file has no holding_now=true records")
    near_pct, drop_pct, loss_pct = risk_thresholds(cfg)
    ctx.update(holdings=holdings, non_holdings=non_holdings,
               near_pct=near_pct, drop_pct=drop_pct, loss_pct=loss_pct)

    daily = {str(s["code"]): daily_pct(s) for s in holdings}
    ctx["daily"] = daily
    ctx["above"] = [x for x in holdings if as_float(x["close"]) > as_float(x["ma233"])]
    ctx["below"] = [x for x in holdings if as_float(x["close"]) < as_float(x["ma233"])]
    ctx["flat"] = [x for x in holdings if as_float(x["close"]) == as_float(x["ma233"])]
    ctx["up"] = [x for x in holdings if daily[str(x["code"])] > 0]
    ctx["down"] = [x for x in holdings if daily[str(x["code"])] < 0]
    ctx["day_flat"] = [x for x in holdings if daily[str(x["code"])] == 0]
    ctx["max_up"] = max(holdings, key=lambda x: daily[str(x["code"])])
    ctx["max_down"] = min(holdings, key=lambda x: daily[str(x["code"])])

    audit = Audit()
    ctx["audit"] = audit

    dist_diffs, max_dist_diff = [], 0.0
    for stock in holdings:
        close, ma233, dist = (as_float(stock[k]) for k in ("close", "ma233", "dist_pct"))
        if ma233 in (None, 0) or dist is None:
            raise BuildError("cannot recompute dist_pct for %s" % stock.get("code"))
        calc = (close / ma233 - 1.0) * 100.0
        diff = abs(calc - dist)
        max_dist_diff = max(max_dist_diff, diff)
        if diff > DIST_TOLERANCE:
            dist_diffs.append((str(stock["code"]), dist, round(calc, 2)))

    audit.ok("持仓计数：verify JSON 共 %d 条，holding_now=true 为 %d 只。" % (len(verify), len(holdings)))
    audit.ok("MA233 位置：逐只比较 close 与 ma233，上方 %d + 下方 %d + 持平 %d = %d，与概览一致。"
             % (len(ctx["above"]), len(ctx["below"]), len(ctx["flat"]), len(holdings)))
    if dist_diffs:
        audit.issue("dist_pct 重算不一致：%s（源值/重算值）。" % "、".join("%s %s/%s" % i for i in dist_diffs))
    else:
        audit.ok("dist_pct：%d 只全部可由 (close/ma233-1)*100 复现，最大偏差 %.4f 个百分点（容差 %.2f），一致。"
                 % (len(holdings), max_dist_diff, DIST_TOLERANCE))

    facts = review_facts(review_text, holdings)
    ctx["facts"] = facts
    holding_codes = {str(x["code"]) for x in holdings}
    review_codes = set(facts["codes"])
    missing_review = sorted(holding_codes - review_codes)
    extra_review = sorted(review_codes - holding_codes)
    if missing_review or extra_review or facts["duplicates"]:
        audit.issue("review 覆盖不一致：持仓缺 %s；review 多出 %s；重复 %s。"
                    % (missing_review or "无", extra_review or "无", facts["duplicates"] or "无"))
    else:
        audit.ok("review 覆盖：%d 只持仓在 review 中均有且仅有一个【代码】段落，无缺漏、无重复。" % len(holdings))
    n_compared = facts["n_close"] + facts["n_ma"] + facts["n_dist"] + facts["n_daily"]
    if facts["close_mismatches"] or facts["ma_mismatches"] or facts["dist_mismatches"] or facts["daily_mismatches"]:
        audit.issue("review 行情数字与 verify 不一致：收盘 %s；MA233 %s；距 MA233 %s；单日 %s。"
                    % (facts["close_mismatches"] or "无", facts["ma_mismatches"] or "无",
                       facts["dist_mismatches"] or "无", facts["daily_mismatches"] or "无"))
    elif n_compared == 0:
        audit.issue("review 行情数字：未能从 review 文本解析出可核对数字（写法与自查正则不匹配），本项未核对，请人工检查。")
    else:
        audit.ok("review 行情数字：收盘 %d 处、MA233 %d 处、距 MA233 %d 处、单日涨跌 %d 处均与 verify 对上（容差内）。"
                 % (facts["n_close"], facts["n_ma"], facts["n_dist"], facts["n_daily"]))

    if signals_rows is None:
        audit.issue("buy_signals 文件不存在；第三节写「数据不足，未生成」。")
        audit.ok("buy_signals：文件不存在，未做 pending 核对。")
    else:
        bad = [r.get("code") for r in pending_rows if expected_date not in (r.get("recent_buy3") or "")]
        if bad:
            audit.issue("pending 行的 recent_buy3 未包含 %s：%s。" % (expected_date, "、".join(str(c) for c in bad)))
        dup = sorted({r.get("code") for r in pending_rows
                      if sum(1 for q in pending_rows if q.get("code") == r.get("code")) > 1})
        if dup:
            audit.issue("buy_signals pending 代码重复：%s。" % "、".join(dup))
        audit.ok("buy_signals：共 %d 行，class=pending 为 %d 只；%s。"
                 % (len(signals_rows), len(pending_rows),
                    "recent_buy3 均包含 %s" % expected_date if not bad else "部分行日期不一致（见上）"))

    ctx["stop_items"] = [(x, daily[str(x["code"])]) for x in holdings if x.get("stop_pending") is True]
    ctx["near_items"] = [(x, daily[str(x["code"])]) for x in holdings if abs(as_float(x["dist_pct"])) <= near_pct]
    ctx["drop_items"] = [(x, daily[str(x["code"])]) for x in holdings if daily[str(x["code"])] <= -drop_pct]
    ctx["loss_items"] = [(x, daily[str(x["code"])]) for x in holdings
                         if as_float(x.get("unreal")) is not None and as_float(x.get("unreal")) <= -loss_pct]

    diffs = facts["entry_basis_diffs"]
    if diffs:
        codes = [d[0] for d in diffs]
        examples = ["%s %s：review %s，verify.unreal %s（prev_entry_price=%s，exec_price=%s）"
                    % (c, n, fmt_pct(v), fmt_pct(u), fmt_num(pe), fmt_num(ex))
                    for c, n, v, u, pe, ex, _cl in sorted(diffs, key=lambda t: abs(t[2] - t[3]), reverse=True)[:3]]
        basis_loss = [(c, n, v) for c, n, v, _u, _pe, _ex, _cl in diffs if v <= -loss_pct]
        note = ("review「入场以来浮盈」用 prev_entry_price 计算，verify.unreal 对当日执行的 pending 用 exec_price；"
                "%d 只口径不同（%s）。原文保留，未改写。示例：%s。"
                % (len(diffs), "、".join(codes), "；".join(examples)))
        if basis_loss:
            note += (" 若按 review 口径，%s 会进入「浮亏≤-%g%%」清单；本报告使用 verify.unreal，未列入。"
                     % ("、".join("%s %s %s" % (c, n, fmt_pct(v)) for c, n, v in basis_loss), loss_pct))
        audit.issue(note)

    if facts["daily_label_mismatches"]:
        s = facts["daily_label_mismatches"][0]
        audit.issue("review 的「当日浮动」实际等于 verify.unreal（按执行价/入场价的浮盈），不是当日涨跌；"
                    "%d 处该标签与单日涨跌不一致。例：%s %s 标注 %s，单日实为 %s。"
                    % (len(facts["daily_label_mismatches"]), s[0], s[1], fmt_pct(s[2]), fmt_pct(s[3])))

    if non_holdings:
        counts = {}
        for st in non_holdings:
            k = str(st.get("prev_class", "unknown"))
            counts[k] = counts.get(k, 0) + 1
        audit.ok("verify 记录构成：%d 条 = 持仓 %d + 非持仓 %d（%s）；非持仓不进入持仓统计。"
                 % (len(verify), len(holdings), len(non_holdings),
                    "，".join("%s %d" % (k, v) for k, v in sorted(counts.items()))))

    if pending_rows:
        vcodes = {str(x["code"]) for x in verify}
        nc = [str(r.get("code")) for r in pending_rows if str(r.get("code")) not in vcodes]
        if nc:
            audit.issue("buy_signals 的 %d 只 pending 不在 verify JSON 覆盖范围内：%s；其行情数字只来自 buy_signals CSV。"
                        % (len(nc), "、".join(nc)))
        else:
            audit.ok("buy_signals pending 全部在 verify JSON 中有对应记录。")
    return ctx
