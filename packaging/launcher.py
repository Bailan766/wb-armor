"""wb-armor Windows exe 入口（PyInstaller onefile）。

exe 内嵌整个应用目录 payload.zip；首次运行解压到
%LOCALAPPDATA%\\wb-armor\\<version>（可写、稳定路径，core 的 ROOT 即此处），
再启动 gui/app.py。payload 变化时按 sha256 标记重新解压覆盖，
用户生成文件（logs/、.payload、config 生成物）不在 payload 内，不受影响。

兼容 core 内部用 sys.executable 跑子进程的写法：
  wb-armor.exe -c <code>        等价 python -c
  wb-armor.exe -m wbarmor ...   等价 python -m wbarmor（在解压目录内）
  wb-armor.exe --selftest       只解压并写 selftest.txt 后退出（CI 冒烟用）
"""
from __future__ import annotations

import hashlib
import os
import runpy
import sys
import zipfile
from pathlib import Path

VERSION = "v1.3.0"


def payload_path() -> Path:
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    return base / "payload.zip"


def install_dir() -> Path:
    local = os.environ.get("LOCALAPPDATA")
    root = Path(local) if local else Path.home() / "AppData" / "Local"
    return root / "wb-armor" / VERSION


def ensure_extracted() -> Path:
    target = install_dir()
    payload = payload_path()
    digest = hashlib.sha256(payload.read_bytes()).hexdigest()
    marker = target / ".payload-sha256"
    if marker.exists() and marker.read_text(encoding="utf-8").strip() == digest:
        return target
    target.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(payload) as zf:
        zf.extractall(target)
    marker.write_text(digest, encoding="utf-8")
    return target


def main(argv: list[str]) -> int:
    if argv[:1] == ["-c"] and len(argv) >= 2:
        sys.argv = ["-c"] + argv[2:]
        exec(compile(argv[1], "<string>", "exec"), {"__name__": "__main__"})
        return 0
    target = ensure_extracted()
    if str(target) not in sys.path:
        sys.path.insert(0, str(target))
    os.chdir(target)
    if argv[:1] == ["--selftest"]:
        ok = (target / "gui" / "app.py").exists() and (target / "wbarmor" / "core.py").exists()
        (target / "selftest.txt").write_text("ok" if ok else "fail", encoding="utf-8")
        print("selftest", "ok" if ok else "fail", target)
        return 0 if ok else 1
    if argv[:1] == ["-m"] and len(argv) >= 2:
        sys.argv = [argv[1]] + argv[2:]
        runpy.run_module(argv[1], run_name="__main__")
        return 0
    runpy.run_path(str(target / "gui" / "app.py"), run_name="__main__")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
