"""Build rows from explicit, evidence-backed labels. Never treat missing labels as a completed review."""

from datetime import date, timedelta
from collections import Counter, defaultdict
from records import buyer_risk, check, safe, read
from comparison import period_bounds, metrics

GRADES = ["S", "A", "B", "C", "待核实"]


def joined(items):
    return "\n".join(sorted(items))


def aggregate(records):
    counts = defaultdict(lambda: [0, 0, 0])
    for segment, labels in records:
        for label in set(labels):
            counts[label][segment] += 1
    return [
        [tag, *v] for tag, v in sorted(counts.items(), key=lambda pair: (-pair[1][0], -sum(pair[1]), pair[0]))
    ]


def refs(rows, nums, merchant, context):
    check(isinstance(nums, list) and 1 <= len(nums) <= 5, context + " 需要1至5条消息序号")
    for n in nums:
        check(type(n) is int and 1 <= n <= len(rows), context + " 证据序号超出范围")
        t, k, u, y, v, b = rows[n - 1]
        text = safe(v)
        check(
            u == merchant
            and y == "0"
            and text not in ("[无文字]", "[链接]", "[订单号]", "[疑似个人或转接信息已隐藏]"),
            context + " 证据必须来自相应角色的可读文字",
        )
    return [rows[n - 1] for n in sorted(set(nums))]


def quote(row):
    v = safe(row[4])
    return row[0] + " " + v[:150] + ("…" if len(v) > 150 else "")


def labels_for(lab, cid, c):
    case = lab["cases"].get(cid, {})
    check(
        isinstance(case, dict)
        and not set(case) - {"issues", "requests", "reply", "note", "uncertain", "risk", "advice"},
        cid + " 判读字段不正确",
    )
    issues = case.get("issues", {})
    req = case.get("requests", {})
    check(isinstance(issues, dict) and isinstance(req, dict), cid + " 分类需为对象")
    text = case.get("note", "")
    hold = case.get("uncertain", "")
    advice = case.get("advice", "")
    check(all(isinstance(v, str) and len(v) <= 300 for v in (text, hold, advice)), cid + " 请使用简短判读")
    reply = refs(c["rows"], case["reply"], True, cid) if "reply" in case else []
    px = {}
    rx = {}
    for label, nums in issues.items():
        check(label in lab["topics"], cid + " 问题分类未定义")
        px[label] = refs(c["rows"], nums, False, cid)
    for label, nums in req.items():
        check(0 < len(label.strip()) <= 40, cid + " 诉求分类名称无效")
        rx[label] = refs(c["rows"], nums, False, cid)
    grade = case.get("risk")
    if grade is not None:
        check(grade in GRADES and px, cid + " 仅有实际反馈时可设置风险等级")
    return px, rx, reply, text, hold, advice, grade


def _review_log(lab, conversations):
    reviewed = lab.get("reviewed_ids")
    check(isinstance(reviewed, list) and all(isinstance(k, str) for k in reviewed),
          "请在 reviewed_ids 逐批登记已判读的会话编号")
    counts = Counter(reviewed)
    unknown = counts.keys() - conversations.keys()
    check(not unknown, f"reviewed_ids 含 {len(unknown)} 个非本商品会话编号")
    duplicate = [k for k, count in counts.items() if count > 1]
    check(not duplicate, "reviewed_ids 重复登记会话 " + "、".join(duplicate[:10]))
    missing = sorted(conversations.keys() - counts.keys())
    check(not missing, f"漏审 {len(missing)} 段会话，请核对 reviewed_ids " + "、".join(missing[:10]))
    reasons = lab.get("risk_review", {})
    check(isinstance(reasons, dict), "risk_review 必须是按会话和消息序号记录的对象")
    return reasons


