"""Windows per-user protected credential for the BI MCP client. No secrets in argv."""

import getpass
import os
from pathlib import Path
import ctypes
import sys
from tempfile import NamedTemporaryFile


def _path():
    return Path(os.environ["LOCALAPPDATA"]) / "ChaomaiBI" / "mcp" / "personal.dpapi"


def _protect(value, *, encrypt):
    if os.name != "nt":
        raise OSError("Windows required")
    class Blob(ctypes.Structure):
        _fields_ = [("length", ctypes.c_uint32), ("data", ctypes.c_void_p)]

    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    free = ctypes.WinDLL("kernel32", use_last_error=True).LocalFree
    free.argtypes, free.restype = [ctypes.c_void_p], ctypes.c_void_p
    api = crypt32.CryptProtectData if encrypt else crypt32.CryptUnprotectData
    api.argtypes = [
        ctypes.POINTER(Blob), ctypes.c_void_p, ctypes.POINTER(Blob),
        ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint32, ctypes.POINTER(Blob)
    ]
    api.restype = ctypes.c_int
    data = ctypes.create_string_buffer(value)
    src = Blob(len(value), ctypes.cast(data, ctypes.c_void_p))
    dest = Blob()
    # CRYPTPROTECT_UI_FORBIDDEN, current user only.
    if not api(ctypes.byref(src), None, None, None, None, 1, ctypes.byref(dest)):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        return ctypes.string_at(dest.data, dest.length)
    finally:
        ctypes.memset(dest.data, 0, dest.length)
        free(dest.data)


def read_protected():
    with _path().open("rb") as src:
        encrypted = src.read(8193)
    if not 1 <= len(encrypted) <= 8192:
        raise OSError("Invalid credential")
    return _protect(encrypted, encrypt=False).decode("ascii")


def setup():
    from mcp_client import MCPClient, MCPError

    if os.name != "nt" or not sys.stdin.isatty():
        sys.exit("请在 Windows 本机交互式终端运行。")
    token = getpass.getpass("请粘贴 BI 第 2 步的个人连接码（输入隐藏，回车确认） ").strip()
    try:
        tools = MCPClient(token).connect()
        if not tools:
            sys.exit("当前账号没有可用工具，未保存凭据。")
        encrypted = _protect(token.encode("ascii"), encrypt=True)
        if _protect(encrypted, encrypt=False) != token.encode("ascii"):
            raise OSError
        dest = _path()
        dest.parent.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(dir=dest.parent, delete=False) as f:
            f.write(encrypted)
        os.replace(f.name, dest)
        print("当前 Windows 用户的 BI 连接码已加密保存。可用接口", ", ".join(sorted(tools)))
    except MCPError as exc:
        sys.exit(str(exc))
    except (KeyError, OSError, ValueError):
        sys.exit("无法保存 BI 凭据，请检查 Windows 用户环境。")


if __name__ == "__main__":
    setup()
