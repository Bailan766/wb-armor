"""doctor 纯函数测试：python -m pytest tests/test_doctor.py（或直接 python tests/test_doctor.py）。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from wbarmor.doctor import evaluate, format_report, summarize  # noqa: E402


def healthy_snap():
    return {
        "ports": {"8788": "proxy", "8790": "bridge", "8792": "free-shim"},
        "ports_up": {"8788": True, "8790": True, "8792": True},
        "optional_ports": {"4097": "opencode"},
        "optional_ports_up": {"4097": False},
        "health": {"ok": True, "served": 3, "fallbacks": 0},
        "session": {"exists": True, "access_len": 100, "device_len": 50, "days_left": 30.0},
        "model": "deepseek-v4.1-flash",
        "catalog": {"exists": True, "model_count": 5, "has_current": True},
        "payload": {"active": "vendor/x.md", "bytes": 1234, "source": "bundled"},
        "codex_cfg": True,
        "dsh_patch": True,
        "templates": True,
        "tools": {"python": True, "node": True, "powershell": True},
        "platform": "win32",
    }


def by_name(checks):
    return {c["name"]: c for c in checks}


def test_healthy_all_pass():
    report = summarize(evaluate(healthy_snap()))
    assert report["overall"] == "pass", report
    assert report["counts"]["fail"] == 0 and report["counts"]["warn"] == 0


def test_port_down_fails_with_hint():
    snap = healthy_snap()
    snap["ports_up"]["8788"] = False
    checks = by_name(evaluate(snap))
    assert checks["port 8788 (proxy)"]["status"] == "fail"
    assert "start" in checks["port 8788 (proxy)"]["hint"]


def test_token_expiry_levels():
    for days, want in ((0.5, "fail"), (3.0, "warn"), (30.0, "pass"), (None, "warn")):
        snap = healthy_snap()
        snap["session"]["days_left"] = days
        assert by_name(evaluate(snap))["session token"]["status"] == want, days


def test_missing_session_and_payload_fail():
    snap = healthy_snap()
    snap["session"] = {"exists": False, "access_len": 0, "device_len": 0, "days_left": None}
    snap["payload"] = {"active": "", "bytes": 0, "source": "bundled"}
    checks = by_name(evaluate(snap))
    assert checks["session token"]["status"] == "fail"
    assert checks["payload"]["status"] == "fail"
    assert summarize(evaluate(snap))["overall"] == "fail"


def test_catalog_current_missing_warns():
    snap = healthy_snap()
    snap["catalog"]["has_current"] = False
    assert by_name(evaluate(snap))["model catalog"]["status"] == "warn"


def test_powershell_missing_only_fails_on_windows():
    snap = healthy_snap()
    snap["tools"]["powershell"] = False
    assert by_name(evaluate(snap))["tool powershell"]["status"] == "fail"
    snap["platform"] = "linux"
    assert by_name(evaluate(snap))["tool powershell"]["status"] == "warn"


def test_format_report_has_summary_line():
    lines = format_report(summarize(evaluate(healthy_snap())))
    assert lines[-1].startswith("doctor: pass")


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
    print("all doctor tests passed")