def build(folder, p, digest):
    g = p["g"]
    meta = p["meta"]
    orders = p["orders"]
    lab = read(folder / (g + ".labels.json"))
    check(lab.get("snapshot") == digest and lab.get("goods") == g, "标签未对应当前快照或商品")
    check(lab.get("reviewed") is True, "尚未完成语义复核，不能按零反馈导出")
    check(
        not set(lab) - {"snapshot", "goods", "reviewed", "reviewed_ids", "risk_review", "topics",
                        "cases", "findings", "displayTitle"}, "标签根字段拼写错误"
    )
    mcp = meta.get("source") == "bi_mcp"
    exclusions = _review_log(lab, p["sel"]) if mcp else {}
    candidates, outstanding = set(), []
    check(isinstance(lab["cases"], dict) and set(lab["cases"]) <= set(p["sel"]), "标签存在未知会话")
    check(isinstance(lab["topics"], dict), "请定义问题分类")
    for name, topic in lab["topics"].items():
        check(
            name.strip()
            and isinstance(topic, list)
            and len(topic) == 3
            and all(isinstance(v, str) and v.strip() for v in topic)
            and topic[1] in GRADES
            and len(topic[2]) <= 180,
            "问题分类格式应为 [一级分类,风险级别,复核建议]",
        )
    extra = lab.get("findings", [])
    display_title = lab.get("displayTitle", "")
    check(isinstance(display_title, str) and len(display_title) <= 60, "商品短标题最多60个字")
    check(
        isinstance(extra, list) and all(isinstance(v, str) and 0 < len(v) <= 130 for v in extra),
        "结论每条不超过130字",
    )
    official = p["platform"]
    exact = p["exact"]
    byorder = p["byorder"]
    byid = p["byid"]
    linkorders = set().union(*official.values())
    platform_ids = {k.split("|", 1)[0] for k in official}
    conflict = {k for k in set(official) & set(exact) if not exact[k].issubset(official[k])}
    data = {}
    issue_rows = []
    sales = []
    chat = []
    prior = gap = unresolved = 0
    for cid, c in p["sel"].items():
        i = c["i"]
        rows = c["rows"]
        o = c["orders"]
        mixed = c["mixed"]
        seg = 2 if not o else int(mixed)
        scope = (
            ("平台关联" if i in platform_ids else "订单号匹配" if o else "仅消息")
            + " · "
            + ("混聊" if mixed else "单品")
        )
        px, rx, reply, text, hold, advice, override = labels_for(lab, cid, c)
        events = {e: rows[n - 1] for n, e in c["events"] if e != "平台提醒"}
        recent = sorted(events, key=lambda e: events[e][0])
        strong = bool(px or rx or events)
        needs = bool(strong or c["events"] or hold)
        check(not lab["cases"].get(cid) or needs, cid + " 仅有备注或客服消息，缺少分类或待核原因")
        flag = "是" if strong and seg == 0 and not hold else "待核实" if needs else "否"
        if not o and flag == "待核实":
            unresolved += 1
        oid = joined(o) or "未匹配"
        proof = []
        grades = []
        tips = []
        reasons = []
        data[cid] = dict(seg=seg, flag=flag, issues=px, requests=rx, events=events, has=bool(px))
        for label, ev in px.items():
            group, grade, tip = lab["topics"][label]
            grades.append(grade)
            tips.append(tip)
            proof.extend(ev[:2])
            issue_rows.append(
                [
                    label,
                    cid,
                    oid,
                    "\n".join(quote(e) for e in ev),
                    tip + (" 商品归属或事实待核。" if flag == "待核实" else ""),
                    scope,
                    override if len(px) == 1 and override else grade,
                    ev[0][0],
                    group,
                    "\n".join(e[1].split("|", 1)[1] for e in ev),
                ]
            )
        for ev in rx.values():
            proof.extend(ev[:2])
        risk = override or min(grades, key=GRADES.index, default="待核实" if flag == "待核实" else "")
        if grades and GRADES.index(risk) > min(map(GRADES.index, grades)):
            check(False, cid + " 会话评级不可低于最高问题等级，请拆分不同风险的类别")
        if mixed:
            reasons.append("涉及多款商品，须核对反馈归属。")
        if not o:
            reasons.append("未匹配本款订单，不能确认购买。")
        if hold:
            reasons.append(hold)
        if px:
            reasons.append("买家反馈" + "、".join(px) + "。")
        if rx:
            reasons.append("买家提及" + "、".join(rx) + "。")
        if text:
            reasons.append(text)
        state = "未见明确处理结果"
        if recent:
            state = "最近平台节点为" + recent[-1]
        elif c["events"]:
            state = "仅见平台提醒"
        elif reply:
            state = "客服已回应，结果未知"
        if "退款成功" in events:
            refund = events["退款成功"][0]
            if px and refund < min(e[0] for ev in px.values() for e in ev):
                reasons.append("退款通知早于摘录的产品反馈，不能视为此次反馈的结果。")
                state = "退款在先，本次结果待核"
                prior += 1
            if o and not any("退款成功" in str(orders[sn][2]) for sn in o):
                reasons.append("关联订单快照未显示退款成功，需核对具体订单和流水。")
                gap += 1
            if len(o) > 1:
                reasons.append("会话含多单，退款可能对应其他订单。")
        if any(r[1] in conflict for r in rows):
            reasons.append("存在关联号码冲突，请对照聊天记录 F、L 列。")
        if needs:
            lines = ["买家 " + quote(e) for e in sorted(set(proof))[:6]]
            lines += ["平台 " + quote(events[e]) for e in recent[-4:]]
            if not recent and c["events"]:
                lines += ["提醒 " + quote(rows[c["events"][-1][0] - 1])]
            if not reasons:
                reasons.append("平台有记录，买家未明确说明产品问题。")
            timeline = "\n".join(events[e][0] + " " + e for e in recent)
            sales.append(
                [
                    cid,
                    flag,
                    "；".join(px or rx or recent or ["待核线索"]),
                    oid,
                    "\n".join(lines) or "见会话上下文",
                    "".join(reasons),
                    scope,
                    timeline or "无明确平台节点",
                    risk,
                    "\n".join(map(quote, reply)) or "未提取明确方案",
                    state,
                    advice or " ".join(dict.fromkeys(tips)) or "对照订单和售后流水核实进展。",
                ]
            )
        cited = {ev[1] for evidence in px.values() for ev in evidence}
        for n, (t, k, u, y, v, b) in enumerate(rows, 1):
            shown = safe(v, orders)
            # Recheck the immutable snapshot, not an editable screen.json file.
            if mcp and buyer_risk(u, y, shown):
                key = f"{cid}:{n}"
                candidates.add(key)
                if key in exclusions:
                    reason = exclusions[key]
                    check(isinstance(reason, str) and 0 < len(reason.strip()) <= 300,
                          key + " 请在 risk_review 填写具体核对原因，最多 300 字")
                elif k not in cited:
                    outstanding.append(key)
            match = (
                "两处号码不同"
                if k in conflict
                else (
                    "平台关联"
                    if k in official
                    else "订单号匹配" if k in exact else "会话上下文" if o else "仅消息关联"
                )
            )
            chat.append(
                [
                    cid,
                    t,
                    "商家侧" if u else "买家侧",
                    int(y) if y.isdigit() else y,
                    shown,
                    joined(official.get(k) or exact.get(k) or ()) or None,
                    meta["shop"],
                    flag,
                    b,
                    k.split("|", 1)[1],
                    match,
                    joined(exact.get(k, ())) or None,
                ]
            )
    check(not outstanding, f"漏核 {len(outstanding)} 条风险候选，请逐句引用到 issues 或填写 risk_review "
          + "、".join(outstanding[:10]))
    check(not exclusions.keys() - candidates, "risk_review 含非风险候选项，请核对本商品 screen.json 的会话编号和消息序号")
    sales.sort(key=lambda r: (r[8] != "S", r[1] != "是", r[0]))
    priority = {r[0]: j for j, r in enumerate(sales)}
    chat.sort(key=lambda r: (priority.get(r[0], len(sales)), r[0], r[1], r[9]))
    detail = []
    for sn, (title, t, status, cents, b, spec) in orders.items():
        detail.append(
            [
                sn,
                meta["shop"],
                title,
                t[:19],
                status or "未知",
                cents / 100 if cents is not None else None,
                len(byorder.get(sn, ())),
                (b or "")[:19],
                "商品" + g,
                "平台关联" if sn in linkorders else "订单号匹配" if sn in byorder else "未见关联消息",
                g,
                spec,
            ]
        )
    end = max([r[3][:10] for r in detail] or [r[1][:10] for r in chat])
    day = date.fromisoformat(end)
    idmap = {c["i"]: cid for cid, c in p["sel"].items()}
    summary = []
    bounds = period_bounds(meta)
    if bounds:
        start, stop = bounds
        periods = [("期内下单", start, stop), ("期前下单，本期关联", "", start), ("纳入明细合计", "", stop)]
    else:
        periods = [(f"近{days}天", (day - timedelta(days=days - 1)).isoformat(), "") for days in (30, 90)]
        periods.append(("全部已入库", "", ""))
    for label, lo, hi in periods:
        pool = {r[0] for r in detail if r[3] >= lo and (not hi or r[3] < hi)}
        keys = set().union(*(byorder[o] for o in pool if o in byorder))
        cids = {idmap[k.split("|", 1)[0]] for k in keys}
        summary.append(
            [
                label,
                len(pool),
                len(pool & set(byorder)),
                len(cids),
                len(keys),
                sum(data[c]["flag"] == "是" for c in cids),
                sum(data[c]["flag"] == "待核实" for c in cids),
            ]
        )
    topics, requests, events = (
        aggregate((r["seg"], r[key]) for r in data.values()) for key in ["issues", "requests", "events"]
    )
    freq = {r[0]: j for j, r in enumerate(topics)}
    issue_rows.sort(key=lambda r: (freq[r[0]], r[6] != "S", r[1]))
    counts = Counter(r["seg"] for r in data.values() if r["has"])
    info = [
        ["订单单品反馈", counts[0]],
        ["订单混聊反馈", counts[1]],
        ["仅消息反馈", counts[2]],
        ["全部反馈", sum(counts.values())],
        ["全部会话", len(data)],
        ["全部消息", len(chat)],
        ["退款状态待核", gap],
        ["关联号待核", len(conflict)],
    ]
    notes = list(extra)
    high = [r[0] for r in sales if r[8] == "S"]
    if high:
        notes.append(
            f"优先核查 {len(high)} 段 S 级风险反馈，含待核实线索。可在售后分析按等级筛选，先看 "
            + "、".join(high[:6])
            + "。"
        )
    if detail and bounds:
        notes.append(f"下单统计区间为 {meta['period']}。明细另含期前下单、本期发生售后或聊天的订单，分组会话可能重叠。")
    elif detail:
        notes.append(
            f"订单覆盖 {min(r[3][:10] for r in detail)} 至 {end}。近 30 天和 90 天按北京时间最后下单日向前计算，含当日。"
        )
    else:
        notes.append("未匹配本款订单，以下仅为消息线索，需核实购买及商品归属。")
    if chat:
        notes.append(
            f"关联会话含 {min(r[1][:10] for r in chat)} 至 {max(r[1][:10] for r in chat)} 的上下文。上表仅计订单直接关联的消息。"
        )
    notes.extend(
        [
            f"平台关联 {len(linkorders)} 笔，另从原文或卡片匹配 {len(byorder)-len(linkorders)} 笔。按会话与消息编号组合去重，一条消息可关联多单。",
            f"另有 {len(data)-len(byid)} 段仅消息会话，其中 {unresolved} 段待核实，未计入上方订单统计。跨本次商品重叠会话共 {p['overlap']} 段。",
            "售后会话含实际反馈、明确诉求或平台售后节点。多商品、未匹配订单或仅有工单提醒的案例列为待核实。每类按会话去重，类别可重叠。",
            f"有 {len(conflict)} 条消息的订单号与平台关联不一致，请对照聊天记录 F、L 列。{gap} 段会话有退款成功通知但订单快照未显示退款成功。",
            f"{prior} 段会话最近的退款通知早于摘录的问题反馈。通知可能涉及其他订单或补差，不能推定质量退款。时间以聊天记录为准。",
            "订单号保留完整原号。会话 ID 为本批索引。平台通知可能出现在买家侧或商家侧。图片、视频和语音未鉴定，买家描述未经实物检测。",
        ]
    )
    applications = [a for a in (meta.get("applications") or []) if a[1] in orders]
    complete = meta.get("applications_complete") is True
    if not applications and complete:
        notes.append("当前采集范围内，与本款订单匹配的售后申请为 0 张。未采集或无法关联订单的申请不在此列。")
    elif not applications and (mcp or "applications" in meta):
        notes.append("未找到与本款订单匹配的申请记录，售后仅按会话分析，不能据此推断申请为零。")
    notes.extend(str(x) for x in meta.get("gaps", []))
    for ds in p["dates"]:
        if len(ds) >= 5 and ds[1] and ds[2]:
            notes.append(
                f"{ds[0]} 全店消息 {str(ds[1])[:10]} 至 {str(ds[2])[:10]}，共 {ds[3]} 个有记录的自然日。每日有记录不保证采集完整。"
            )
    return dict(
        shop=meta["shop"],
        shop_id=meta["shop_id"],
        mall_id=meta["mall_id"],
        goods=g,
        title=p["title"],
        displayTitle=display_title.strip(),
        generated=meta["generated"],
        findings=extra,
        period=meta.get("period", ""),
        coverage=meta.get("coverage", ""),
        requestCases={cid: list(v["requests"]) for cid, v in data.items() if v["requests"]},
        applications=applications if applications or complete else None,
        comparison=metrics(orders, applications, meta),
        summary=summary,
        info=info,
        status=list(Counter(r[4] for r in detail).most_common()),
        topics=topics,
        requests=requests,
        events=events,
        notes=notes,
        sales=sales,
        orders=detail,
        chat=chat,
        issues=issue_rows,
    )
