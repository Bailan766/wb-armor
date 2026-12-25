"""wb-armor 自检（doctor）：把 status / token / catalog / payload 等分散状态
汇总成一份带修复提示的体检报告。

设计：evaluate() 是纯函数，只吃 snapshot dict、只吐检查项列表，可单测；
gather_snapshot() 负责从 core 收集真实状态。CLI 与 GUI 都可复用。
"""
from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

PASS, WARN, FAIL = "pass", "warn", "fail"


def _check(name: str, status: str, detail: str, hint: str = "") -> dict:
    return {"name": name, "status": status, "detail": detail, "hint": hint}


def evaluate(snap: dict) -> list[dict]:
    """snapshot -> 检查项列表。每项 {name, status: pass|warn|fail, detail, hint}。"""
    out: list[dict] = []

    ports = snap.get("ports") or {}
    for port, label in ports.items():
        up = bool((snap.get("ports_up") or {}).get(port))
        out.append(_check(
            "port %s (%s)" % (port, label),
            PASS if up else FAIL,
            "listening" if up else "down",
            "" if up else "python -m wbarmor start",
        ))
    for port, label in (snap.get("optional_ports") or {}).items():
        up = bool((snap.get("optional_ports_up") or {}).get(port))
        out.append(_check(
            "port %s (%s, optional)" % (port, label),
            PASS,
            "listening" if up else "not enabled (WB_CODEX=1 才需要)",
        ))

    health = snap.get("health") or {}
    if health.get("ok"):
        out.append(_check("bridge /health", PASS,
                          "served=%s fallbacks=%s" % (health.get("served"), health.get("fallbacks"))))
    else:
        bridge_up = bool((snap.get("ports_up") or {}).get("8790"))
        out.append(_check("bridge /health", FAIL if bridge_up else WARN,
                          "no ok response" if bridge_up else "bridge down, skipped",
                          "python -m wbarmor logs --comp ig5 --tail 20"))

    for line in snap.get("upstreams") or []:
        name = "upstream %s (%s %s)" % (line.get("name"), line.get("label"), line.get("port"))
        if not line.get("session_exists"):
            out.append(_check(name, WARN, "session missing: %s" % line.get("session_name"),
                              "登录%s后重试，或 WB_UPSTREAMS 只开已登录的那条" % line.get("label")))
        elif not line.get("up"):
            out.append(_check(name, FAIL, "proxy down", "python -m wbarmor start"))
        else:
            out.append(_check(name, PASS, "up, endpoint %s" % line.get("endpoint")))

    sess = snap.get("session") or {}
    if not sess.get("exists") or not sess.get("access_len"):
        out.append(_check("session token", FAIL, "missing or empty",
                          "python -m wbarmor adv token-browser --capture --inject"))
    else:
        days = sess.get("days_left")
        if days is None:
            out.append(_check("session token", WARN, "expiry unknown",
                              "python -m wbarmor adv token"))
        elif days < 1:
            out.append(_check("session token", FAIL, "expires in %.1f days" % days,
                              "python -m wbarmor adv token --refresh"))
        elif days < 7:
            out.append(_check("session token", WARN, "expires in %.1f days" % days,
                              "python -m wbarmor adv token --refresh"))
        else:
            out.append(_check("session token", PASS, "%.1f days left" % days))
        if not sess.get("device_len"):
            out.append(_check("device token", WARN, "empty",
                              "python -m wbarmor adv inject --token <deviceToken>"))

    model = snap.get("model") or ""
    out.append(_check("default model", PASS if model else WARN,
                      model or "unset in ~/.codex/config.toml",
                      "" if model else "python -m wbarmor adv models --set <id>"))

    cat = snap.get("catalog") or {}
    if not cat.get("exists"):
        out.append(_check("model catalog", WARN, "missing",
                          "python -m wbarmor deploy codex"))
    elif not cat.get("model_count"):
        out.append(_check("model catalog", FAIL, "0 models",
                          "python -m wbarmor adv sync-catalog"))
    elif model and not cat.get("has_current"):
        out.append(_check("model catalog", WARN,
                          "%d models, current model not in catalog" % cat["model_count"],
                          "python -m wbarmor adv sync-catalog"))
    else:
        out.append(_check("model catalog", PASS, "%d models" % cat["model_count"]))

    payload = snap.get("payload") or {}
    if payload.get("active") and payload.get("bytes"):
        out.append(_check("payload", PASS,
                          "%s (%d bytes, %s)" % (payload["active"], payload["bytes"],
                                                  payload.get("source") or "?")))
    else:
        out.append(_check("payload", FAIL, "no active payload",
                          "python -m wbarmor adv payload --bundled"))

    for key, label, hint in (
        ("codex_cfg", "codex config", "python -m wbarmor deploy codex"),
        ("dsh_patch", "dsh patch", "python -m wbarmor deploy dsh"),
        ("templates", "workbuddy templates", "armor 命令需要 WorkBuddy 安装目录"),
    ):
        exists = bool(snap.get(key))
        out.append(_check(label, PASS if exists else WARN,
                          "present" if exists else "missing",
                          "" if exists else hint))

    tools = snap.get("tools") or {}
    on_windows = str(snap.get("platform") or "").startswith("win")
    for tool in ("python", "node", "powershell"):
        found = bool(tools.get(tool))
        if found:
            out.append(_check("tool %s" % tool, PASS, "on PATH"))
        elif tool == "powershell" and not on_windows:
            out.append(_check("tool %s" % tool, WARN, "not on PATH (non-Windows)"))
        else:
            out.append(_check("tool %s" % tool, FAIL, "not on PATH",
                              "安装 %s 并确认在 PATH 中" % tool))
    return out


