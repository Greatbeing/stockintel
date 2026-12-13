"""单文件自包含 HTML 日报：由 Markdown 日报转换，零依赖、无外部请求。

只支持本项目日报用到的语法：标题、列表、表格、引用、粗体、行内代码、段落。
"""

import html
import re

CSS = """body{font:15px/1.65 -apple-system,'PingFang SC','Microsoft YaHei',sans-serif;max-width:980px;margin:2em auto;padding:0 1em;color:#1f2328;background:#fbfaf7}
h1{border-bottom:2px solid #c0392b;padding-bottom:.3em}h2{margin-top:1.8em;border-left:4px solid #c0392b;padding-left:.5em}
table{border-collapse:collapse;width:100%;margin:.8em 0;font-size:14px}th,td{border:1px solid #d0d7de;padding:4px 8px}th{background:#f3efe6}
td.r{text-align:right;font-variant-numeric:tabular-nums}blockquote{margin:.8em 0;padding:.4em 1em;background:#f3efe6;border-left:4px solid #b8a98a;color:#57606a}
code{background:#eee;padding:0 4px;border-radius:3px}.neg{color:#1a7f37}.pos{color:#cf222e}
footer{margin-top:3em;font-size:12px;color:#6e7781}"""


def _inline(text):
    t = html.escape(text)
    t = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", t)
    t = re.sub(r"`(.+?)`", r"<code>\1</code>", t)
    t = re.sub(r"(?<![\w.])(\+\d+(?:\.\d+)?%)", r'<span class="pos">\1</span>', t)
    t = re.sub(r"(?<![\w.])(-\d+(?:\.\d+)?%)", r'<span class="neg">\1</span>', t)
    return t


def _row(line):
    return [c.strip() for c in line.strip().strip("|").split("|")]


def markdown_to_html(md, title="stockintel 日报"):
    out, lines, i = [], md.splitlines(), 0
    while i < len(lines):
        line = lines[i]
        s = line.strip()
        if not s:
            i += 1
            continue
        m = re.match(r"^(#{1,4})\s+(.*)", s)
        if m:
            n = len(m.group(1))
            out.append("<h%d>%s</h%d>" % (n, _inline(m.group(2)), n))
            i += 1
            continue
        if s.startswith("|") and i + 1 < len(lines) and re.match(r"^\|[-:| ]+\|$", lines[i + 1].strip()):
            aligns = ["r" if c.endswith(":") else "" for c in _row(lines[i + 1])]
            out.append("<table><thead><tr>%s</tr></thead><tbody>" % "".join("<th>%s</th>" % _inline(c) for c in _row(s)))
            i += 2
            while i < len(lines) and lines[i].strip().startswith("|"):
                cells = _row(lines[i])
                out.append("<tr>%s</tr>" % "".join(
                    '<td class="%s">%s</td>' % (aligns[k] if k < len(aligns) else "", _inline(c)) for k, c in enumerate(cells)))
                i += 1
            out.append("</tbody></table>")
            continue
        if s.startswith(">"):
            buf = []
            while i < len(lines) and lines[i].strip().startswith(">"):
                buf.append(_inline(lines[i].strip().lstrip(">").strip()))
                i += 1
            out.append("<blockquote>%s</blockquote>" % "<br>".join(buf))
            continue
        if re.match(r"^(\s*)([-*]|\d+\.)\s+", line):
            tag = "ol" if re.match(r"^\s*\d+\.", line) else "ul"
            out.append("<%s>" % tag)
            while i < len(lines) and re.match(r"^(\s*)([-*]|\d+\.)\s+", lines[i]):
                item = re.sub(r"^(\s*)([-*]|\d+\.)\s+", "", lines[i])
                indent = len(lines[i]) - len(lines[i].lstrip())
                out.append('<li style="margin-left:%dem">%s</li>' % (indent // 2, _inline(item)))
                i += 1
            out.append("</%s>" % tag)
            continue
        out.append("<p>%s</p>" % _inline(s))
        i += 1
    return ("<!doctype html><html lang=\"zh-CN\"><head><meta charset=\"utf-8\">"
            "<meta name=\"viewport\" content=\"width=device-width,initial-scale=1\">"
            "<title>%s</title><style>%s</style></head><body>%s"
            "<footer>stockintel · 数字均由确定性代码计算并自查；LLM 只写文字；不构成投资建议。</footer>"
            "</body></html>\n") % (html.escape(title), CSS, "\n".join(out))
