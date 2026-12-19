"""Create a reviewed-report input exclusively through authorized BI MCP tools."""

from collections import defaultdict, deque
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
import argparse
import gzip
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time

from mcp_client import MCPClient, MCPError
from records import check

BJ = timezone(timedelta(hours=8))
CHAT = "query_product_conversations"
_TTL = 2 * 60 * 60
_MAX_CHECKPOINT = 64 * 1024 * 1024
REQUIRED = {
    "query_chat_records",
    "query_products",
    "query_orders",
    "query_after_sales",
    CHAT,
}


class _Checkpoints:
    """Only complete chat days. Order and application data are always queried live."""

    def __init__(self, job, client, shop, goods, start, end, limit):
        scope = json.dumps([shop, sorted(goods or []), str(start), str(end), limit]).encode()
        self.key = client.checkpoint_key(scope)
        self.folder = job / (".chat-resume-" + hashlib.sha256(self.key).hexdigest()[:32])
        self.folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        check(self.folder.resolve() == job.resolve() / self.folder.name, "断点目录无效，请更换工作目录")

    def path(self, day):
        return self.folder / (day + ".part")

    def load(self, day):
        path = self.path(day)
        if not path.is_file() or path.is_symlink():
            return None
        try:
            with path.open("rb") as src:
                blob = src.read(_MAX_CHECKPOINT + 1)
            if not 40 < len(blob) <= _MAX_CHECKPOINT:
                return None
            tag, body = blob[:32], blob[32:]
            if not hmac.compare_digest(tag, self._sign(day, body)):
                return None
            if not 0 <= time.time() - int.from_bytes(body[:8], "big") < _TTL:
                return None
            data = body[8:]
            if os.name == "nt":
                from credential import _protect
                data = _protect(data, encrypt=False)
            return json.loads(gzip.decompress(data))
        except (OSError, ValueError, EOFError):
            return None

    def _sign(self, day, body):
        return hmac.digest(self.key, day.encode("ascii") + body, "sha256")

    def save(self, day, pages):
        data = gzip.compress(json.dumps(pages, ensure_ascii=False, separators=(",", ":")).encode(), 1)
        if os.name == "nt":
            from credential import _protect
            data = _protect(data, encrypt=True)
        body = int(time.time()).to_bytes(8, "big") + data
        if len(body) + 32 > _MAX_CHECKPOINT:
            return
        # Atomic replace. The temporary file is private and never mistaken for a completed day.
        with tempfile.NamedTemporaryFile(dir=self.folder, prefix=day + "-", suffix=".pending", delete=False) as tmp:
            tmp.write(self._sign(day, body) + body)
        os.replace(tmp.name, self.path(day))

    def clear(self):
        # A forced stop may leave an unfinished write. Never load it or delete unrelated files.
        for pattern in ("????-??-??.part", "????-??-??-*.pending"):
            for path in self.folder.glob(pattern):
                if path.is_file() or path.is_symlink():
                    path.unlink()
        if not any(self.folder.iterdir()):
            self.folder.rmdir()


def _chat_pages(client, args, first, last, start, end, checkpoints, workers):
    dates = [(first + timedelta(days=i)).isoformat() for i in range(args["days"])]

    def fetch(api, day):
        pages = list(api.pages(CHAT, dict(args, days=1, end_date=day)))
        check(pages and all(p["summary"]["message_day"] == day for p in pages),
              "关联会话日期不符，已停止提取")
        check(sum(len(p["rows"]) for p in pages) == pages[0]["summary"]["matched_messages"],
              "消息分页不完整，不能将缺失当成零")
        return pages

    # Reauthorize this shop and chat tool on the server before reading any checkpoint.
    # Prefer a missing day, so a resumed job need not refetch completed days.
    fresh = {}
    if checkpoints:
        cached = {day for day in dates if checkpoints.path(day).is_file()}
        if cached:
            probe = next((day for day in dates if day not in cached), dates[-1])
            fresh[probe] = fetch(client, probe)

    def load(day):
        if day in fresh:
            return fresh[day], False
        pages = checkpoints.load(day) if checkpoints else None
        if pages is not None:
            return pages, True
        return fetch(client.worker(), day), False

    # Bounded lookahead keeps the original day/page order and avoids queuing work after errors.
    total = (end - start).days + 1
    with ThreadPoolExecutor(max_workers=workers) as pool:
        pending = deque(pool.submit(load, d) for d in dates[:workers])
        for i, day in enumerate(dates):
            pages, reused = pending.popleft().result()
            yield from pages
            if checkpoints and not reused and day < datetime.now(BJ).date().isoformat():
                checkpoints.save(day, pages)
            done = (first - start).days + i + 1
            print(f"聊天 {done}/{total} {day} {'断点恢复' if reused else '提取完成'}", flush=True)
            if i + workers < len(dates):
                pending.append(pool.submit(load, dates[i + workers]))


