"""Review, export and validate PDD reports in an isolated job folder."""

import argparse
from collections import Counter, defaultdict
from datetime import date, timedelta
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile
from records import check, fingerprint, parse, review, write
from report import build
from comparison import combine, period_bounds
from html_report import export_html, verify_html


def output_name(report, ext="xlsx"):
    shop = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", report["shop"]).strip(" .")
    return f"{shop}-{report['goods']}-售后分析.{ext}"


def verify(path, r):
    import openpyxl

    with ZipFile(path) as z:
        check(not z.testzip(), "Excel 压缩包受损")
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    try:
        check(wb.sheetnames == ["统计汇总", "售后分析", "订单明细", "全部聊天记录", "问题分类"], "工作表不符")
        s = list(wb.worksheets[0].values)
        for tab, key in zip(wb.worksheets[1:], ["sales", "orders", "chat", "issues"]):
            n = 0
            for i, row in enumerate(tab.iter_rows(min_row=6), 6):
                if all(cell.value is None for cell in row):
                    continue
                n += 1
                check(n <= len(r[key]), tab.title + " 存在额外记录")
                want = r[key][n - 1]
                check(len(row) >= len(want), tab.title + " 数据列缺失")
                for col, (cell, v) in enumerate(zip(row, want), 1):
                    x = cell.value
                    check(
                        cell.data_type != "e"
                        and (
                            x == v
                            or (x is None and v == "")
                            or (isinstance(v, float) and isinstance(x, (int, float)) and abs(x - v) < 0.0001)
                        ),
                        f"{tab.title} 第{i}行第{col}列与源数据不一致",
                    )
            check(n == len(r[key]), tab.title + " 行数不一致")
        for j, v in enumerate(r["info"], 11):
            check(tuple(v) == s[j][3:5], "复核项目不一致")
        for j, v in enumerate(r["status"], 11):
            check(tuple(v) == s[j][:2], "订单状态不一致")
        pos = max(21, 13 + len(r["status"]))
        for key in ("topics", "requests", "events"):
            for j, v in enumerate(r[key], pos):
                check(s[j][:5] == tuple(v + [sum(v[1:])]), key + " 分类汇总不一致")
            pos += 2 + max(1, len(r[key]))
    finally:
        wb.close()
    check([list(s[5+j][:7]) for j in range(3)] == r["summary"], "Excel 汇总与报告不一致")
    check_report(r)
    print(r["goods"], "核验通过", r["summary"][-1], "问题会话", r["info"][3][1], path, flush=True)


def check_report(r):
    """Reconcile evidence across the report independently of its presentation."""
    orders = {x[0]: x for x in r["orders"]}
    check(len(orders) == len(r["orders"]), "重复订单")
    flags = {}
    byorder = defaultdict(set)
    bycid = defaultdict(set)
    msgs = set()
    for row in r["chat"]:
        cid = row[0]
        k = (cid, row[9])
        check(k not in msgs and flags.setdefault(cid, row[7]) == row[7], "消息重复或会话标记不一致")
        msgs.add(k)
        for sn in set((row[5] or "").splitlines() + (row[11] or "").splitlines()):
            check(sn in orders, "消息关联了本款订单表外的订单")
            byorder[sn].add(k)
            bycid[cid].add(sn)
    check(all(row[6] == len(byorder.get(o, ())) for o, row in orders.items()), "订单消息数不一致")
    check(len(flags) == r["info"][4][1] and len(msgs) == r["info"][5][1], "会话或消息数量不一致")
    check(len(r["sales"]) == len({x[0] for x in r["sales"]}), "售后会话重复")
    check({row[0] for row in r["sales"]} == {i for i, v in flags.items() if v != "否"}, "售后会话有漏项")
    for key, ic, oc in [("sales", 0, 3), ("issues", 1, 2)]:
        for row in r[key]:
            check(row[oc] == ("\n".join(sorted(bycid.get(row[ic], ()))) or "未匹配"), key + " 订单集合不一致")
    issue_keys = set()
    stats = defaultdict(Counter)
    for row in r["issues"]:
        topic, cid = row[:2]
        check((topic, cid) not in issue_keys, "相同会话的问题被重复统计")
        issue_keys.add((topic, cid))
        check(row[9] and all((cid, mid) in msgs for mid in row[9].splitlines()), "无法回查问题证据")
        stats[topic][2 if cid not in bycid else int(row[5].endswith("混聊"))] += 1
    check(len({x[1] for x in issue_keys}) == r["info"][3][1], "问题会话数不符")
    check(
        {x[0]: x[1:] for x in r["topics"]} == {k: [v[i] for i in range(3)] for k, v in stats.items()},
        "问题归类有误",
    )
    end = max([x[3][:10] for x in orders.values()] or [x[1][:10] for x in r["chat"]], default="1970-01-01")
    for j, days in enumerate((30, 90, None)):
        # Adapted date-range workbooks have their own period breakdown.
        if r["summary"][0][0] == "期内下单" and r.get("period"):
            start, stop = period_bounds(r)
            pool = {o for o, x in orders.items() if x[3] < stop and (j == 2 or (x[3] >= start) == (j == 0))}
        elif days and not r["summary"][j][0].startswith(f"近{days}天"):
            continue
        else:
            start = (date.fromisoformat(end) - timedelta(days=days - 1)).isoformat() if days else ""
            pool = {o for o, x in orders.items() if x[3] >= start}
        ks = set().union(*(byorder[o] for o in pool if o in byorder))
        ids = {k[0] for k in ks}
        check(
            tuple(r["summary"][j][1:7])
            == (
                len(pool),
                len(pool & byorder.keys()),
                len(ids),
                len(ks),
                sum(flags[c] == "是" for c in ids),
                sum(flags[c] == "待核实" for c in ids),
            ),
            "汇总与明细复算不一致",
        )


