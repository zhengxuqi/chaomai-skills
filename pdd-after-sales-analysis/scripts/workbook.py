"""Read the skill's five-sheet workbooks without contacting a database or opening links."""

from collections import Counter
from datetime import date, datetime
from pathlib import Path
import re
from xml.etree import ElementTree
from zipfile import BadZipFile, ZipFile

from records import check


SHEETS = ["统计汇总", "售后分析", "订单明细", "全部聊天记录", "问题分类"]
HEADERS = {
    "sales": "会话ID 售后会话 分类 关联订单号 买家或平台原文（脱敏节选） 分析 关联范围 平台节点（月日及时间） 风险等级 客服处理方案 处理状态 复核建议",
    "orders": "订单号 店铺 商品名称 下单时间（北京时间） 订单状态 订单金额（元） 聊天消息数 订单采集时间 订单入库范围标识 聊天关联方式 商品ID 商品规格",
    "chat": "会话ID 消息时间（北京时间） 方向 类型代码 消息原文（脱敏） 关联订单号 店铺 售后会话 采集时间 消息ID 关联范围 原文或卡片中的本款订单号",
    "issues": "类别 会话ID 关联订单号 买家文字 判读 关联范围 风险等级 问题时间 一级分类 消息ID",
}
GROUPS = {"topics": "产品问题（会话数）", "requests": "买家诉求（会话数）", "events": "平台节点（会话数）"}


def _rows(sheet, summary=False):
    # Read formulas as formulas, never use an arbitrary cached result as text.
    for line, row in enumerate(sheet.iter_rows(), 1):
        values = []
        for col, cell in enumerate(row, 1):
            value = cell.value
            if cell.data_type == "f":
                check(summary and col == 5 and value == f"=SUM(B{line}:D{line})"
                      and all(type(v) is int for v in values[1:4]),
                      f"{sheet.title} 第 {line} 行有非模板公式")
                value = sum(values[1:4])
            check(cell.data_type != "e", f"{sheet.title} 第 {line} 行有错误值")
            if isinstance(value, datetime):
                value = value.isoformat(sep=" ", timespec="seconds")
            elif isinstance(value, date):
                value = value.isoformat()
            values.append(value if value is not None else "")
        yield values


def _details(sheet, key, extended):
    expected = HEADERS[key].split()
    if extended and key == "orders":
        expected.extend("售后单数 售后单号 申请时间 发货状态 申请原因 售后状态快照 售后采集时间".split())
    if extended and key == "sales":
        expected[10] = "聊天内处理状态"
        expected.append("同单平台申请快照（仅供交叉核对）")
    rows = _rows(sheet)
    for _ in range(4):
        next(rows, None)
    check(next(rows, []) == expected, f"{sheet.title} 表头不符合售后分析模板")
    result = []
    for row in rows:
        if all(v == "" for v in row):
            continue
        check(len(row) <= len(expected) and isinstance(row[0], str) and row[0], f"{sheet.title} 编号或列数异常")
        row.extend([""] * (len(expected) - len(row)))
        if key == "chat":
            for i in (5, 11):
                row[i] = row[i] or None
        result.append(row)
    return result


def _index(rows, name, column=0):
    for i, row in enumerate(rows):
        if row[column] == name:
            return i
    raise ValueError("统计汇总未找到 " + name)


def _counts(row):
    check(isinstance(row[0], str) and row[0] and all(type(n) is int and n >= 0 for n in row[1:]), "统计汇总计数异常")
    return row


def _platform(rows, result):
    columns = "申请张数 去重订单 退款成功 已关闭 其他状态 期前订单".split()
    for key, label in [("platformSummary", "平台售后 · 按申请时间"), ("reasonSummary", "已发货 · 申请原因")]:
        pos = _index(rows, label)
        check(rows[pos][1:] == columns, "平台汇总列不符")
        block = result[key] = []
        for row in rows[pos+1:]:
            if row[1] == "":
                break
            _counts(row)
            check(row[1] == sum(row[3:6]) and row[1] >= row[2] >= row[6], "平台售后申请数量不符")
            block.append(row)
    p = result["platformSummary"]
    check(len(p) == 3 and all(p[2][i] == p[0][i] + p[1][i] for i in (1, 3, 4, 5)), "平台申请合计不符")
    check(all(sum(r[i] for r in block) == p[1][i] for i in (1, 3, 4, 5)), "已发货原因合计不符")
    return pos + len(block) + 1


