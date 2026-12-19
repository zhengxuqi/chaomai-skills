"""Install only a BI-approved release from the public Skill repository."""

from contextlib import contextmanager
import hashlib
import http.client
from io import BytesIO
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time
from zipfile import ZipFile

VERSION = "1.2.0"
_ROOT = Path(__file__).resolve().parents[1]
_NAME = "pdd-after-sales-analysis"
_RELEASE = "release.json"
_MAX = 2 * 1024 * 1024
_NUMBER = r"(?:0|[1-9][0-9]{0,5})"
_VERSION = rf"{_NUMBER}\.{_NUMBER}\.{_NUMBER}"
_FILES = frozenset((
    "SKILL.md", "agents/openai.yaml", "references/review.md",
    "assets/compare.css", "assets/compare.js", "assets/dashboard.css",
    "assets/dashboard.html", "assets/dashboard.js", "scripts/comparison.py",
    "scripts/credential.py", "scripts/export.mjs", "scripts/extract.py",
    "scripts/html_report.py", "scripts/mcp_client.py", "scripts/records.py",
    "scripts/report.py", "scripts/run.py", "scripts/skill_update.py",
    "scripts/stdio.py", "scripts/workbook.py",
))


def _require(condition):
    if not condition:
        raise ValueError("invalid Skill release")


def _digest(data):
    return hashlib.sha256(data.replace(b"\r\n", b"\n")).hexdigest()


def _validate(files, version, digest=None):
    manifest = files[_RELEASE]
    if digest is not None:
        _require(_digest(manifest) == digest)
    expected = {name: _digest(files[name]) for name in _FILES}
    _require(json.loads(manifest) == {"version": version, "files": expected})
    _require(f'VERSION = "{version}"'.encode() in files["scripts/skill_update.py"].splitlines())


def _installed(root):
    files = {}
    for name in _FILES | {_RELEASE}:
        path = root / name
        _require(path.resolve(strict=True) == path and not path.is_symlink())
        _require(path.is_file() and path.stat().st_size <= _MAX)
        files[name] = path.read_bytes()
    _validate(files, VERSION)
    return files


def _download(version):
    # A separate HTTPS connection receives no BI headers, session data or user input.
    _require(re.fullmatch(_VERSION, version))
    conn = http.client.HTTPSConnection("codeload.github.com", timeout=5)
    try:
        deadline = time.monotonic() + 12
        conn.request("GET", "/zhengxuqi/chaomai-skills/zip/refs/tags/v" + version)
        response = conn.getresponse()
        _require(response.status == 200)
        buf = bytearray()
        while True:
            chunk = response.read1(65536)
            if not chunk:
                return bytes(buf)
            buf.extend(chunk)
            _require(len(buf) <= _MAX and time.monotonic() < deadline)
    finally:
        conn.close()


def _unpack(blob, version, digest):
    # Only exact, fixed filenames can become destinations. Never extract the archive.
    prefix = f"chaomai-skills-{version}/{_NAME}/"
    wanted = {prefix + name: name for name in _FILES | {_RELEASE}}
    files = {}
    with ZipFile(BytesIO(blob)) as archive:
        _require(len(archive.infolist()) <= 128)
        total = 0
        for entry in archive.infolist():
            if entry.is_dir() or entry.filename == f"chaomai-skills-{version}/README.md":
                continue
            name = wanted.get(entry.filename)
            total += entry.file_size
            _require(name and name not in files and total <= _MAX)
            _require(entry.orig_filename == entry.filename and not stat.S_ISLNK(entry.external_attr >> 16))
            files[name] = archive.read(entry)
    _validate(files, version, digest)
    for name in _FILES:
        if name.endswith(".py"):
            compile(files[name], name, "exec")
    return files


@contextmanager
def _locked(root):
    # The OS releases the lock even if a desktop agent terminates Python.
    path = root / ".pdd-update.lock"
    _require(path.resolve() == path and not path.is_symlink())
    with path.open("a+b") as handle:
        handle.seek(0)
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def _preflight(folder, after):
    # Verify the new imports under the local interpreter before replacing anything.
    scripts = folder / "scripts"
    scripts.mkdir()
    for name in _FILES:
        if name.endswith(".py"):
            (folder / name).write_bytes(after[name])
    env = {k: os.environ[k] for k in ("SYSTEMROOT", "WINDIR", "TEMP", "TMP") if k in os.environ}
    subprocess.run(
        [sys.executable, "-I", "-B", "-X", "utf8", "-c",
         "import sys; sys.path.insert(0, sys.argv[1]); import extract, run, credential", str(scripts)],
        cwd=folder, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL, check=True, timeout=8,
    )


def _apply(root, before, after):
    # Stage only the reviewed public files. Keep private assets and user files in place.
    changed = [name for name in sorted(_FILES) if before[name] != after[name]] + [_RELEASE]
    folder = Path(tempfile.mkdtemp(prefix=".pdd-stage-", dir=root))
    keep = False
    try:
        _preflight(folder, after)
        pending = []
        for name in changed:
            new, old = folder / (name + ".new"), folder / "backup" / name
            new.parent.mkdir(parents=True, exist_ok=True)
            old.parent.mkdir(parents=True, exist_ok=True)
            new.write_bytes(after[name])
            old.write_bytes(before[name])
            pending.append((root / name, new, old))
        _require(_installed(root) == before)
        replaced = []
        marker = folder / "installing"
        marker.touch()
        try:
            for dest, new, old in pending:
                os.replace(new, dest)
                replaced.append((dest, old))
        except BaseException:
            for dest, old in reversed(replaced):
                try:
                    os.replace(old, dest)
                except OSError:
                    keep = True
            if keep:
                sys.exit("文件占用，未能完整回退，已保留备份。请关闭其他任务并从 BI 第 1 步重新安装。")
            raise
    finally:
        if not keep:
            shutil.rmtree(folder, ignore_errors=True)


def check_installation(root=_ROOT):
    if any(root.glob(".pdd-stage-*/installing")):
        sys.exit("安装尚未完成，请稍后重试。如果上次安装已中断，请从 BI 第 1 步重新安装并保留个人配置。")


def install(offer, root=_ROOT):
    """Returns a new version only after an authenticated, verified upgrade."""
    match = re.fullmatch(rf"({_VERSION}):([0-9a-f]{{64}})", offer or "")
    if not match or os.getenv("PDD_SKILL_AUTO_UPDATE") == "0":
        return None
    version, digest = match.groups()
    if tuple(map(int, version.split("."))) <= tuple(map(int, VERSION.split("."))):
        return None
    if (root / ".git").exists() or (root.parent / ".git").exists():
        return None
    try:
        with _locked(root):
            check_installation(root)
            before = _installed(root)
            after = _unpack(_download(version), version, digest)
            _apply(root, before, after)
    except Exception:
        # Never print transport exceptions, local paths, command arguments or tokens.
        print(f"本次未更新，继续使用售后分析 Skill v{VERSION}。", file=sys.stderr, flush=True)
        return None
    return version
