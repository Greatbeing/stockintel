"""「零、市场环境」一节：仅当 ctx 含 market 时渲染，否则返回空（不影响 v1 golden）。"""

import json
from pathlib import Path

from ..analysis.market_state import date_checks, score_market
from ..core.config import optional, require, resolve_under
from ..core.metrics import fmt_num


def attach_market(ctx):
    """cfg.inputs.market 指向 market facts JSON；缺失则跳过，文件坏则写入待核对。"""
    cfg = ctx["cfg"]
    rel = optional(cfg, "inputs.market")
    if not rel:
        return ctx
    path = resolve_under(Path(str(require(cfg, "quant_root", str))), rel)
    audit = ctx["audit"]
    if not path.is_file():
        audit.issue("市场环境：文件不存在 %s；第零节写「数据不足」。" % path.name)
        ctx["market"] = {"missing": True, "path": path}
        return ctx
    facts = json.loads(path.read_text(encoding="utf-8"))
    date_checks(facts, ctx["expected_date"], audit)
    for err in facts.get("errors") or []:
        audit.issue("市场环境取数失败：%s" % err)
    ctx["market"] = {"facts": facts, "score": score_market(facts), "path": path}
    return ctx


def market(ctx):
    m = ctx.get("market")
    if not m:
        return []
    lines = ["## 零、市场环境", ""]
    if m.get("missing"):
        return lines + ["数据不足，未生成。", ""]
    s = m["score"]
    lines += [
        "> 分数为当前值在历史样本中的分位（0–100），不是概率、不是预测；来源 `%s`。" % m["path"].name, "",
        "- 状态标签：**%s**（规则：情绪综合分与宽度分阈值，见 METHODOLOGY）" % s["regime"],
        "- 情绪综合分：%s（覆盖维度 %s）" % (fmt_num(s["composite"], 0), s["coverage"]),
        "- 股债性价比 ERP：%s（1/中位PE − 10Y）" % (fmt_num(s["erp"]) + "%" if s["erp"] is not None else "—"),
        "",
        "| 维度 | 分位分 | 标签 | 说明 |",
        "|---|---:|---|---|",
    ]
    for d in s["dims"].values():
        lines.append("| %s | %s | %s | %s |" % (d["name"], fmt_num(d["score"], 0), d["label"],
                                                 "；".join(d["reasons"]) or "—"))
    return lines + [""]
