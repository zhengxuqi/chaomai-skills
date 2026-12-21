"""Read-only client for the company's stateless, JSON Streamable HTTP MCP service."""

from collections import deque
from copy import copy
from datetime import date
import base64
import hashlib
import hmac
import http.client
import json
import os
from pathlib import Path
import re
import ssl
from threading import Lock
import time
from urllib.parse import urlsplit

from skill_update import VERSION


_ASSETS = Path(__file__).resolve().parents[1] / "assets"
# Bind both the service URL and the trust root to this release. The public
# distribution contains only this digest, never the profile or a credential.
_PROFILE_DIGEST = "5272961f61c5cf20829d01ee0497e5289402e8a3ee1caaa684d0b723042ff475"
_VERSIONS = ("2025-11-25", "2025-06-18", "2025-03-26")
_WIDTHS = {
    "query_products": 2, "query_orders": 10, "query_after_sales": 10,
    "query_product_conversations": 11,
}
_JST_TOOL = "query_jst_shop_products"
_JST_DATASET = "mcp_jst_shop_products"
_JST_FIELDS = (
    "platform_code", "platform", "core_shop_id", "jst_shop_id", "shop_name",
    "product_id", "platform_shop_product_code", "online_style_code",
    "online_product_code", "system_product_code", "system_product_name",
    "online_product_name", "online_color_spec", "jst_match_type", "is_combine",
    "jst_style_code", "jst_single_style_code_raw", "jst_style_code_discarded",
    "jst_combine_style_code", "jst_component_sku_ids", "jst_component_style_codes",
    "jst_product_status", "shop_link_listing_status", "shop_price",
    "group_order_price", "online_stock", "in_stock_quantity", "shipping_mode",
    "in_stock_shipping_hours", "stock_sync_status", "sales_yesterday",
    "sales_last_3_days", "sales_last_7_days", "sales_last_15_days",
    "sales_last_30_days", "payment_refund_rate_last_14_days", "image_url",
    "style_image_url", "platform_product_created_at", "last_updated_at",
    "imported_at",
)
_JST_FIELD_SET = frozenset(_JST_FIELDS)
_JST_DEFAULT_COLUMNS = (
    "shop_name", "core_shop_id", "product_id", "platform_shop_product_code",
    "online_style_code", "online_product_code", "system_product_code",
    "system_product_name", "online_product_name", "online_color_spec",
    "jst_match_type", "is_combine", "jst_style_code", "jst_style_code_discarded",
    "jst_combine_style_code", "jst_component_sku_ids", "jst_component_style_codes",
    "shop_link_listing_status",
)
_JST_MATCH_TYPES = frozenset(("single", "combine", "both", "no_system_code", "unmatched"))
_JST_BOOL_FIELDS = frozenset(("is_combine", "jst_style_code_discarded"))
_JST_INT_FIELDS = frozenset((
    "core_shop_id", "online_stock", "in_stock_quantity",
    "sales_yesterday", "sales_last_3_days", "sales_last_7_days",
    "sales_last_15_days", "sales_last_30_days",
))
_JST_ARRAY_FIELDS = frozenset(("jst_component_sku_ids", "jst_component_style_codes"))
_JST_KEYS = frozenset(("dataset", "data_as_of", "columns", "rows", "row_count", "next_cursor"))
_ALLOWED_TOOLS = frozenset(_WIDTHS) | {"query_chat_records", _JST_TOOL}
_MAX_RESPONSE = 6 * 1024 * 1024
_CHAT_FIELDS = {"shop_name", "platform", "thread_id", "message_time", "sender_type", "content_type", "text"}
_CURSOR = re.compile(r"[A-Za-z0-9_-]{1,1024}")
_BAD_PAGE = "MCP 分页内容不完整或与查询条件不符，已停止生成报告。"
_BAD_REPLY = "MCP 服务响应格式异常，请核实 BI 服务版本。"
_HTTP_ERRORS = {
    400: "MCP 请求无效，请核对商品、日期和分页条件。",
    401: "个人 MCP 令牌无效或已撤销，请在 BI 个人 MCP 连接页核对。",
    403: "当前账号或来源无权访问，请核对 BI 店铺、MCP 店铺和接口授权。",
    404: "新版 BI MCP 接口未启用，请联系管理员。",
    413: "MCP 数据页过大，请减少每页条数或缩小查询范围。",
    429: "MCP 查询过于频繁，请稍后重试。",
    503: "BI 数据源暂不可用，请稍后重试。",
    504: "MCP 查询超时，请缩小日期或商品范围。",
}