def export(folder, r):
    path = folder / output_name(r)
    check(not path.exists(), "报告已存在，请另选 --dest 或先核验已有报告")
    node = (
        Path.home()
        / ".cache/codex-runtimes/codex-primary-runtime/dependencies/node/bin"
        / ("node.exe" if os.name == "nt" else "node")
    )
    exe = str(node) if node.exists() else shutil.which("node")
    check(exe, "未找到 Node.js")
    folder.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=folder) as tmp:
        data = Path(tmp) / "input.json"
        dest = Path(tmp) / "result.xlsx"
        write(data, r)
        subprocess.run(
            [
                exe,
                "--max-old-space-size=9000",
                str(Path(__file__).with_name("export.mjs")),
                str(data),
                str(dest),
            ],
            check=True,
        )
        verify(dest, r)
        os.link(dest, path)
    print("交付文件", path, flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["review", "build", "verify", "render"])
    parser.add_argument("job", type=Path)
    parser.add_argument("--format", choices=["html", "xlsx", "both"], default="html")
    parser.add_argument("--goods", nargs="+")
    parser.add_argument("--dest", type=Path)
    args = parser.parse_args()
    folder = args.job.resolve()
    if args.mode == "render":
        from workbook import load_workbook_report

        check(args.format == "html" and not args.goods, "render 接受单个五表工作簿，直接输出 HTML")
        dest = args.dest.resolve() if args.dest else folder.parent
        report = load_workbook_report(folder)
        check_report(report)
        export_html(dest / (folder.stem + ".html"), report)
        return
    dest = args.dest.resolve() if args.dest else folder
    snap = folder / "shop.gz"
    digest = fingerprint(snap)
    selected = set()
    reports = []
    for p in parse(snap):
        if args.goods and p["g"] not in args.goods:
            continue
        selected.add(p["g"])
        if args.mode == "review":
            review(folder, p, digest)
        else:
            r = build(folder, p, digest)
            if args.format in ("html", "both"):
                check_report(r)
                reports.append(r)
            if args.format in ("xlsx", "both"):
                if args.mode == "build":
                    export(dest, r)
                else:
                    verify(dest / output_name(r), r)
    check(selected and (not args.goods or set(args.goods) == selected), "输入商品与快照不符")
    if reports:
        result = combine(reports) if len(reports) > 1 else reports[0]
        path = dest / output_name(result, "html")
        (export_html if args.mode == "build" else verify_html)(path, result)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, IndexError, OSError, subprocess.CalledProcessError) as e:
        sys.exit(f"处理失败：{e}")
