"""Create a reviewed-report input exclusively through authorized BI MCP tools."""

from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
import argparse
import gzip
import json
import os
from pathlib import Path
import re
import sys
import tempfile

from mcp_client import MCPClient, MCPError
from records import check

BJ = timezone(timedelta(hours=8))
REQUIRED = {
    "query_chat_records",
    "query_products",
    "query_orders",
    "query_after_sales",
    "query_product_conversations",
}


def snapshot(client, shop, goods, start, end, limit=850):
    today = datetime.now(BJ).date()
    check(date(2000, 1, 1) <= start <= end <= today, "起止日期无效或超出今天")
    check(shop and shop == shop.strip() and len(shop) <= 80, "请指定本人获权的店铺全名")
    check(
        goods is None
        or (1 <= len(goods) <= 100 and all(re.fullmatch(r"[1-9][0-9]{0,17}", g) for g in goods)),
        "请传入 1 至 100 个商品编号，或选择全店",
    )
    tools = client.connect()
    check(
        REQUIRED <= tools, "缺少 BI MCP 授权，请核对店铺及以下接口 " + ", ".join(sorted(REQUIRED - tools))
    )
    selected = set(goods or [])
    orders, apps, metrics, refunds, messages = {}, {}, {}, {}, {}
    groups = defaultdict(set)
    platform, raw = set(), set()
    products = set()
    by_day = {}
    mismatch = 0
    coverage = {}
    gaps = []
    first = start
    while first <= end:
        last = min(end, first + timedelta(days=30))
        args = dict(shop_name=shop, days=(last - first).days + 1, end_date=last.isoformat(), limit=limit)
        if goods:
            args["goods_ids"] = sorted(selected)
        for tool in ("query_products", "query_orders", "query_after_sales", "query_product_conversations"):
            count = 0
            for page in client.pages(tool, args):
                summary = page["summary"]
                if tool == "query_product_conversations":
                    d = summary["message_day"]
                    check(first.isoformat() <= d <= last.isoformat(), "消息日期超出查询范围")
                    stats = by_day.setdefault(d, [summary, 0])
                    check(stats[0] == summary, "分页期间消息数据发生变化，请重新提取")
                    stats[1] += len(page["rows"])
                else:
                    coverage.update(summary)
                    if tool == "query_after_sales":
                        mismatch += summary.get("unmatched_applications", 0)
                for row in page["rows"]:
                    count += 1
                    if tool == "query_products":
                        products.add(row[0])
                    elif tool == "query_orders":
                        g, sn = row[:2]
                        check(
                            isinstance(sn, str)
                            and sn
                            and orders.setdefault(sn, row[:8]) == row[:8]
                            and metrics.setdefault(sn, row[8:]) == row[8:],
                            "订单重复且内容不一致，请重新提取",
                        )
                    elif tool == "query_after_sales":
                        aid, sn = row[:2]
                        check(
                            aid and aid not in apps and sn in orders and orders[sn][0] == row[9],
                            "售后单重复或关联订单不一致，请重新提取",
                        )
                        apps[aid] = row[:8]
                        if row[3].endswith("退款成功") and row[8] is not None:
                            refunds[aid] = row[8]
                    else:
                        cid, mid, t, service, y, body, collected, gs, linked, text_links, mixed = row
                        check(
                            all(re.fullmatch(r"[a-f0-9]{32}", v) for v in (cid, mid))
                            and t[:10] == d
                            and type(service) is bool
                            and isinstance(body, str)
                            and type(mixed) is bool
                            and gs
                            and (not selected or set(gs) <= selected),
                            "MCP 消息格式或范围错误",
                        )
                        key = cid + "|" + mid
                        check(key not in messages, "重复消息，分页数据已变化，请重新提取")
                        groups[cid].update(gs)
                        if mixed:
                            groups[cid].add("_other")
                        messages[key] = [cid, t, service, y, body, collected]
                        platform.update((g, sn, cid, key) for g, sn in linked if g in gs)
                        raw.update((g, cid, key, sn) for g, sn in text_links if g in gs)
            print(first, last, tool, count, flush=True)
        first = last + timedelta(days=1)

    check(
        len(by_day) == (end - start).days + 1
        and all(stats["matched_messages"] == n for stats, n in by_day.values()),
        "消息分页不完整，不能将缺失当成零",
    )
    wanted = selected or products
    check(wanted and {r[0] for r in orders.values()} <= products, "未找到有效商品，或商品和订单批次不一致")
    check(
        wanted <= (products | {g for gs in groups.values() for g in gs}), "部分指定商品没有订单或关联消息"
    )
    included = {cid for cid, gs in groups.items() if gs & wanted}
    messages = {k: r for k, r in messages.items() if r[0] in included}

    def valid(g, sn, k):
        return g in wanted and k in messages and sn in orders and orders[sn][0] == g

    official = sorted(l for l in platform if valid(l[0], l[1], l[3]))
    direct = sorted(l for l in raw if valid(l[0], l[3], l[2]))
    skipped = len(platform) + len(raw) - len(official) - len(direct)
    if skipped:
        gaps.append(f"{skipped} 条消息关联缺少对应订单或不在本次商品范围，仅作上下文核查。")
    if mismatch:
        gaps.append(
            f"同期全店有 {mismatch} 张申请无法匹配有效订单，无法分配给具体商品，已排除在各商品及合计之外。"
        )
    conflicts = sum(x[0].get("conflicting_messages", 0) for x in by_day.values())
    if conflicts:
        gaps.append(f"全店 {conflicts} 条重叠消息存在属性差异，采用平台记录。")
    sources = defaultdict(list)
    for d, (s, _) in by_day.items():
        sources[s["source"]].append(d)
    for name, ds in sources.items():
        gaps.append(f"聊天来源 {name} 涉及 {len(ds)} 个自然日，覆盖日期 " + "、".join(sorted(ds)) + "。")
    gaps.append("聊天按自然日匹配，跨日未出现商品或订单线索的对话可能漏计。受限聊天来源不提供原始卡片。")
    unknown = sum(any("待核实" in s for s in a[3:7]) for a in apps.values())
    if unknown:
        gaps.append(f"本批 {unknown} 张申请含待核实分类。")
    order_day = coverage.get("order_through")
    app_day = coverage.get("after_sales_through")
    app_time = coverage.get("after_sales_last") or app_day
    chat_day = max((d for d, (s, _) in by_day.items() if s["source_messages"]), default=None)
    complete = bool(app_day and app_day > end.isoformat() and order_day and order_day >= end.isoformat())
    if not complete:
        gaps.append(
            "订单或售后采集未越过区间末日，申请、金额与比率可能不完整，不能将末日降幅视为业务变化。"
        )
    if not orders:
        gaps.append("没有可核对的订单。")
    meta = dict(
        shop=shop,
        shop_id="",
        mall_id="",
        goods=sorted(wanted, key=int),
        all_goods=goods is None,
        source="bi_mcp",
        period=f"{start} 至 {end}",
        generated=today.isoformat(),
        order_metrics=metrics,
        applications=list(apps.values()),
        refund_cents=refunds,
        applications_complete=complete,
        gaps=gaps,
        coverage=f"订单源至 {order_day or '未知'} · 售后源至 {app_time or '未知'} · 区间聊天至 {chat_day or '未知'}",
    )
    return [
        list(orders.values()),
        official,
        direct,
        messages,
        {cid: sorted(groups[cid]) for cid in included},
        [],
        meta,
    ]