class MCPError(Exception):
    """Safe to display. Never include upstream payloads, credentials or local file contents."""


def _token() -> str:
    token = os.getenv("BI_MCP_TOKEN")
    if not token:
        path = os.getenv("BI_MCP_TOKEN_FILE")
        local = os.getenv("LOCALAPPDATA")
        if not path and not local:
            raise MCPError("未配置个人 MCP 令牌，请设置 BI_MCP_TOKEN 或 BI_MCP_TOKEN_FILE。")
        try:
            if path:
                with Path(path).open("rb") as handle:
                    data = handle.read(6145)
                if len(data) > 6144:
                    raise ValueError
                token = data.decode("utf-8-sig").strip()
            else:
                from credential import read_protected
                token = read_protected()
        except (OSError, ValueError, KeyError):
            raise MCPError("请先在本机终端运行 Skill 的 scripts/credential.py 配置 BI 连接码。") from None
    return token


def _connection(code):
    """Accept a private BI connection code or a locally provisioned profile."""
    if not isinstance(code, str) or len(code) > 6144:
        raise MCPError("请在 BI 个人 MCP 连接页重新复制连接码。")
    try:
        if code.startswith("cm1."):
            _, packed, token = code.split(".")
            if not re.fullmatch(r"[a-zA-Z0-9_-]+", packed):
                raise ValueError
            raw = base64.urlsafe_b64decode(packed + "=" * (-len(packed) % 4))
            profile = json.loads(raw.decode("utf8"), object_pairs_hook=_unique)
            if not isinstance(profile, dict) or set(profile) != {"url", "ca"}:
                raise ValueError
            url, pem = profile["url"], profile["ca"]
        else:
            token = code
            if not re.fullmatch(r"bi_local_[A-Za-z0-9_-]{43}", token):
                raise ValueError
            url = (_ASSETS / "service-url.txt").read_text("ascii").strip()
            pem = (_ASSETS / "chaomai-private-root-ca.crt").read_text("ascii")
        if not isinstance(url, str) or not isinstance(pem, str):
            raise ValueError
        der = ssl.PEM_cert_to_DER_cert(pem.strip())
        if ssl.DER_cert_to_PEM_cert(der).strip() != pem.strip().replace("\r\n", "\n"):
            raise ValueError
        digest = hashlib.sha256(url.encode("ascii") + b"\0" + der).hexdigest()
        if digest != _PROFILE_DIGEST:
            raise ValueError
        parsed = urlsplit(url)
        if parsed.scheme != "https" or not parsed.hostname or not parsed.port:
            raise ValueError
        if not re.fullmatch(r"bi_local_[A-Za-z0-9_-]{43}", token):
            raise ValueError
        return token, parsed, ssl.DER_cert_to_PEM_cert(der)
    except (OSError, TypeError, ValueError, RecursionError):
        raise MCPError("请从 BI 第 2 步选择“复制连接码”，在本机终端粘贴完整内容。") from None


def _unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError
    return obj


def _invalid_constant(value):
    raise ValueError


def _read_result(body, rpc_id):
    try:
        obj = json.loads(body.decode("utf-8"), object_pairs_hook=_unique, parse_constant=_invalid_constant)
    except (ValueError, RecursionError):
        raise MCPError(_BAD_REPLY) from None
    if (not isinstance(obj, dict) or obj.get("jsonrpc") != "2.0"
            or type(obj.get("id")) is not int or obj["id"] != rpc_id):
        raise MCPError(_BAD_REPLY)
    if "error" in obj:
        raise MCPError("MCP 调用失败，请核对服务版本和查询参数。")
    if not isinstance(obj.get("result"), dict):
        raise MCPError(_BAD_REPLY)
    return obj["result"]


