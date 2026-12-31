"""Connect to a user's local WB2API service without copying its account tokens."""
from __future__ import annotations

import json
import re
import urllib.error
import urllib.parse
import urllib.request

MODEL_ID = re.compile(r'[A-Za-z0-9][A-Za-z0-9._/:@+\-]{0,199}\Z')


def base_url(value: str) -> str:
    try:
        url = urllib.parse.urlsplit(str(value).strip())
        port = url.port
    except ValueError:
        raise ValueError('WB2API 地址格式不正确') from None
    if (url.scheme not in ('http', 'https') or url.hostname not in ('127.0.0.1', 'localhost', '::1')
            or url.username is not None or url.password is not None or url.query or url.fragment
            or url.path.rstrip('/') not in ('', '/v1') or (port is not None and not 1 <= port <= 65535)):
        raise ValueError('请填写本机 WB2API 地址，例如 http://127.0.0.1:7863/v1')
    return urllib.parse.urlunsplit((url.scheme, url.netloc, '/v1', '', ''))


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def request(base: str, key: str, path: str, payload: dict | None = None) -> dict:
    base = base_url(base)
    if not isinstance(key, str) or not key.strip() or any(ord(c) < 32 or ord(c) > 126 for c in key):
        raise ValueError('请填写 WB2API 的 API Key（API 接入页中的密钥）')
    headers = {'Authorization': 'Bearer ' + key.strip(), 'Content-Type': 'application/json'}
    data = json.dumps(payload).encode('utf-8') if payload is not None else None
    req = urllib.request.Request(base + path, data=data, headers=headers)
    # Loopback calls bypass system proxies; redirects must not forward the key.
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())
    try:
        with opener.open(req, timeout=30) as response:
            raw = response.read(4 * 1024 * 1024 + 1)
        if len(raw) > 4 * 1024 * 1024:
            raise ValueError('WB2API 返回内容过大，请检查服务地址')
        result = json.loads(raw)
        if not isinstance(result, dict) or result.get('error'):
            raise ValueError('WB2API 没有返回有效结果，请检查账号和模型状态')
        return result
    except urllib.error.HTTPError as error:
        if error.code in (401, 403):
            raise ValueError('WB2API 拒绝访问，请检查 API Key；管理密钥不能代替 API Key') from None
        raise ValueError(f'WB2API 请求失败（HTTP {error.code}），请在控制台检查账号和模型状态') from None
    except (urllib.error.URLError, TimeoutError, OSError):
        raise ValueError('无法连接本机 WB2API，请先启动它，再检查端口') from None
    except (json.JSONDecodeError, UnicodeDecodeError):
        raise ValueError('该地址没有返回 JSON API，请填写 API 接入页的服务地址') from None


def models(base: str, key: str) -> list[str]:
    data = request(base, key, '/models').get('data')
    if not isinstance(data, list):
        raise ValueError('WB2API 模型列表格式不正确')
    names = list(dict.fromkeys(row['id'] for row in data if isinstance(row, dict)
                              and isinstance(row.get('id'), str) and MODEL_ID.fullmatch(row['id'])))
    if not names:
        raise ValueError('WB2API 尚无可用模型，请先在控制台授权 WorkBuddy 国际版账号')
    return sorted(names, key=lambda name: (not name.startswith('global:'), name))


def test(base: str, key: str, model: str, *, responses: bool) -> str:
    if not isinstance(model, str) or not MODEL_ID.fullmatch(model):
        raise ValueError('模型名称格式不正确')
    if responses:
        result = request(base, key, '/responses', {'model': model, 'input': 'Reply with OK.',
                                                  'max_output_tokens': 32, 'stream': False, 'store': False})
        text = result.get('output_text')
        if not text:
            output = result.get('output')
            if isinstance(output, list):
                text = ''.join(str(part.get('text', '')) for item in output if isinstance(item, dict)
                               for part in (item.get('content') or []) if isinstance(part, dict))
    else:
        result = request(base, key, '/chat/completions', {
            'model': model, 'messages': [{'role': 'user', 'content': 'Reply with OK.'}],
            'max_tokens': 32, 'stream': False})
        choices = result.get('choices')
        first = choices[0] if isinstance(choices, list) and choices else {}
        message = first.get('message') if isinstance(first, dict) else {}
        text = message.get('content') if isinstance(message, dict) else ''
    if not isinstance(text, str) or not text.strip():
        raise ValueError('接口已响应，但未收到有效文本；请检查模型是否支持所选协议')
    return ('Responses' if responses else 'Chat Completions') + ' 已收到有效模型回复'
