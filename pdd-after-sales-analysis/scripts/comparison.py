"""Comparable order cohorts, with application activity accounted for separately."""
from datetime import date, timedelta

from records import check


def period_bounds(meta):
    period = meta.get("period")
    if not period:
        return None
    start, end = [date.fromisoformat(x) for x in period.split(" 至 ")]
    check(start <= end, "统计起止日错误")
    return start.isoformat(), (end + timedelta(days=1)).isoformat()


def metrics(orders, applications, meta):
    bounds = period_bounds(meta)
    values = meta.get("order_metrics", {})
    amounts = meta.get("refund_cents", {})
    if bounds:
        start, stop = bounds
        check(all(r[1] < stop for r in orders.values()), "区间外订单")
        check(all(start <= a[2] < stop for a in applications), "区间外申请")
    cohort = {sn for sn, r in orders.items() if not bounds or r[1] >= start}
    complete = bool(orders) and all(values.get(sn, [None])[0] in (0, 2, 4) for sn in cohort)
    paid = {sn for sn in cohort if values.get(sn, [None])[0] in (2, 4)}
    units = [values[sn][1] for sn in paid]
    applied = paid.intersection(a[1] for a in applications)
    shipped = paid.intersection(a[1] for a in applications if a[5] in ("已发货", "已签收", "已收货", "部分发货"))
    refunds = [amounts.get(a[0]) for a in applications if a[3].endswith("退款成功")]
    available = bool(applications) or meta.get("applications_complete") is True
    known = available and complete
    return dict(
        paidOrders=len(paid) if complete else None,
        sold=sum(units) if complete and all(type(n) is int and n > 0 for n in units) else None,
        appOrders=len(applied) if known else None,
        shipOrders=len(shipped) if known and all(a[5] != "发货情况待核实" for a in applications) else None,
        refundCents=sum(refunds) if available and "refund_cents" in meta and
            all(type(n) is int and n >= 0 for n in refunds) else None,
        allGoods=bool(meta.get("all_goods")),
        batchSize=len(meta["goods"]),
    )


def combine(reports):
    check(len(reports) >= 2, "至少选择两款商品")
    first = reports[0]
    check(all(all(r.get(k) == first.get(k) for k in ("shop", "shop_id", "mall_id", "period", "generated"))
              for r in reports), "只支持同店、同一期间及同一快照对比")
    check(len({r["goods"] for r in reports}) == len(reports), "商品重复")
    for key in ("orders", "applications"):
        ids = [row[0] for r in reports for row in r.get(key) or []]
        check(len(set(ids)) == len(ids), "跨商品订单或申请编号重复，需先核对归属")
    c = first["comparison"]
    return dict(shop=first["shop"], goods="多商品", period=first["period"],
                coverage=first["coverage"], allGoods=c["allGoods"] and len(reports) == c["batchSize"],
                products=reports)
