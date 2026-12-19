"""Snapshot, privacy filters, platform signals and review files. All times Beijing local."""

import gzip
import hashlib
import json
import re
from collections import defaultdict, Counter
from pathlib import Path

ORDER = re.compile(r"(?<!\d)\d{6}-\d{15}(?!\d)")
PRIVATE = re.compile(
    r"收件人|收货人|联系人|身份证|微信号|姓名[：:]|收货地址[：:]|退货地址[：:]|发票抬头|税号|支付宝账号|街道|小区|(?:省|市|县|区|镇|村).{1,22}(?:路|镇|村|街|巷|栋|号楼|小区|大学)|\d+(?:栋|号楼|单元|室)|1[3-9](?:[ -]?\d){9}|[\w.+-]+@[\w.-]+\.\w+|将会话从|将该会话转移"
)
EVENTS = {
    "售后申请": "消费者申请售后|申请开启售后",
    "变更售后申请": "已将.*修改为.*退货退款|已修改售后信息|售后申请改判",
    "商家发起快捷退款": "商家想帮您申请快捷退款",
    "买家同意退款申请": "消费者已同意您发起的退款",
    "退货待寄出": "待用户寄出",
    "已寄回或待签收": "退货待商家签收|消费者已寄回退货商品|我已退货，请尽快帮我处理",
    "退货已签收": "退货商品已签收|退货已签收",
    "换货申请或极速换货": "已提交换货申请|需执行极速换货",
    "补发承诺": "做出了补发的额外承诺",
    "平台介入": "平台暂时介入",
    "平台已处理": "平台客服已处理本次售后",
    "补偿承诺提醒": "识别到您承诺补偿",
    "退款成功": "退款成功通知",
}
ALERT = re.compile(
    "服务工单|创建为工单|平台已帮您梳理售后|请尽快解决售后问题|纠纷预警|请及时回复消费者售后|消费者客诉工单|我要退款|我之前购买的商品遇到了售后问题"
)
RISK_SCAN = re.compile(
    "冒烟|起火|火花|漏电|触电|烫伤|灼伤|烧伤|打火|烧焦|烧糊|焦味|烧坏|吸入|卷进|卡断|电死|爆炸|炸了|受伤|流血"
)
MEDIA = {"1": "图片", "14": "视频"}


def check(value, message):
    if not value:
        raise ValueError(message)


def unique(pairs):
    d = {}
    for k, v in pairs:
        check(k not in d, "JSON 存在重复键，请合并同一会话或分类的记录")
        d[k] = v
    return d


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"), object_pairs_hook=unique)


def write(path, obj):
    Path(path).write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")


def safe(value, orders=()):
    s = re.sub(r"[\x00-\x08\x0b-\x1f\u200b\ufffe\uffff]", "", str(value or "")).strip()
    s = re.sub(r"https?://[^\s]+", "[链接]", s)
    sns = ORDER.findall(s)
    s = ORDER.sub("\ufff0", s)
    if PRIVATE.search(s) or re.search(
        r"收货地址是|(?:收货|原订单|寄回)地址[：: ]|[0-9]{2,4}\*+[0-9]{2,4}|[姓家]名[：:]|"
        r"(?:路|巷|街|苑|园|弄).{0,6}\d+号|(?:先生|女士).{0,4}\d|[\u4e00-\u9fa5]{2,4}省.{1,6}市", s
    ):
        return "[疑似个人或转接信息已隐藏]"
    s = re.sub(r"\d{5,}|[a-zA-Z0-9_@-]{12,}", "***", s)
    for sn in sns:
        s = s.replace("\ufff0", sn if sn in orders else "[订单号]", 1)
    return s.replace("\ufff0", "") or "[无文字]"


def nodes(y, v):
    if y in {"0", "1", "14", "24", "41", "56"}:
        return []
    return [tag for tag, rx in EVENTS.items() if re.search(rx, v)] or (
        ["平台提醒"] if ALERT.search(v) else []
    )


