"""Self-contained, offline view of the same reviewed evidence as the five-sheet report."""

import base64
import hashlib
from html import escape
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory

from records import check


ASSETS = Path(__file__).resolve().parents[1] / "assets"
MARKER = '<script type="application/json" id="report">'


def _applications(report):
    rows = report.get("applications")
    if rows is None and report.get("platformSummary"):
        # Extended workbooks carry one line per application in columns N–S.
        rows = []
        for order in report["orders"]:
            n = int(order[12] or 0)
            if not n:
                continue
            cols = [str(value or "").split("\n") for value in order[13:19]]
            check(len(cols) == 6 and all(len(col) == n for col in cols), "同单多次申请的明细不齐全")
            for aid, created, shipped, reason, status, collected in zip(*cols):
                kind = status.split("，", 1)[0]
                rows.append([aid, order[0], created, status, reason, shipped, kind, collected])
        check(len(rows) == report["platformSummary"][-1][1], "申请张数不一致")
    if rows is None:
        return None
    valid = {r[0] for r in report["orders"]}
    ids = set()
    for row in rows:
        check(len(row) == 8 and all(isinstance(v, str) for v in row), "平台申请列格式异常")
        check(row[0] and row[0] not in ids and row[1] in valid, "售后单号重复或找不到对应订单")
        ids.add(row[0])
    return sorted(rows, key=lambda r: (r[2], r[0]), reverse=True)


def _normalize(report):
    data = dict(report)
    data["applications"] = _applications(report)
    check(all(isinstance(r[0], str) for r in data["orders"]), "订单号须保留文本格式")
    return data


def _payload(report):
    if "products" in report:
        data = dict(report, products=[_normalize(r) for r in report["products"]])
    else:
        data = _normalize(report)
    # Keep text LITERAL even for chat content that looks like HTML or a script tag.
    return json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(",", ":")).replace(
        "&", r"\u0026"
    ).replace("<", r"\u003c").replace(">", r"\u003e")


def _render(report):
    template = (ASSETS / "dashboard.html").read_text(encoding="utf-8")
    css = (ASSETS / "dashboard.css").read_text(encoding="utf-8")
    js = (ASSETS / "dashboard.js").read_text(encoding="utf-8")
    if "products" in report:
        css += "\n" + (ASSETS / "compare.css").read_text(encoding="utf-8")
        js += "\n" + (ASSETS / "compare.js").read_text(encoding="utf-8")
    digest = base64.b64encode(hashlib.sha256(js.encode("utf-8")).digest()).decode("ascii")
    title = escape(f"{report['shop']} · {report['goods']} · 售后分析")
    page = template.replace("@@SCRIPT_HASH@@", digest).replace("@@CSS@@", css).replace("@@JS@@", js)
    prefix, suffix = page.split("@@REPORT@@")
    return prefix.replace("@@TITLE@@", title) + _payload(report) + suffix


def verify_html(path, report):
    page = path.read_text(encoding="utf-8")
    check(page.count(MARKER) == 1 and page.endswith("</html>\n"), "HTML 页面不完整")
    embedded = page.split(MARKER, 1)[1].split("</script>", 1)[0]
    check(embedded == _payload(report), "HTML 报告数据与核验结果不一致")
    check(page == _render(report), "报告模板或脚本已变化，请使用原版本核验")
    for r in report.get("products", [report]):
        print(r["goods"], "HTML 核验通过，订单", len(r["orders"]),
              "会话", r["info"][4][1], "问题会话", r["info"][3][1], flush=True)


def export_html(path, report):
    check(not path.exists(), "报告已存在，请选择新的输出目录")
    path.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=path.parent) as tmp:
        staged = Path(tmp) / "report.html"
        staged.write_text(_render(report), encoding="utf-8", newline="\n")
        verify_html(staged, report)
        os.link(staged, path)
    print("交付文件", path, flush=True)