def _check_jst_value(field, value):
    if value is None:
        return True
    if field in _JST_BOOL_FIELDS:
        return type(value) is bool
    if field in _JST_INT_FIELDS:
        return type(value) is int
    if field in _JST_ARRAY_FIELDS:
        return isinstance(value, list) and all(isinstance(item, str) for item in value)
    if field in ("shop_price", "group_order_price", "payment_refund_rate_last_14_days"):
        return isinstance(value, (str, int, float)) and type(value) is not bool
    return isinstance(value, str)


def _check_jst_page(args, page):
    if not isinstance(page, dict) or page.keys() != _JST_KEYS or page["dataset"] != _JST_DATASET:
        raise MCPError(_BAD_PAGE)
    expected_cols = args.get("columns", list(_JST_DEFAULT_COLUMNS))
    if (not isinstance(expected_cols, list) or not expected_cols
            or any(not isinstance(c, str) or c not in _JST_FIELD_SET for c in expected_cols)
            or len(set(expected_cols)) != len(expected_cols)):
        raise MCPError(_BAD_PAGE)
    cols = page["columns"]
    if not isinstance(cols, list) or cols != expected_cols:
        raise MCPError(_BAD_PAGE)
    rows = page["rows"]
    limit = args.get("limit", 100)
    if (not isinstance(rows, list) or type(limit) is not int or not 1 <= limit <= 500
            or len(rows) > limit or page["row_count"] != len(rows)):
        raise MCPError(_BAD_PAGE)
    data_as_of = page["data_as_of"]
    if data_as_of is not None and not isinstance(data_as_of, str):
        raise MCPError(_BAD_PAGE)
    expected_keys = set(cols)
    product_ids = set(args["product_ids"]) if "product_ids" in args else None
    shop_name = args.get("shop_name")
    match_types = set(args["jst_match_types"]) if "jst_match_types" in args else None
    for row in rows:
        if not isinstance(row, dict) or row.keys() != expected_keys:
            raise MCPError(_BAD_PAGE)
        if any(not _check_jst_value(col, row[col]) for col in cols):
            raise MCPError(_BAD_PAGE)
        if shop_name is not None and "shop_name" in row and row["shop_name"] != shop_name:
            raise MCPError(_BAD_PAGE)
        if product_ids is not None and "product_id" in row and row["product_id"] not in product_ids:
            raise MCPError(_BAD_PAGE)
        if "jst_match_type" in row and row["jst_match_type"] not in _JST_MATCH_TYPES:
            raise MCPError(_BAD_PAGE)
        if match_types is not None and "jst_match_type" in row and row["jst_match_type"] not in match_types:
            raise MCPError(_BAD_PAGE)
        if "is_combine" in args and "is_combine" in row and row["is_combine"] is not args["is_combine"]:
            raise MCPError(_BAD_PAGE)
        if args.get("listed_only") and "shop_link_listing_status" in row and row["shop_link_listing_status"] != "是":
            raise MCPError(_BAD_PAGE)
    return _JST_DATASET