def publish(job, data):
    job.mkdir(parents=True, exist_ok=True)
    out = job / "shop.gz"
    check(not out.exists(), "快照已存在，请另选本次工作目录")
    with tempfile.TemporaryDirectory(dir=job) as folder:
        tmp = Path(folder) / "export.gz"
        with gzip.open(tmp, "wt", encoding="utf8") as f:
            json.dump(data, f, ensure_ascii=False, separators=(",", ":"))
        os.link(tmp, out)
    print(data[-1]["coverage"])
    for gap in data[-1]["gaps"]:
        print(gap)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--shop", required=True)
    group = ap.add_mutually_exclusive_group(required=True)
    group.add_argument("--goods", nargs="+")
    group.add_argument("--all-goods", action="store_true")
    ap.add_argument("--start", type=date.fromisoformat)
    ap.add_argument("--end", type=date.fromisoformat)
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()
    check(bool(args.start) == bool(args.end), "请同时指定起止日，或同时省略以查询截至昨天的近30天")
    end = args.end or datetime.now(BJ).date() - timedelta(days=1)
    start = args.start or end - timedelta(days=29)
    check(not (args.out / "shop.gz").exists(), "快照已存在，请使用新目录")
    publish(args.out, snapshot(MCPClient(), args.shop.strip(), args.goods, start, end))


if __name__ == "__main__":
    try:
        main()
    except (MCPError, ValueError) as exc:
        sys.exit(str(exc))
    except (IndexError, TypeError, KeyError, OverflowError, OSError):
        sys.exit("无法完整核验 MCP 数据或写入本地快照，已停止。")
