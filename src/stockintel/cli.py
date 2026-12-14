"""统一命令行：stockintel build | review | doctor。"""

import argparse
import os
import sys
import traceback
from pathlib import Path

from .core.config import load_config, optional, require, resolve_under
from .core.crosscheck import REVIEW_BLOCK_RE
from .core.errors import BuildError
from .core.logging import BuildLogger
from .core.schema import load_buy_signals, load_review, load_verify
from .llm import review as rv
from .report.markdown import build_report

REPO_ROOT = Path(__file__).resolve().parents[2]


def cmd_build(args):
    log_path = REPO_ROOT / "logs" / "build.log"
    try:
        cfg = load_config(args.config)
        log_cfg = optional(cfg, "output.log")
        if log_cfg:
            log_path = resolve_under(REPO_ROOT, log_cfg)
    except BuildError:
        cfg = None
    logger = BuildLogger(log_path, "stockintel build")
    status = "FAILED"
    try:
        logger.info("step 1/6 读取配置: %s" % args.config)
        if cfg is None:
            cfg = load_config(args.config)
        if args.out:
            cfg.setdefault("output", {})["report"] = args.out
        date = str(require(cfg, "date", str))
        if len(date) != 8 or not date.isdigit():
            raise BuildError("config date must be YYYYMMDD, got %r" % date)
        expected = "%s-%s-%s" % (date[:4], date[4:6], date[6:])
        root = Path(str(require(cfg, "quant_root", str)))
        vp = resolve_under(root, require(cfg, "inputs.verify", str))
        rp = resolve_under(root, require(cfg, "inputs.review", str))
        sp = resolve_under(root, require(cfg, "inputs.buy_signals", str))
        logger.info("step 2/6 读取并校验 verify JSON: %s" % vp)
        verify = load_verify(vp, expected)
        logger.info("step 3/6 读取 review: %s" % rp)
        review_text = load_review(rp)
        logger.info("  blocks=%d" % len(REVIEW_BLOCK_RE.findall(review_text)))
        logger.info("step 4/6 读取 buy_signals: %s" % sp)
        rows, pending = load_buy_signals(sp)
        if rows is None:
            logger.warn("  buy_signals missing")
        logger.info("step 5/6 组装报告")
        report, report_path, _ = build_report(cfg, verify, review_text, rows, pending)
        logger.info("step 6/6 写入报告: %s" % report_path)
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(report, encoding="utf-8")
        if getattr(args, "html", False):
            from .report.html import markdown_to_html
            hp = report_path.with_suffix(".html")
            hp.write_text(markdown_to_html(report, "stockintel 日报 %s" % date), encoding="utf-8")
            logger.info("  html=%s" % hp)
        status = "OK"
        return 0
    except BuildError as exc:
        logger.error("BUILD STOPPED: %s" % exc)
        logger.error("No report was written for this run.")
        return 1
    except Exception:
        logger.error("UNEXPECTED ERROR:\n%s" % traceback.format_exc())
        return 1
    finally:
        logger.close(status)


def cmd_review(args):
    results_dir = os.environ.get("STOCKINTEL_RESULTS_DIR", str(REPO_ROOT / "data"))
    verify_path = args.verify
    if verify_path is None:
        if not args.date:
            print("--date is required when --verify is not given", file=sys.stderr)
            return 2
        verify_path = os.path.join(results_dir, "verify_%s.json" % args.date)
    stocks_all = rv.load_verify(verify_path)
    date = str(args.date or (stocks_all[0].get("data_date", "") if stocks_all else "")).replace("-", "")
    if len(date) != 8:
        print("cannot determine date (need YYYYMMDD)", file=sys.stderr)
        return 2
    if args.stocks:
        wanted = [c.strip() for c in args.stocks.split(",") if c.strip()]
        by_code = {s.get("code"): s for s in stocks_all}
        missing = [c for c in wanted if c not in by_code]
        if missing:
            print("codes not in verify file: %s" % ",".join(missing), file=sys.stderr)
            return 2
        stocks = [by_code[c] for c in wanted]
    else:
        stocks = [s for s in stocks_all if s.get("holding_now")]
    if not stocks:
        print("no stocks selected", file=sys.stderr)
        return 1
    out_path = args.out or os.path.join(results_dir, "review_%s.md" % date)
    batches = [stocks[i:i + args.batch_size] for i in range(0, len(stocks), args.batch_size)]
    print("date=%s stocks=%d batches=%d model=%s" % (date, len(stocks), len(batches), args.model))
    sections, total = [], 0.0
    for bi, batch in enumerate(batches, 1):
        prompt = rv.build_prompt(batch, date)
        if args.dry_run:
            print("===== batch %d prompt =====" % bi)
            print(prompt)
            continue
        out, el = rv.call_model(prompt, args.model)
        total += el
        sections.append(out)
    if args.dry_run:
        return 0
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(rv.render_review(sections, date, args.model, len(stocks), verify_path, total, len(batches)))
    print("wrote %s (%.1fs model time)" % (out_path, total))
    return 0


