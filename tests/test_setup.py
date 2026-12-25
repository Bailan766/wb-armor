"""一键安装 setup 单测：plan 纯函数 + run() stub 全流程。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from wbarmor import setup as setup_mod
from wbarmor import upstreams


def _snap(**kw):
    base = {"python": (3, 12, 4), "node": (20, 11, 0),
            "sessions": {"intl": True, "cn": True}, "lines": upstreams.ALL}
    base.update(kw)
    return base


def test_parse_version():
    assert setup_mod.parse_version("Python 3.12.4") == (3, 12, 4)
    assert setup_mod.parse_version("v20.11.0") == (20, 11, 0)
    assert setup_mod.parse_version("") == ()
    assert setup_mod.parse_version("nope") == ()


def test_plan_clean_machine():
    steps = {s["step"]: s["action"] for s in setup_mod.plan(
        _snap(python=None, node=None, sessions={"intl": False, "cn": False}))}
    assert steps["python"] == "run"
    assert steps["node"] == "run"
    assert steps["login-intl"] == "run"
    assert steps["login-cn"] == "run"
    assert steps["deploy"] == "run"
    assert steps["start"] == "run"


def test_plan_ready_machine_skips():
    steps = {s["step"]: s["action"] for s in setup_mod.plan(_snap())}
    assert steps["python"] == "skip"
    assert steps["node"] == "skip"
    assert steps["login-intl"] == "skip"
    assert steps["login-cn"] == "skip"


def test_plan_old_versions_run():
    steps = {s["step"]: s["action"] for s in setup_mod.plan(
        _snap(python=(3, 9, 0), node=(16, 0, 0)))}
    assert steps["python"] == "run"
    assert steps["node"] == "run"


class _StubCore:
    def __init__(self):
        self.calls = []

    def open_login_browser(self):
        self.calls.append("open_login")
        return ["browser opened"]

    def capture_tokens(self):
        self.calls.append("capture")
        return {"ok": True, "tokens": [{"kind": "access", "value": "x"}]}

    def save_browser_tokens(self, tokens):
        self.calls.append("inject")
        return True, ["accessToken len=1"]

    def deploy_codex(self):
        self.calls.append("deploy_codex")
        return ["codex ok"]

    def deploy_dsh(self):
        self.calls.append("deploy_dsh")
        return ["dsh ok"]

    def start_all(self):
        self.calls.append("start")
        return True, "port 8788 => True"


def test_run_check_only(monkeypatch=None):
    core = _StubCore()
    ok, lines = setup_mod.run(core, check_only=True)
    assert ok
    assert core.calls == []
    assert any("--check" in ln for ln in lines)


def test_run_full_flow(monkeypatch=None):
    core = _StubCore()
    opened = []
    # 强制纯净机 snapshot：双线未登录
    orig = setup_mod.snapshot
    setup_mod.snapshot = lambda lines=None: _snap(
        sessions={"intl": False, "cn": False}, lines=lines or upstreams.ALL)
    # doctor stub：不碰真实端口
    from wbarmor import doctor
    orig_run = doctor.run
    doctor.run = lambda c: {"overall": "warn",
                            "counts": {"pass": 1, "warn": 1, "fail": 0},
                            "checks": []}
    try:
        ok, lines = setup_mod.run(core, ask=lambda prompt="": "",
                                  open_url=opened.append)
    finally:
        setup_mod.snapshot = orig
        doctor.run = orig_run
    assert ok
    assert core.calls == ["open_login", "capture", "inject",
                          "deploy_codex", "deploy_dsh", "start"]
    assert opened == [setup_mod.LOGIN_PAGES["cn"]]
    assert any("SETUP ok" in ln for ln in lines)
