"""Project-local stdio bridge to the same authorized HTTPS MCP as the report client."""

import json
import sys
from pathlib import Path

if sys.flags.isolated:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
from mcp_client import MCPClient, MCPError, _WIDTHS, _VERSIONS


def dispatch(msg, create=MCPClient):
    method = msg["method"]
    params = msg.get("params", {})
    if not isinstance(params, dict):
        raise ValueError
    if method == "initialize":
        v = params.get("protocolVersion")
        return {
            "protocolVersion": v if v in _VERSIONS else _VERSIONS[0],
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": {"name": "chaomai-bi", "version": "2.0.0"},
        }
    if method == "ping":
        return {}
    allowed = set(_WIDTHS) | {"query_chat_records"}
    if method == "tools/list":
        try:
            c = create()
            enabled = c.connect() & allowed
            catalog = c._rpc("tools/list", {})
            return {"tools": [d for d in catalog["tools"] if d["name"] in enabled]}
        except MCPError:
            return {"tools": []}
    if method == "tools/call":
        name = params["name"]
        args = params.get("arguments", {})
        if name not in allowed or not isinstance(args, dict):
            raise ValueError
        data = create().call(name, args)
        return {
            "structuredContent": data,
            "content": [{"type": "text", "text": json.dumps(data, ensure_ascii=False)}],
            "isError": False,
        }
    raise ValueError


def main():
    for line in sys.stdin.buffer:
        reply = {"jsonrpc": "2.0", "id": None}
        try:
            if len(line) > 65536:
                raise ValueError
            msg = json.loads(line)
            if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0":
                raise ValueError
            if "id" not in msg:
                continue
            if type(msg["id"]) not in (int, str):
                raise ValueError
            reply["id"] = msg["id"]
            reply["result"] = dispatch(msg)
        except MCPError as e:
            reply["result"] = {"isError": True, "content": [{"type": "text", "text": str(e)}]}
        except Exception:
            reply["error"] = {"code": -32602, "message": "无效的 BI MCP 请求"}
        sys.stdout.buffer.write(json.dumps(reply, ensure_ascii=False).encode("utf8") + b"\n")
        sys.stdout.buffer.flush()


if __name__ == "__main__":
    main()
