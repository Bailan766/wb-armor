"""Non-secret connection preferences shared by GUI, CLI and launcher."""
from __future__ import annotations

import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FILE = ROOT / '.wbarmor-ui.json'
DEFAULTS = {'api_port': 8790, 'upstreams': 'intl', 'clients': ['codex'],
            'model': 'deepseek-v4.1-flash', 'backend': 'bundled',
            'base_url': 'http://127.0.0.1:7863/v1'}
RESERVED = {4097, 8788, 8789, 8792, 9222}


def port(value) -> int:
    text = str(value).strip()
    if not text.isascii() or not text.isdecimal():
        raise ValueError('API 端口请填写 1024–65535 之间的整数')
    number = int(text)
    if not 1024 <= number <= 65535 or number in RESERVED:
        raise ValueError('端口不可用，请选 1024–65535，避开 4097、8788、8789、8792、9222')
    return number


def load(path: Path | None = None) -> dict:
    result = dict(DEFAULTS, clients=list(DEFAULTS['clients']))
    try:
        data = json.loads((path or FILE).read_text(encoding='utf-8-sig'))
        result['api_port'] = port(data.get('api_port', 8790))
        if data.get('upstreams') in ('intl', 'cn', 'both'):
            result['upstreams'] = data['upstreams']
        clients = [c for c in data.get('clients', []) if c in ('codex', 'dsh')]
        if clients:
            result['clients'] = list(dict.fromkeys(clients))
        if isinstance(data.get('model'), str) and data['model'].strip():
            result['model'] = data['model'].strip()
        if data.get('backend') in ('bundled', 'wb2api'):
            result['backend'] = data['backend']
        if isinstance(data.get('base_url'), str):
            from .wb2api import base_url
            result['base_url'] = base_url(data['base_url'])
    except (OSError, ValueError, TypeError, AttributeError):
        pass
    return result


def save(settings: dict, path: Path | None = None) -> None:
    # Explicit allowlist: never persist upstream access/device/refresh tokens here.
    clean = {key: settings.get(key, value) for key, value in DEFAULTS.items()}
    clean['api_port'] = port(clean['api_port'])
    target = path or FILE
    tmp = target.with_suffix('.json.tmp')
    tmp.write_text(json.dumps(clean, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    tmp.replace(target)


def activate(settings: dict, core) -> None:
    number = port(settings['api_port'])
    os.environ['IG5_PORT'] = str(number)
    os.environ['WB_UPSTREAMS'] = settings['upstreams']
    core.BRIDGE = f'http://127.0.0.1:{number}'
    for key, role in list(core.PORTS.items()):
        if role == 'bridge':
            del core.PORTS[key]
    core.PORTS[str(number)] = 'bridge'
