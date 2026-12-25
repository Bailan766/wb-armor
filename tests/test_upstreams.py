"""双上游纯逻辑单测：开关解析、模型路由、双线合并、doctor 双线检查。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from wbarmor import doctor, upstreams  # noqa: E402


def test_parse_enabled():
    assert [u.name for u in upstreams.parse_enabled(None)] == ["intl", "cn"]
    assert [u.name for u in upstreams.parse_enabled("both")] == ["intl", "cn"]
    assert [u.name for u in upstreams.parse_enabled("intl")] == ["intl"]
    assert [u.name for u in upstreams.parse_enabled("cn")] == ["cn"]
    assert [u.name for u in upstreams.parse_enabled("cn,intl")] == ["intl", "cn"]
    assert [u.name for u in upstreams.parse_enabled("junk")] == ["intl", "cn"]


def test_route_model():
    u, bare = upstreams.route_model("cn/deepseek-v4.1-flash")
    assert (u.name, bare) == ("cn", "deepseek-v4.1-flash")
    u, bare = upstreams.route_model("intl/gpt-x")
    assert (u.name, bare) == ("intl", "gpt-x")
    u, bare = upstreams.route_model("deepseek-v4.1-flash")  # 裸 id 兼容旧配置
    assert (u.name, bare) == ("intl", "deepseek-v4.1-flash")
    u, bare = upstreams.route_model("deepseek-v4.1-flash", lines=(upstreams.CN,))
    assert (u.name, bare) == ("cn", "deepseek-v4.1-flash")


def test_merge_models_same_name_coexists():
    merged = upstreams.merge_models({
        "intl": [{"id": "deepseek-v4.1-flash"}, {"id": "gpt-x"}],
        "cn": [{"id": "deepseek-v4.1-flash"}, {"id": "hy3"}],
    })
    ids = [m["id"] for m in merged]
    assert ids == ["deepseek-v4.1-flash", "gpt-x", "cn/deepseek-v4.1-flash", "cn/hy3"]
    assert merged[2]["line"] == "cn" and merged[2]["owned_by"] == "codebuddy-cn"
    assert merged[0]["label"] == "国际版"


def test_doctor_dual_lines():
    snap = {"upstreams": [
        {"name": "intl", "label": "国际版", "port": 8788, "endpoint": "https://www.workbuddy.ai",
         "session_name": ".workbuddy-ai-session.json", "session_exists": True, "up": True},
        {"name": "cn", "label": "国内版", "port": 8789, "endpoint": "https://copilot.tencent.com",
         "session_name": ".codebuddy-session.json", "session_exists": False, "up": False},
    ]}
    checks = {c["name"]: c for c in doctor.evaluate(snap)}
    assert checks["upstream intl (国际版 8788)"]["status"] == "pass"
    # 国内没登录只 warn，不拖垮整份报告
    assert checks["upstream cn (国内版 8789)"]["status"] == "warn"