def summarize(checks: list[dict]) -> dict:
    counts = {PASS: 0, WARN: 0, FAIL: 0}
    for c in checks:
        counts[c["status"]] = counts.get(c["status"], 0) + 1
    overall = FAIL if counts[FAIL] else (WARN if counts[WARN] else PASS)
    return {"overall": overall, "counts": counts, "checks": checks}


def format_report(report: dict) -> list[str]:
    mark = {PASS: "OK  ", WARN: "WARN", FAIL: "FAIL"}
    lines = ["[%s] %-28s %s" % (mark[c["status"]], c["name"], c["detail"])
             for c in report["checks"]]
    for c in report["checks"]:
        if c["status"] != PASS and c.get("hint"):
            lines.append("       -> %s" % c["hint"])
    k = report["counts"]
    lines.append("doctor: %s (pass=%d warn=%d fail=%d)"
                 % (report["overall"], k[PASS], k[WARN], k[FAIL]))
    return lines


def gather_snapshot(core) -> dict:
    """从 core 收集真实状态。core 以参数传入，避免循环 import，也方便测试替身。"""
    st = core.status()
    sess = core.session_info()
    model = core.default_model()

    catalog = {"exists": core.CODEX_CAT.exists(), "model_count": 0, "has_current": False}
    if catalog["exists"]:
        try:
            raw = json.loads(Path(core.CODEX_CAT).read_text(encoding="utf-8"))
            models = raw.get("models") or []
            catalog["model_count"] = len(models)
            catalog["has_current"] = any(
                (m.get("slug") or m.get("id")) == model for m in models if isinstance(m, dict))
        except Exception:
            catalog["model_count"] = 0

    return {
        "ports": dict(core.active_ports() if hasattr(core, "active_ports") else core.PORTS),
        "ports_up": st.get("ports") or {},
        "optional_ports": dict(core.OPTIONAL_PORTS),
        "optional_ports_up": st.get("optional_ports") or {},
        "health": st.get("health") or {},
        "session": {
            "exists": sess.exists,
            "access_len": sess.access_len,
            "device_len": sess.device_len,
            "days_left": sess.days_left(),
        },
        "model": model,
        "catalog": catalog,
        "payload": core.payload_info(),
        "codex_cfg": core.CODEX_CFG.exists(),
        "dsh_patch": core.DSH_PATCH.exists(),
        "templates": core.TEMPLATES.exists(),
        # python 用 sys.executable 判断：能跑到这里说明解释器在，py 启动器/python3 环境 which("python") 会误报
        "tools": {"python": bool(sys.executable),
                  "node": bool(shutil.which("node")),
                  "powershell": bool(shutil.which("powershell"))},
        "upstreams": _upstreams_snapshot(core),
        "platform": sys.platform,
    }


def _upstreams_snapshot(core) -> list[dict]:
    try:
        from . import upstreams as _up
        lines = _up.enabled()
    except Exception:
        return []
    home = Path(core.HOME) if hasattr(core, "HOME") else Path.home()
    return [{"name": u.name, "label": u.label, "port": u.port, "endpoint": u.endpoint,
             "session_name": u.session_name,
             "session_exists": (home / u.session_name).exists(),
             "up": bool(core.port_up(u.port)) if hasattr(core, "port_up") else False}
            for u in lines]


def run(core) -> dict:
    return summarize(evaluate(gather_snapshot(core)))
