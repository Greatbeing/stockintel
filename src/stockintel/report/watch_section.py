"""「五、明日观察」：仅当 cfg.inputs.watch 存在时渲染。只列确定性条件项。

watch facts：{"series": {名称: [[date, close], ...]}, "source": ..., "errors": [...]}
"""

import json
from pathlib import Path

from ..analysis.watch import conditions, describe
from ..core.config import optional, require, resolve_under


def attach_watch(ctx):
    rel = optional(ctx["cfg"], "inputs.watch")
    if not rel:
        return ctx
    path = resolve_under(Path(str(require(ctx["cfg"], "quant_root", str))), rel)
    audit = ctx["audit"]
    if not path.is_file():
        audit.issue("明日观察：文件不存在 %s；该节写「数据不足」。" % path.name)
        ctx["watch"] = {"missing": True}
        return ctx
    facts = json.loads(path.read_text(encoding="utf-8"))
    for err in facts.get("errors") or []:
        audit.issue("明日观察取数失败：%s" % err)
    conds = conditions(facts.get("series") or {})
    for name in {c["name"]: c["date"] for c in conds}.items():
        audit.require_date("明日观察·%s" % name[0], name[1], ctx["expected_date"])
    ctx["watch"] = {"conds": conds, "source": facts.get("source", "?")}
    return ctx


def watch(ctx):
    w = ctx.get("watch")
    if not w:
        return []
    lines = ["## 五、明日观察", ""]
    if w.get("missing") or not w["conds"]:
        return lines + ["数据不足，未生成。", ""]
    lines += ["> 以下只是确定性条件项（均线点位与距收盘幅度），不是预测；来源：%s。" % w["source"], ""]
    lines += ["- %s" % describe(c) for c in w["conds"]]
    return lines + [""]