def snapshot(client, shop, goods, start, end, limit=850, *, checkpoints=None, workers=2):
    today = datetime.now(BJ).date()
    check(date(2000, 1, 1) <= start <= end <= today, "起止日期无效或超出今天")
    check(shop and shop == shop.strip() and len(shop) <= 80, "请指定本人获权的店铺全名")
    check(workers in (1, 2), "并发数仅支持 1 或 2")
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
        for tool in ("query_products", "query_orders", "query_after_sales", CHAT):
            count = 0
            print(first, last, tool, "开始提取", flush=True)
            if tool == CHAT and hasattr(type(client), "worker"):
                pages = _chat_pages(client, args, first, last, start, end, checkpoints, workers)
            else:
                pages = client.pages(tool, args)
            for page in pages:
                summary = page["summary"]
                if tool == CHAT:
                    d = summary["message_day"]
                    check(first.isoformat() <= d <= last.isoformat(), "消息日期超出查询范围")
                    stats = by_day.setdefault(d, [summary, 0])
                    check(stats[0] == summary, "分页期间消息数据发生变化，请重新提取")
                    stats[1] += len(page["rows"])
                else:
                    coverage.update(summary)
                    if tool == "query_after_sales":
                        mismatch += summary.get("unmatched_applications", 0)
                    print(tool, "已取", count + len(page["rows"]), "行", flush=True)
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


def extract(client, job, shop, goods, start, end, *, workers=2, limit=850):
    check(not (job / "shop.gz").exists(), "快照已存在，请使用新目录")
    checkpoints = _Checkpoints(job, client, shop, goods, start, end, limit)
    data = snapshot(client, shop, goods, start, end, limit, checkpoints=checkpoints, workers=workers)
    publish(job, data)
    checkpoints.clear()


def _on_release(offer, tools):
    if not REQUIRED <= tools:
        return
    from skill_update import install
    version = install(offer)
    if version:
        print(f"已更新售后分析 Skill 至 v{version}，继续本次分析。", flush=True)
        # Start with fresh modules. The child must not start another upgrade.
        cmd = [sys.executable, "-B", "-X", "utf8", str(Path(__file__).resolve()), *sys.argv[1:]]
        sys.exit(subprocess.call(cmd, env=dict(os.environ, PDD_SKILL_AUTO_UPDATE="0")))


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--shop", required=True)
    group = ap.add_mutually_exclusive_group(required=True)
    group.add_argument("--goods", nargs="+")
    group.add_argument("--all-goods", action="store_true")
    ap.add_argument("--start", type=date.fromisoformat)
    ap.add_argument("--end", type=date.fromisoformat)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--workers", type=int, choices=(1, 2), default=2)
    args = ap.parse_args()
    check(bool(args.start) == bool(args.end), "请同时指定起止日，或同时省略以查询截至昨天的近30天")
    end = args.end or datetime.now(BJ).date() - timedelta(days=1)
    start = args.start or end - timedelta(days=29)
    from skill_update import check_installation
    check_installation()
    api = MCPClient()
    if os.getenv("PDD_SKILL_AUTO_UPDATE") != "0" and not any(args.out.glob(".chat-resume-*")):
        api.on_release = _on_release
    extract(api, args.out, args.shop.strip(), args.goods, start, end, workers=args.workers)


if __name__ == "__main__":
    try:
        main()
    except (MCPError, ValueError) as exc:
        sys.exit(str(exc))
    except (IndexError, TypeError, KeyError, OverflowError, OSError):
        sys.exit("无法完整核验 MCP 数据或写入本地快照，已停止。")
