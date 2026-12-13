# -*- coding: utf-8 -*-
"""确认 ETF 份额字段:用 总市值/价格 反推份额,和候选字段比对。"""
import json
import urllib.parse
import urllib.request

UA = {"User-Agent": "Mozilla/5.0 Chrome/131", "Referer": "https://quote.eastmoney.com/"}


def g(url):
    r = urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=20)
    return json.loads(r.read().decode("utf-8", "replace"))


secids = "1.510300,1.510050,1.510500,1.159919,1.588000,0.159915,1.512100,1.510880"
qs = urllib.parse.urlencode({
    "fltt": 2, "invt": 2, "secids": secids,
    "fields": "f2,f3,f6,f12,f14,f18,f20,f21,f84,f85,f86,f62",
})
j = g("https://push2.eastmoney.com/api/qt/ulist.np/get?" + qs)
rows = (j.get("data") or {}).get("diff") or []
print("%-18s %-8s %10s %14s %14s %12s" % ("name", "code", "price", "mcap", "implied_shares", "f84"))
for d in rows:
    price, mcap = d.get("f2"), d.get("f20")
    implied = (mcap / price) if (price and mcap) else None
    print("%-18s %-8s %10s %14s %14s %12s" % (
        str(d.get("f14"))[:16], d.get("f12"), price, mcap,
        ("%.0f" % implied) if implied else "-", d.get("f84")))

# 单独用 stock/get 取更宽的字段,看有没有份额
qs = urllib.parse.urlencode({
    "secid": "1.510300",
    "fields": "f43,f57,f58,f84,f85,f86,f87,f88,f116,f117,f118,f119,f120,f121,f122,f167,f168,f169,f170,f171",
})
j = g("https://push2.eastmoney.com/api/qt/stock/get?" + qs)
print("\nstock/get 510300:", json.dumps(j.get("data"), ensure_ascii=False)[:500])