def cmd_doctor(_args):
    ok = True
    print("python %s" % sys.version.split()[0])
    if sys.version_info < (3, 10):
        print("  FAIL need Python 3.10+")
        ok = False
    import importlib.metadata
    import importlib.util
    if importlib.util.find_spec("akshare") is not None:
        try:
            ver = importlib.metadata.version("akshare")
        except importlib.metadata.PackageNotFoundError:
            ver = "unknown"
        print("akshare %s (optional data layer: available)" % ver)
    else:
        print("akshare missing (optional; pip install stockintel[data])")
    from shutil import which
    print("opencode %s" % ("found" if which("opencode") else "missing (needed only for review)"))
    return 0 if ok else 1


def cmd_market(args):
    import json
    from .data import history
    from .data.market import collect
    from .core.errors import DataUnavailable
    date = args.date
    iso = "%s-%s-%s" % (date[:4], date[4:6], date[6:])
    try:
        facts = collect(date)
    except DataUnavailable as exc:
        print("MARKET STOPPED: %s" % exc, file=sys.stderr)
        return 3
    snap = {"date": iso}
    for f in history.FIELDS:
        if f in facts and facts[f].get("data_date") == iso:
            snap[f] = facts[f]["value"]
    rows = history.append(snap) if len(snap) > 1 else history.load()
    history.merge_into(facts, rows, iso)
    out = Path(args.out or REPO_ROOT / "data" / ("market_%s.json" % date))
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(facts, ensure_ascii=False, indent=1), encoding="utf-8")
    print("wrote %s fields=%s errors=%d" % (out, sorted(k for k in facts if k != "errors"), len(facts["errors"])))
    return 0


def cmd_position(args):
    import json
    from .data.position import collect
    from .core.errors import DataUnavailable
    codes = [c.strip() for c in args.codes.split(",") if c.strip()]
    iso = "%s-%s-%s" % (args.date[:4], args.date[4:6], args.date[6:])
    try:
        facts = collect(codes, iso)
    except DataUnavailable as exc:
        print("POSITION STOPPED: %s" % exc, file=sys.stderr)
        return 3
    out = Path(args.out or REPO_ROOT / "data" / ("position_%s.json" % args.date))
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(facts, ensure_ascii=False, indent=1), encoding="utf-8")
    print("wrote %s cats=%s errors=%d" % (out, sorted(k for k in facts if k != "errors"), len(facts["errors"])))
    return 0


def cmd_watch(args):
    import json
    from .data.watch import collect
    from .core.errors import DataUnavailable
    iso = "%s-%s-%s" % (args.date[:4], args.date[4:6], args.date[6:])
    try:
        facts = collect(iso)
    except DataUnavailable as exc:
        print("WATCH STOPPED: %s" % exc, file=sys.stderr)
        return 3
    out = Path(args.out or REPO_ROOT / "data" / ("watch_%s.json" % args.date))
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(facts, ensure_ascii=False), encoding="utf-8")
    print("wrote %s indices=%d errors=%d" % (out, len(facts["series"]), len(facts["errors"])))
    return 0


def add_review_args(p):
    p.add_argument("--verify", default=None)
    p.add_argument("--date", default=None)
    p.add_argument("--stocks", default=None)
    p.add_argument("--model", default=rv.DEFAULT_MODEL)
    p.add_argument("--batch-size", type=int, default=rv.BATCH_SIZE)
    p.add_argument("--out", default=None)
    p.add_argument("--dry-run", action="store_true")


def main(argv=None):
    ap = argparse.ArgumentParser(prog="stockintel")
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build", help="组装日报（纯组装，不调模型）")
    b.add_argument("--config", default=str(REPO_ROOT / "config.yaml"))
    b.add_argument("--out", default=None)
    b.add_argument("--html", action="store_true", help="同时输出单文件 HTML")
    b.set_defaults(func=cmd_build)
    r = sub.add_parser("review", help="LLM 文字复盘（只写文字）")
    add_review_args(r)
    r.set_defaults(func=cmd_review)
    m = sub.add_parser("market", help="采集市场环境事实（需 akshare）")
    m.add_argument("--date", required=True, help="YYYYMMDD")
    m.add_argument("--out", default=None)
    m.set_defaults(func=cmd_market)
    ps = sub.add_parser("position", help="采集持仓排雷事实（需 akshare）")
    ps.add_argument("--date", required=True)
    ps.add_argument("--codes", required=True)
    ps.add_argument("--out", default=None)
    ps.set_defaults(func=cmd_position)
    w = sub.add_parser("watch", help="采集明日观察所需指数日线（需 akshare）")
    w.add_argument("--date", required=True)
    w.add_argument("--out", default=None)
    w.set_defaults(func=cmd_watch)
    d = sub.add_parser("doctor", help="环境自检")
    d.set_defaults(func=cmd_doctor)
    args = ap.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