def _check_page(name, args, page):
    if name == _JST_TOOL:
        return _check_jst_page(args, page)
    chat = name == "query_chat_records"
    data_key = "messages" if chat else "rows"
    keys = {"from_date", "to_date", data_key, "next_cursor"}
    if not chat:
        keys.add("summary")
    if not isinstance(page, dict) or page.keys() != keys:
        raise MCPError(_BAD_PAGE)
    rows = page[data_key]
    limit = args.get("limit", 50 if chat else 100)
    if (not isinstance(rows, list) or type(limit) is not int
            or not 1 <= limit <= (100 if chat else 1000) or len(rows) > limit):
        raise MCPError(_BAD_PAGE)
    if chat:
        if any(not isinstance(row, dict) or row.keys() != _CHAT_FIELDS
               or any(not isinstance(v, str) for v in row.values())
               or ("shop_name" in args and row["shop_name"] != args["shop_name"]) for row in rows):
            raise MCPError(_BAD_PAGE)
    else:
        summary = page["summary"]
        if not isinstance(summary, dict) or not summary.get("shop_name") or summary["shop_name"] != args.get("shop_name"):
            raise MCPError(_BAD_PAGE)
        if any(not isinstance(row, list) or len(row) != _WIDTHS[name] for row in rows):
            raise MCPError(_BAD_PAGE)
        goods = args.get("goods_ids")
        if name == "query_product_conversations":
            for row in rows:
                scope = row[7]
                if not isinstance(scope, list) or not scope or any(
                        not isinstance(g, str) or (goods and g not in goods) for g in scope):
                    raise MCPError(_BAD_PAGE)
                for links in row[8:10]:
                    if not isinstance(links, list) or any(
                            not isinstance(link, list) or len(link) != 2 or link[0] not in scope
                            or not isinstance(link[1], str) for link in links):
                        raise MCPError(_BAD_PAGE)
        elif goods:
            index = -1 if name == "query_after_sales" else 0
            if any(row[index] not in goods for row in rows):
                raise MCPError(_BAD_PAGE)
    start, end = page["from_date"], page["to_date"]
    if chat and start is None and end is None and not rows and page["next_cursor"] is None:
        return None, None
    try:
        first, last = date.fromisoformat(start), date.fromisoformat(end)
    except (TypeError, ValueError):
        raise MCPError(_BAD_PAGE) from None
    if (first.isoformat() != start or last.isoformat() != end or first > last
            or (last - first).days + 1 != args.get("days", 1) or args.get("end_date", end) != end):
        raise MCPError(_BAD_PAGE)
    return start, end


class _QueryQuota:
    """One sliding window shared by the order and conversation readers of a job."""

    def __init__(self):
        self.lock = Lock()
        self.starts = deque(maxlen=40)
        self.last_backoff = 0

    def acquire(self):
        with self.lock:
            if len(self.starts) == self.starts.maxlen:
                delay = self.starts[0] + 60.5 - time.monotonic()
                if delay > 0:
                    time.sleep(delay)
            started = time.monotonic()
            self.starts.append(started)
            return started

    def backoff(self, started, delay):
        # Pause both workers once if their in-flight requests hit the same 429.
        with self.lock:
            if started >= self.last_backoff:
                time.sleep(delay)
                self.last_backoff = time.monotonic()