def parse(snapshot):
    with gzip.open(snapshot, "rt", encoding="utf-8") as f:
        O, L, raw, D, G, dates, meta = json.load(f)
    grouped = defaultdict(list)
    for k, (i, t, u, y, v, b) in D.items():
        check(k.startswith(i + "|") and len(k) > len(i) + 1, "消息键缺少会话或消息编号")
        grouped[i].append((t, k, u, str(y), v or "", b))
    for rows in grouped.values():
        rows.sort(key=lambda r: (r[0], r[1]))
    index = {i: f"J{n:04d}" for n, i in enumerate(sorted(grouped, key=lambda i: (grouped[i][0][0], i)), 1)}
    for g in meta["goods"]:
        orders = {r[1]: r[2:] for r in O if r[0] == g}
        check(len(orders) == sum(r[0] == g for r in O), "同商品订单号重复，需核对拆单")
        official = {(o, i, k) for gg, o, i, k in L if gg == g}
        direct = {(o, i, k) for gg, i, k, o in raw if gg == g}
        platform, exact, byid, byorder = (defaultdict(set) for _ in range(4))
        for links, mapping in [(official, platform), (direct, exact)]:
            for o, i, k in links:
                check(
                    o in orders and k in D and D[k][0] == i and g in G[i], "订单、商品、会话或消息关联不一致"
                )
                mapping[k].add(o)
                byid[i].add(o)
                byorder[o].add(k)
        sel = {}
        for i, cid in index.items():
            if g not in G[i]:
                continue
            rows = grouped[i]
            event = []
            for n, (t, k, u, y, v, b) in enumerate(rows, 1):
                for tag in nodes(y, v):
                    event.append((n, tag))
            sel[cid] = dict(i=i, rows=rows, orders=byid.get(i, set()), mixed=len(set(G[i])) > 1, events=event)
        check(orders or sel, f"商品 {g} 未找到任何订单或会话，需核对商品和店铺")
        title = Counter(x[0] for x in orders.values() if x[0])
        yield dict(
            g=g,
            meta=meta,
            orders=orders,
            platform=platform,
            exact=exact,
            byorder=byorder,
            byid=byid,
            sel=sel,
            dates=dates,
            title=title.most_common(1)[0][0] if title else g,
            overlap=sum(len(set(G[i]) & set(meta["goods"])) > 1 and g in G[i] for i in index),
        )


def role(u, y):
    if y in MEDIA:
        return ("商家" if u else "买家") + MEDIA[y]
    if y != "0":
        return "通知或卡片"
    return "客服" if u else "买家"


def buyer_risk(merchant, kind, text):
    return not merchant and kind == "0" and RISK_SCAN.search(text) is not None


def review(folder, product, digest):
    g = product["g"]
    out = folder / (g + ".review.jsonl")
    risk = []
    with out.open("w", encoding="utf8") as f:
        for cid, c in product["sel"].items():
            lines = []
            aliases = {sn: f"O{j}" for j, sn in enumerate(sorted(c["orders"]), 1)}
            order_state = {
                aliases[sn]: [product["orders"][sn][1][:19], product["orders"][sn][2]] for sn in aliases
            }
            conflicts = []
            matches = []
            last = None
            for n, (t, k, u, y, v, b) in enumerate(c["rows"], 1):
                official = set(product["platform"].get(k, ()))
                direct = set(product["exact"].get(k, ()))
                if official and direct - official:
                    conflicts.append(n)
                # Consecutive identical matches share a range; no raw order numbers in the review file.
                pair = (sorted(aliases[sn] for sn in official), sorted(aliases[sn] for sn in direct))
                if official or direct:
                    if pair == last:
                        matches[-1][1] = n
                    else:
                        matches.append([n, n, *pair])
                last = pair
                value = safe(v)
                lines.append([n, t, role(u, y), value])
                if buyer_risk(u, y, value):
                    risk.append([cid, n, value[:120]])
            row = dict(
                id=cid,
                mixed=c["mixed"],
                order_count=len(c["orders"]),
                order_state=order_state,
                matches=matches,
                conflicts=conflicts,
                events=c["events"],
                messages=lines,
            )
            f.write(json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n")
    stub = folder / (g + ".labels.json")
    if not stub.exists():
        write(stub, dict(snapshot=digest, goods=g, reviewed=False, reviewed_ids=[], risk_review={},
                         topics={}, cases={}, findings=[]))
    write(folder / (g + ".screen.json"), risk)
    print(g, "订单", len(product["orders"]), "会话", len(product["sel"]), "风险词候选", len(risk))


def fingerprint(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()
