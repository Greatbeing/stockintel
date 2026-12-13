# -*- coding: utf-8 -*-
"""东财可用性复测 + ETF 份额接口探测。结果写文件,控制台只打 ASCII 摘要。"""
import json
import time
import urllib.parse
import urllib.request

UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/131 Safari/537.36",
      "Referer": "https://quote.eastmoney.com/"}
out = {}


def get(url, timeout=20):
    t0 = time.time()
    try:
        r = urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=timeout)
        body = r.read()
        return {"status": r.status, "bytes": len(body), "ms": int((time.time() - t0) * 1000),
                "body": body}
    except Exception as e:
        return {"status": "ERR", "err": "%s: %s" % (type(e).__name__, str(e)[:90]),
                "ms": int((time.time() - t0) * 1000), "body": b""}


def record(name, res, sample_keys=None, sample=None):
    item = {k: v for k, v in res.items() if k != "body"}
    if sample_keys:
        item["keys"] = sample_keys
    if sample is not None:
        item["sample"] = sample
    out[name] = item
    print("%-28s %-5s %8sB %6sms %s" % (name, item.get("status"), item.get("bytes", 0),
                                        item.get("ms", 0), item.get("err", "")))


# 1) 基础连通性:push2 clist 三页
ok = 0
for pn in (1, 2, 3):
    qs = urllib.parse.urlencode({
        "pn": pn, "pz": 100, "po": 1, "np": 1, "fltt": 2, "invt": 2, "fid": "f12",
        "fs": "m:0+t:6,m:0+t:80,m:1+t:2,m:1+t:23",
        "fields": "f2,f3,f6,f9,f23,f100,f12,f14",
    })
    r = get("https://push2.eastmoney.com/api/qt/clist/get?" + qs)
    ok += 1 if r["status"] == 200 else 0
    record("push2_clist_p%d" % pn, r)

# 2) 涨跌停池
r = get("https://push2ex.eastmoney.com/getTopicZTPool?ut=7eea3edcaed734bea9cbfc24409ed989"
        "&dpt=wz.ztzt&Pageindex=0&pagesize=5&sort=fbt%3Aasc&date=20261211")
record("push2ex_ztpool", r)

# 3) datacenter:两融
qs = urllib.parse.urlencode({"reportName": "RPTA_RZRQ_LSHJ", "columns": "ALL", "source": "WEB",
                             "client": "WEB", "sortColumns": "DIM_DATE", "sortTypes": -1,
                             "pageNumber": 1, "pageSize": 2})
r = get("https://datacenter-web.eastmoney.com/api/data/v1/get?" + qs)
record("datacenter_margin", r)

# 4) datacenter:中美国债收益率
qs = urllib.parse.urlencode({"type": "RPTA_WEB_TREASURYYIELD", "sty": "ALL", "st": "SOLAR_DATE",
                             "sr": -1, "token": "894050c76af8597a853f5b408b759f5d",
                             "p": 1, "ps": 2, "pageNo": 1, "pageNum": 1})
r = get("https://datacenter.eastmoney.com/api/data/get?" + qs)
record("datacenter_yield", r)

# 5) ETF 列表(股票型 ETF) + 份额字段候选 f84/f85/f86
etf_fs = "b:MK0021,b:MK0022,b:MK0023,b:MK0024"
fields = "f2,f3,f6,f12,f14,f18,f84,f85,f86,f20,f21,f62"
qs = urllib.parse.urlencode({"pn": 1, "pz": 5, "po": 1, "np": 1, "fltt": 2, "invt": 2,
                             "fid": "f3", "fs": etf_fs, "fields": fields})
r = get("https://push2.eastmoney.com/api/qt/clist/get?" + qs)
sample = None
keys = None
if r["status"] == 200:
    try:
        j = json.loads(r["body"].decode("utf-8", "replace"))
        data = (j.get("data") or {})
        diff = data.get("diff") or []
        keys = {"total": data.get("total"), "rows": len(diff)}
        sample = diff[0] if diff else None
    except Exception as e:
        keys = {"parse_error": str(e)[:80]}
record("etf_list", r, keys, sample)

# 6) ETF 日线(份额可能藏在 kline 之外)
r = get("https://push2his.eastmoney.com/api/qt/stock/kline/get?secid=1.510300"
        "&fields1=f1,f2,f3,f4,f5,f6&fields2=f51,f52,f53,f54,f55,f56,f57,f58"
        "&klt=101&fqt=1&beg=20260101&end=20500101&lmt=5")
record("etf_kline", r)

# 7) ETF 份额/规模候选 reportName
candidates = [
    "RPT_FUND_ETF_SHARES", "RPT_ETF_SHARE", "RPT_FUND_SHARES", "RPT_FUND_ETF_LIST",
    "RPT_FUND_ETF_INFO", "RPT_ETF_DAILY", "RPT_FUND_ETF_DAILY",
]
for name in candidates:
    qs = urllib.parse.urlencode({"reportName": name, "columns": "ALL", "source": "WEB",
                                 "client": "WEB", "pageNumber": 1, "pageSize": 1})
    r = get("https://datacenter-web.eastmoney.com/api/data/v1/get?" + qs)
    okflag = False
    detail = ""
    if r["status"] == 200:
        try:
            j = json.loads(r["body"].decode("utf-8", "replace"))
            okflag = bool(j.get("success")) and bool(j.get("result"))
            detail = "success=%s msg=%s" % (j.get("success"), str(j.get("message"))[:40])
            if okflag:
                first = (j["result"].get("data") or [{}])[0]
                detail += " fields=%s" % list(first.keys())[:12]
        except Exception as e:
            detail = "parse:" + str(e)[:40]
    record("report_" + name, r)
    out["report_" + name]["ok"] = okflag
    out["report_" + name]["detail"] = detail

json.dump(out, open("em_probe2.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
print("\nsaved em_probe2.json")
