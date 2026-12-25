"""双上游（国际版 / 国内版）定义与模型路由：纯函数，可单测。

线：
  intl  WorkBuddy AI 国际版  8788  https://www.workbuddy.ai   platform=workbuddy-ai
  cn    CodeBuddy 国内版     8789  https://copilot.tencent.com platform=VSCode

开关：环境变量 WB_UPSTREAMS = intl | cn | both（逗号分隔亦可，如 "intl,cn"）。
默认 both：两条线同时起；某条没登录（session 缺失）只 warn，不拖垮另一条。

模型路由：对外 id 带来源前缀区分同名模型：
  cn/<id>    -> 国内线，转发时剥前缀
  intl/<id>  -> 国际线，转发时剥前缀
  <id>       -> 国际线（兼容旧 catalog / 默认模型），国际线未启用时落国内线
"""
from __future__ import annotations

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Upstream:
    name: str          # intl / cn
    label: str         # 国际版 / 国内版
    port: int
    endpoint: str
    platform: str
    session_name: str  # ~ 下的 session 文件名
    owned_by: str      # /models 里标来源

    @property
    def base(self) -> str:
        return "http://127.0.0.1:%d/v1" % self.port


INTL = Upstream("intl", "国际版", 8788, "https://www.workbuddy.ai",
                "workbuddy-ai", ".workbuddy-ai-session.json", "workbuddy-intl")
CN = Upstream("cn", "国内版", 8789, "https://copilot.tencent.com",
              "VSCode", ".codebuddy-session.json", "codebuddy-cn")
ALL = (INTL, CN)
_BY_NAME = {u.name: u for u in ALL}


def parse_enabled(raw: str | None) -> tuple[Upstream, ...]:
    """WB_UPSTREAMS 解析；空/未知值回落 both，顺序固定 intl 在前。"""
    text = (raw or "").strip().lower()
    if not text or text == "both":
        return ALL
    names = {p.strip() for p in text.replace(";", ",").split(",") if p.strip()}
    picked = tuple(u for u in ALL if u.name in names)
    return picked or ALL


def enabled(env: dict | None = None) -> tuple[Upstream, ...]:
    env = os.environ if env is None else env
    return parse_enabled(env.get("WB_UPSTREAMS"))


def route_model(model: str, lines: tuple[Upstream, ...] | None = None) -> tuple[Upstream, str]:
    """对外模型 id -> (上游线, 转发用的裸 id)。前缀线未启用时仍按前缀走
    （调用方据此报错/兜底），不静默串线。"""
    lines = ALL if lines is None else lines
    model = (model or "").strip()
    for u in ALL:
        prefix = u.name + "/"
        if model.startswith(prefix):
            return u, model[len(prefix):]
    for u in lines:  # 裸 id：优先国际线（lines 顺序即 intl, cn）
        return u, model
    return INTL, model


def expose_id(upstream: Upstream, bare_id: str) -> str:
    """对外展示 id：国内线加 cn/ 前缀，国际线裸 id（兼容旧配置）。"""
    return bare_id if upstream.name == "intl" else upstream.name + "/" + bare_id


def merge_models(per_line: dict[str, list[dict]],
                 lines: tuple[Upstream, ...] | None = None) -> list[dict]:
    """把各线 /models 合并成一份带来源的列表；同名模型靠前缀共存。"""
    lines = ALL if lines is None else lines
    out: list[dict] = []
    seen: set[str] = set()
    for u in lines:
        for m in per_line.get(u.name) or []:
            bare = str(m.get("id") or m.get("model") or "").strip()
            if not bare:
                continue
            mid = expose_id(u, bare)
            if mid in seen:
                continue
            seen.add(mid)
            out.append({"id": mid, "bare_id": bare, "line": u.name,
                        "label": u.label, "owned_by": u.owned_by,
                        "name": m.get("name") or bare})
    return out
