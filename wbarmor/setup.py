"""一键安装（纯净 Windows 环境）：检测依赖 -> 引导双线登录 -> 生成配置 -> 启动。

入口是仓库根目录的「一键安装.cmd」-> scripts/setup.ps1（winget 装
Python/Node + bootstrap venv）-> 本模块（登录引导/配置/启动/自检）。
没装过 CodeBuddy/WorkBuddy 也能走完：登录在浏览器里完成，国际线走
既有 CDP 抓取注入，国内线打开登录页并提示 session 落点；某条线没
登录只 warn，不拖垮另一条。

plan() 是纯函数（吃 snapshot、吐步骤列表）可单测；run() 负责真执行，
外部动作全部可注入，方便测试时 stub。
"""
from __future__ import annotations

import shutil
import sys
from pathlib import Path

from . import upstreams

LOGIN_PAGES = {
    "intl": "https://www.codebuddy.ai",
    "cn": "https://www.codebuddy.cn/login",
}
MIN_PYTHON = (3, 10)
MIN_NODE_MAJOR = 18


def parse_version(text: str) -> tuple[int, ...]:
    """'Python 3.12.4' / 'v20.11.0' -> (3, 12, 4) / (20, 11, 0)；解析不了回 ()。"""
    digits = []
    cur = ""
    for ch in (text or ""):
        if ch.isdigit():
            cur += ch
        elif ch == "." and cur:
            digits.append(int(cur))
            cur = ""
        elif digits or cur:
            break
    if cur:
        digits.append(int(cur))
    return tuple(digits)


def plan(snap: dict, *, skip_login: bool = False, no_start: bool = False) -> list[dict]:
    """snapshot -> 步骤列表。每步 {step, action: run|skip|warn, detail}。

    snap: {python: 版本元组|None, node: 版本元组|None,
           sessions: {intl: bool, cn: bool}, lines: (Upstream,...)}
    """
    steps: list[dict] = []

    py = snap.get("python")
    if py and tuple(py) >= MIN_PYTHON:
        steps.append({"step": "python", "action": "skip",
                      "detail": "Python %s 已满足 >=%s" % (".".join(map(str, py)),
                                                          ".".join(map(str, MIN_PYTHON)))})
    else:
        steps.append({"step": "python", "action": "run",
                      "detail": "未检测到 Python >=%s，setup.ps1 会用 winget 安装"
                                % ".".join(map(str, MIN_PYTHON))})

    node = snap.get("node")
    if node and node[0] >= MIN_NODE_MAJOR:
        steps.append({"step": "node", "action": "skip",
                      "detail": "Node %s 已满足 >=%d" % (".".join(map(str, node)), MIN_NODE_MAJOR)})
    else:
        steps.append({"step": "node", "action": "run",
                      "detail": "未检测到 Node >=%d，setup.ps1 会用 winget 安装" % MIN_NODE_MAJOR})

    steps.append({"step": "venv", "action": "run",
                  "detail": "bootstrap venv + 反代依赖（fastapi/uvicorn/httpx/requests）"})

    sessions = snap.get("sessions") or {}
    for u in snap.get("lines") or upstreams.ALL:
        if skip_login:
            steps.append({"step": "login-%s" % u.name, "action": "skip",
                          "detail": "跳过登录引导（--skip-login）"})
        elif sessions.get(u.name):
            steps.append({"step": "login-%s" % u.name, "action": "skip",
                          "detail": "%s已登录（~/%s）" % (u.label, u.session_name)})
        else:
            steps.append({"step": "login-%s" % u.name, "action": "run",
                          "detail": "打开%s登录页 %s，登录后 session 落 ~/%s"
                                    % (u.label, LOGIN_PAGES[u.name], u.session_name)})

    steps.append({"step": "deploy", "action": "run",
                  "detail": "生成 Codex 配置 + config/dsh-wb.patch.yml"})
    steps.append({"step": "start", "action": "skip" if no_start else "run",
                  "detail": "跳过启动（--no-start）" if no_start else
                            "启动双线反代 + 桥（8788/8789/8792/8790）"})
    steps.append({"step": "doctor", "action": "run", "detail": "全链路自检收尾"})
    return steps


