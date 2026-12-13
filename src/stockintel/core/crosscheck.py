"""review 文字与 verify 数字的交叉核对（只用于「待核对」，不改写原文）。"""

import re

from .metrics import as_float, daily_pct

REVIEW_BLOCK_RE = re.compile(r"^【(\d{6})】", re.MULTILINE)


def review_facts(review_text, holdings):
    by_code = {str(x["code"]): x for x in holdings}
    matches = list(REVIEW_BLOCK_RE.finditer(review_text))
    codes = [m.group(1) for m in matches]
    facts = {
        "codes": codes,
        "duplicates": sorted({c for c in codes if codes.count(c) > 1}),
        "daily_label_mismatches": [],
        "entry_basis_diffs": [],
        "close_mismatches": [],
        "ma_mismatches": [],
        "dist_mismatches": [],
        "daily_mismatches": [],
        "n_close": 0,
        "n_ma": 0,
        "n_dist": 0,
        "n_daily": 0,
    }
    parsed = {}
    for idx, match in enumerate(matches):
        end = matches[idx + 1].start() if idx + 1 < len(matches) else len(review_text)
        parsed.setdefault(match.group(1), review_text[match.end():end])
    for code, block in parsed.items():
        stock = by_code.get(code)
        if stock is None:
            continue
        close = as_float(stock.get("close"))
        ma233 = as_float(stock.get("ma233"))
        dist = as_float(stock.get("dist_pct"))
        unreal = as_float(stock.get("unreal"))
        day = daily_pct(stock)

        match = re.search(r"收盘\s*([0-9]+(?:\.[0-9]+)?)", block)
        if match:
            facts["n_close"] += 1
            if close is not None and abs(float(match.group(1)) - close) > 0.005:
                facts["close_mismatches"].append((code, match.group(1), close))

        match = re.search(r"MA233（([0-9]+(?:\.[0-9]+)?)）", block) or re.search(
            r"MA233\s+([0-9]+(?:\.[0-9]+)?)\s*(?:上方|下方)", block
        )
        if match:
            facts["n_ma"] += 1
            if ma233 is not None and abs(float(match.group(1)) - ma233) > 0.02:
                facts["ma_mismatches"].append((code, match.group(1), round(ma233, 2)))

        match = re.search(r"MA233（[0-9.]+）\s*(上方|下方)\s*(-?[0-9]+(?:\.[0-9]+)?)%", block) or re.search(
            r"MA233\s*(?:[0-9]+(?:\.[0-9]+)?\s*)?(上方|下方)\s*(-?[0-9]+(?:\.[0-9]+)?)%", block
        )
        if match:
            facts["n_dist"] += 1
            if dist is not None:
                signed = abs(float(match.group(2))) if match.group(1) == "上方" else -abs(float(match.group(2)))
                if abs(signed - dist) > 0.06:
                    facts["dist_mismatches"].append((code, match.group(0), dist))

        for match in re.finditer(r"单日\s*([+-]?[0-9]+(?:\.[0-9]+)?)%", block):
            facts["n_daily"] += 1
            if abs(float(match.group(1)) - day) > 0.06:
                facts["daily_mismatches"].append((code, match.group(1), round(day, 2)))

        claims = []
        for match in re.finditer(r"入场以来\s*[^0-9+\-]{0,6}([+-]?[0-9]+(?:\.[0-9]+)?)%", block):
            claims.append((float(match.group(1)), match.group(0)))
        for match in re.finditer(r"(?:浮盈|浮亏)[^0-9+\-]{0,12}([+-]?[0-9]+(?:\.[0-9]+)?)%", block):
            claims.append((float(match.group(1)), match.group(0)))
        if claims and unreal is not None:
            value, claim = max(claims, key=lambda item: abs(item[0] - unreal))
            if abs(value - unreal) > 0.06:
                facts["entry_basis_diffs"].append(
                    (code, str(stock.get("name")), value, unreal,
                     as_float(stock.get("prev_entry_price")), as_float(stock.get("exec_price")),
                     claim)
                )

        match = re.search(r"当日浮动\s*([+-]?[0-9]+(?:\.[0-9]+)?)%", block)
        if match and abs(float(match.group(1)) - day) > 0.06:
            facts["daily_label_mismatches"].append(
                (code, str(stock.get("name")), float(match.group(1)), round(day, 2), unreal)
            )
    facts["mismatches_count"] = (
        len(facts["close_mismatches"])
        + len(facts["ma_mismatches"])
        + len(facts["dist_mismatches"])
        + len(facts["daily_mismatches"])
    )
    return facts