class MCPClient:
    def __init__(self, token=None):
        self._token, self._endpoint, self._trust = _connection(_token() if token is None else token)
        self._protocol = None
        self._tools = None
        self._id = 0
        self._tls = None
        self._quota = _QueryQuota()
        self.on_release = None
        self._release = None

    def worker(self):
        # Stateless service. Reuse discovery and quota, never mutable request state.
        other = copy(self)
        other._tls = None
        return other

    def checkpoint_key(self, scope):
        domain = b"pdd-snapshot-v1\0" + _PROFILE_DIGEST.encode("ascii") + b"\0"
        return hmac.digest(self._token.encode("ascii"), domain + scope, "sha256")

    def _post(self, payload, *, protocol):
        """The only network transport. HTTPSConnection never follows redirects."""
        if not re.fullmatch(r"bi_local_[A-Za-z0-9_-]{43}", self._token):
            raise MCPError("BI 个人令牌格式不正确。")
        if self._tls is None:
            ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
            try:
                ctx.load_verify_locations(cadata=self._trust)
            except OSError:
                raise MCPError("无法加载 BI 专用根证书，请检查 Skill 安装。") from None
            self._tls = ctx
        headers = {
            "Authorization": "Bearer " + self._token,
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
        }
        if protocol:
            headers["MCP-Protocol-Version"] = protocol
        if self.on_release and payload.get("method") == "initialize":
            headers["X-Chaomai-Pdd-Update"] = "1"
        body = json.dumps(payload, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")
        if len(body) > 32768:
            raise MCPError("MCP 请求过大，请减少查询参数。")
        conn = http.client.HTTPSConnection(self._endpoint.hostname, self._endpoint.port, timeout=70, context=self._tls)
        try:
            conn.request("POST", self._endpoint.path, body=body, headers=headers)
            response = conn.getresponse()
            return response.status, dict(response.getheaders()), response.read(_MAX_RESPONSE + 1)
        finally:
            conn.close()

    def _rpc(self, method, params, *, notify=False):
        payload = {"jsonrpc": "2.0", "method": method, "params": params}
        if not notify:
            self._id += 1
            payload["id"] = self._id
        for attempt in range(3):
            started = self._quota.acquire() if method == "tools/call" else time.monotonic()
            try:
                status, headers, body = self._post(payload, protocol=self._protocol)
            except ssl.SSLError:
                raise MCPError("BI HTTPS 证书验证失败，请联系管理员核对根证书和服务器证书。") from None
            except TimeoutError:
                raise MCPError(_HTTP_ERRORS[504]) from None
            except (http.client.HTTPException, OSError, ValueError, TypeError, RecursionError):
                raise MCPError("无法完成 BI MCP 请求，请核对网络和查询参数。") from None
            if len(body) > _MAX_RESPONSE:
                raise MCPError(_HTTP_ERRORS[413])
            headers = {k.lower(): v for k, v in headers.items()}
            if status == 429 and attempt < 2:
                wait = headers.get("retry-after", "")
                # BI limits each employee to 40 queries over a rolling 60 seconds.
                delay = max(1, min(int(wait), 120)) if re.fullmatch(r"[0-9]{1,3}", wait) else 61
                self._quota.backoff(started, delay)
                continue
            if status != (202 if notify else 200):
                raise MCPError(_HTTP_ERRORS.get(status, "BI MCP 未正常响应，请检查服务和网络。"))
            if notify:
                return None
            if headers.get("content-type", "").partition(";")[0].lower().strip() != "application/json":
                raise MCPError(_BAD_REPLY)
            result = _read_result(body, self._id)
            if method == "initialize":
                self._release = headers.get("x-chaomai-pdd-release")
            return result

    def connect(self) -> set[str]:
        self._tools = self._protocol = None
        session = self._rpc("initialize", {
            "protocolVersion": _VERSIONS[0],
            "capabilities": {},
            "clientInfo": {"name": "pdd-after-sales-analysis", "version": VERSION},
        })
        if session.get("protocolVersion") not in _VERSIONS:
            raise MCPError("当前 BI MCP 协议版本不兼容。")
        self._protocol = session["protocolVersion"]
        self._rpc("notifications/initialized", {}, notify=True)
        tools = self._rpc("tools/list", {}).get("tools")
        if not isinstance(tools, list) or any(
            not isinstance(t, dict) or not isinstance(t.get("name"), str) or not t["name"] for t in tools
        ):
            raise MCPError(_BAD_REPLY)
        self._tools = frozenset(t["name"] for t in tools)
        if self.on_release and self._release:
            self.on_release(self._release, self._tools)
        return set(self._tools)

    def call(self, name, args) -> dict:
        if name not in _ALLOWED_TOOLS:
            raise MCPError("Skill 不支持此 MCP 工具。")
        if self._tools is None:
            self.connect()
        if name not in self._tools:
            raise MCPError(f"缺少 {name} 权限，请核对 BI 接口授权和店铺范围。")
        result = self._rpc("tools/call", {"name": name, "arguments": args})
        if result.get("isError") is not False:
            raise MCPError("MCP 查询失败，请核对店铺和接口权限、查询范围及数据源状态。")
        data = result.get("structuredContent")
        if not isinstance(data, dict):
            raise MCPError(_BAD_REPLY)
        return data

    def pages(self, name, args):
        """Iterate a stable range, including empty conversation days with a next cursor."""
        params = dict(args)
        seen = set()
        if "cursor" in params:
            if not isinstance(params["cursor"], str) or not _CURSOR.fullmatch(params["cursor"]):
                raise MCPError(_BAD_PAGE)
            seen.add(params["cursor"])
        period = None
        while True:
            page = self.call(name, params)
            dates = _check_page(name, params, page)
            if period is not None and dates != period:
                raise MCPError(_BAD_PAGE)
            period = dates
            cursor = page["next_cursor"]
            if cursor is not None:
                if not isinstance(cursor, str) or not _CURSOR.fullmatch(cursor) or cursor in seen:
                    raise MCPError("MCP 分页游标无效或重复，请缩小日期范围后重新提取。")
                seen.add(cursor)
            yield page
            if cursor is None:
                return
            params = {**params, "cursor": cursor}