def snapshot(lines=None, home: Path | None = None) -> dict:
    home = Path.home() if home is None else home
    lines = upstreams.enabled() if lines is None else lines
    node_ver = None
    node = shutil.which("node")
    if node:
        import subprocess
        try:
            out = subprocess.run([node, "--version"], capture_output=True,
                                 text=True, timeout=5).stdout
            node_ver = parse_version(out) or None
        except Exception:
            node_ver = None
    return {
        "python": sys.version_info[:3],
        "node": node_ver,
        "sessions": {u.name: (home / u.session_name).exists() for u in upstreams.ALL},
        "lines": lines,
    }


def run(core, *, check_only: bool = False, skip_login: bool = False,
        no_start: bool = False, ask=input, open_url=None) -> tuple[bool, list[str]]:
    """真执行。check_only 只打印计划；skip_login 跳过登录引导；
    ask/open_url 可注入（测试 stub / 非交互环境）。"""
    lines = upstreams.enabled()
    snap = snapshot(lines)
    steps = plan(snap, skip_login=skip_login, no_start=no_start)
    out: list[str] = ["== wb-armor 一键安装 =="]
    for s in steps:
        out.append("[%s] %s: %s" % (s["action"], s["step"], s["detail"]))
    if check_only:
        out.append("(--check 只看计划，未执行)")
        return True, out

    # 依赖本体（Python/Node）由 setup.ps1 在进 Python 前装好；这里只兜底提示
    for s in steps:
        if s["step"] in ("python", "node") and s["action"] == "run":
            out.append("WARN %s 未就绪：请双击仓库根目录「一键安装.cmd」走 winget 安装，"
                       "或手动装好后重跑" % s["step"])

    if not skip_login:
        for u in lines:
            if snap["sessions"].get(u.name):
                continue
            out.append("-- %s未登录：%s" % (u.label, LOGIN_PAGES[u.name]))
            if u.name == "intl":
                # 国际线复用既有 CDP 登录+抓取注入
                for line in core.open_login_browser():
                    out.append("   " + line)
                try:
                    ask("   在浏览器完成国际版登录后按回车抓取注入（直接回车跳过也行）...")
                except EOFError:
                    pass
                res = core.capture_tokens()
                if res.get("ok"):
                    ok, msgs = core.save_browser_tokens(res.get("tokens", []))
                    out.append("   INJECT %s %s" % ("ok" if ok else "fail", "; ".join(msgs)))
                else:
                    out.append("   WARN 国际线未抓到 token（%s）；可稍后跑 "
                               "python -m wbarmor adv token-browser --capture --inject"
                               % (res.get("reason") or "no token"))
            else:
                if open_url is not None:
                    open_url(LOGIN_PAGES[u.name])
                else:
                    import webbrowser
                    webbrowser.open(LOGIN_PAGES[u.name])
                out.append("   已打开国内版登录页；登录后确认 ~/%s 存在，"
                           "没有也不影响国际线（doctor 会 warn）" % u.session_name)
                try:
                    ask("   国内版登录完成后按回车继续...")
                except EOFError:
                    pass

    out.append("-- 生成配置")
    for line in core.deploy_codex():
        out.append("   " + line)
    for line in core.deploy_dsh():
        out.append("   " + line)

    ok = True
    if not no_start:
        out.append("-- 启动")
        started, text = core.start_all()
        out.extend("   " + ln for ln in text.strip().splitlines() if ln.strip())
        out.append("   START ok=%s" % started)
        ok = started

    out.append("-- 自检")
    from . import doctor
    report = doctor.run(core)
    out.extend(doctor.format_report(report))
    counts = report.get("counts") or {}
    if counts.get("fail"):
        ok = False
        out.append("SETUP 完成但有 %d 项 fail，看上面 hint 修；一条线没登录属 warn 不算失败"
                   % counts["fail"])
    else:
        out.append("SETUP ok：双线/单线已就绪，日常双击「启动.cmd」或 python -m wbarmor start")
    return ok, out