def _summary(sheet):
    rows = [(row + [""] * 7)[:7] for row in _rows(sheet, summary=True)]
    check(len(rows) >= 20, "统计汇总不完整")
    heading, caption = str(rows[1][0]), str(rows[2][0])
    extended = rows[4][0] == "平台售后 · 按申请时间"
    result = dict(shop_id="", mall_id="", generated="", coverage="", period="全部已入库", displayTitle="")
    start = _index(rows, "订单范围" if extended else "范围")
    check(rows[start][1:] == "订单数 有聊天订单 去重会话 去重消息 售后会话 待核实会话".split(), "订单汇总表头不符")
    result["summary"] = [_counts(row) for row in rows[start+1:start+4]]
    check(len(result["summary"]) == 3, "订单汇总行数不符")
    highlights, guidance = [], []
    if extended:
        metadata = re.fullmatch(r"(.+?)\s+(\d{4}-\d\d-\d\d\s*至\s*\d{4}-\d\d-\d\d)（北京时间）\s*·\s*(.+)", caption)
        check(metadata, "缺少查询范围或采集截止说明")
        result["shop"], result["period"], result["coverage"] = metadata.groups()
        result["displayTitle"] = result["title"] = re.split(r"[|｜]", heading, 1)[0].strip()
        after_table = _platform(rows, result)
        # The extended template reserves three lines for its leading conclusions.
        guidance = [rows[after_table][0], rows[start-1][0]]
        highlights = [x[0] for x in rows[after_table+1:after_table+4] if x[0]]
    else:
        metadata = re.fullmatch(r"(.+?)（([^（）]*)）\s+(.+?)\s+(\d{4}-\d\d-\d\d)\s+查询", caption, re.S)
        check(metadata, "无法识别店铺和查询日期")
        result["shop"], result["mall_id"], result["title"], result["generated"] = metadata.groups()
    goods = re.search(r"(\d+)(?:\s+订单会话分析)?\s*$", heading)
    check(goods, "无法识别商品 ID")
    result["goods"] = goods[1]

    pos = _index(rows, "复核项目", 3) + 1
    info = result["info"] = [_counts(row[3:5]) for row in rows[pos:pos+8]]
    check([r[0] for r in info] == "订单单品反馈 订单混聊反馈 仅消息反馈 全部反馈 全部会话 全部消息 退款状态待核 关联号待核".split(),
          "复核项目缺失或顺序不符")
    status = result["status"] = []
    for row in rows[pos:]:
        if row[1] == "":
            break
        status.append(_counts(row[:2]))
    for key, heading in GROUPS.items():
        first = _index(rows, heading)
        check(rows[first][1:5] == ["有订单单品", "有订单混聊", "仅消息", "合计"], "分类汇总表头不符")
        group = result[key] = []
        for row in rows[first+1:]:
            if not row[0] or row[0] == "未识别到相关记录":
                break
            group.append(_counts(row[:4]))
            check(row[4] == sum(row[1:4]), "分类合计不符")

    notes = [row[0] for row in rows[_index(rows, "口径、风险与复核建议")+1:] if row[0]]
    # Standard reports put free-form findings immediately before the generated methodology.
    boundary = next((i for i, text in enumerate(notes)
                     if re.match(r"优先核查 \d+ 段 S 级风险反馈|订单覆盖 \d{4}-|未匹配本款订单，以下|按北京时间 .*售后申请或聊天时间统计", text)), 0)
    result["findings"] = highlights + notes[:boundary]
    result["notes"] = highlights + notes + guidance
    return result


def _validate(result):
    orders, chat, info = result["orders"], result["chat"], result["info"]
    check(len(orders) == result["summary"][-1][1] == len({r[0] for r in orders}), "订单条数不符或订单重复")
    check(all(r[10] == result["goods"] and r[1] == result["shop"] for r in orders)
          and all(r[6] == result["shop"] for r in chat), "明细中混入其他商品或店铺")
    check(len(chat) == info[5][1] and len({r[0] for r in chat}) == info[4][1], "聊天记录数量不符")
    check(len({r[1] for r in result["issues"]}) == info[3][1] == sum(r[1] for r in info[:3]), "反馈会话数量不符")
    titles = Counter(r[2] for r in orders if r[2])
    if titles:
        result["title"] = titles.most_common(1)[0][0]
    if not result["coverage"]:
        dates = [r[1][:10] for r in chat] or [r[3][:10] for r in orders]
        if dates:
            result["coverage"] = ("聊天" if chat else "订单") + f"覆盖 {min(dates)} 至 {max(dates)}"
    if "platformSummary" in result:
        start, end = result["period"][:10], result["period"][-10:]
        check(start <= end and all(start <= row[1][:10] <= end for row in chat), "聊天消息超出指定日期范围")
        applications = set()
        for row in orders:
            n = row[12]
            check(type(n) is int and all(len(v.splitlines()) == n for v in row[13:19]), "售后单明细不齐")
            check(row[3][:10] <= end and all(start <= t[:10] <= end for t in row[14].splitlines()),
                  "订单或售后申请日期异常")
            applications.update(row[13].splitlines())
        totals = result["platformSummary"][-1]
        check(len(applications) == sum(r[12] for r in orders) == totals[1]
              and sum(r[12] > 0 for r in orders) == totals[2], "售后单号重复或平台申请数不符")
        for j in (0, 1):
            group = [row for row in orders if (row[3][:10] < start) == bool(j)]
            check([len(group), sum(row[6] > 0 for row in group)] == result["summary"][j][1:3],
                  "期内或历史关联订单数量不符")
        orders = [r for r in orders if r[3][:10] >= start]
    check(Counter(r[4] for r in orders) == dict(result["status"]), "订单状态与汇总不一致")


def load_workbook_report(path: Path) -> dict:
    """Import only local, pre-reviewed standard or extended skill reports."""
    import openpyxl

    try:
        with ZipFile(path) as archive:
            for name in archive.namelist():
                check(not name.startswith("xl/externalLinks/"), "工作簿包含外部链接")
                if name.endswith(".rels"):
                    links = ElementTree.fromstring(archive.read(name))
                    check(all(link.get("TargetMode") != "External" for link in links), "工作簿包含外部链接")
        wb = openpyxl.load_workbook(path, read_only=True, data_only=False, keep_links=False)
        try:
            check(wb.sheetnames == SHEETS, "需要技能导出的售后分析五表工作簿")
            result = _summary(wb.worksheets[0])
            for sheet, key in zip(wb.worksheets[1:], HEADERS):
                result[key] = _details(sheet, key, "platformSummary" in result)
        finally:
            wb.close()
        _validate(result)
        return result
    except (BadZipFile, ElementTree.ParseError, IndexError, TypeError, AttributeError, KeyError) as error:
        raise ValueError("售后分析工作簿损坏或字段格式不符") from error
