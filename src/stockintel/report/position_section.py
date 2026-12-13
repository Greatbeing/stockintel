"""「四之二、持仓排雷与行业位置」：仅当 cfg.inputs.position 存在时渲染。"""

import json
from pathlib import Path

from ..analysis.position import CATEGORIES, industry_position, redflags
from ..core.config import optional, require, resolve_under
from ..core.metrics import fmt_pct

CAT_NAMES = {"st": "ST/退市风险", "pledge": "股权质押", "unlock": "限售解禁", "forecast": "业绩预亏"}


def attach_position(ctx):
    rel = optional(ctx["cfg"], "inputs.position")
    if not rel:
        return ctx
    path = resolve_under(Path(str(require(ctx["cfg"], "quant_root", str))), rel)
    audit = ctx["audit"]
    if not path.is_file():
        audit.issue("持仓排雷：文件不存在 %s；该节写「数据不足」。" % path.name)
        ctx["position"] = {"missing": True}
        return ctx
    facts = json.loads(path.read_text(encoding="utf-8"))
    codes = [str(x["code"]) for x in ctx["holdings"]]
    for cat in CATEGORIES + ("industry",):
        if facts.get(cat):
            audit.require_date("持仓排雷·%s" % cat, facts[cat].get("data_date"), ctx["expected_date"])
    for err in facts.get("errors") or []:
        audit.issue("持仓排雷取数失败：%s" % err)
    hits, uncovered = redflags(codes, facts, ctx["expected_date"])
    if uncovered:
        audit.issue("持仓排雷未覆盖类别：%s（未覆盖 ≠ 无风险）。" % "、".join(CAT_NAMES[c] for c in uncovered))
    ctx["position"] = {"hits": hits, "uncovered": uncovered,
                       "industry": industry_position(codes, facts), "path": path}
    return ctx


def position(ctx):
    p = ctx.get("position")
    if not p:
        return []
    lines = ["## 四之二、持仓排雷与行业位置", ""]
    if p.get("missing"):
        return lines + ["数据不足，未生成。", ""]
    names = {str(x["code"]): x["name"] for x in ctx["holdings"]}
    lines += ["> 规则命中只是提醒，不是买卖建议；每条附来源与数据日期。来源 `%s`。" % p["path"].name, "",
              "### 排雷命中", ""]
    rows = [(c, h) for c, hs in p["hits"].items() for h in hs]
    if rows:
        lines += ["| 代码 | 名称 | 类别 | 触发 | 来源 | 数据日期 |", "|---|---|---|---|---|---|"]
        lines += ["| %s | %s | %s | %s | %s | %s |" % (c, names.get(c, ""), CAT_NAMES[h["cat"]], h["text"],
                                                     h["source"], h["data_date"]) for c, h in rows]
    else:
        lines.append("- 已覆盖类别内无命中。")
    if p["uncovered"]:
        lines.append("- 未覆盖类别：%s（未覆盖不等于无风险）。" % "、".join(CAT_NAMES[c] for c in p["uncovered"]))
    lines += ["", "### 行业位置（申万一级，20 日表现排名）", ""]
    ind = p["industry"]
    if not ind:
        return lines + ["数据不足。", ""]
    lines += ["| 代码 | 名称 | 行业 | 1日 | 5日 | 20日 | 20日排名 | 位置 |", "|---|---|---|---:|---:|---:|---:|---|"]
    for c, v in ind.items():
        lines.append("| %s | %s | %s | %s | %s | %s | %d/%d | %s |" % (
            c, names.get(c, ""), v["industry"], fmt_pct(v["d1"]), fmt_pct(v["d5"]), fmt_pct(v["d20"]),
            v["rank20"], v["n"], v["wind"]))
    return lines + ["", "说明：顺风/逆风只描述行业 20 日相对强弱的三分位，不是预测。", ""]
