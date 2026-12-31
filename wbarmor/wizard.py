"""Guided connect flow. No UI calls or credentials in emitted events."""
from __future__ import annotations

import json
import hashlib
import os
import re
import shutil
import socket
import subprocess
import sys
import time
import uuid
from pathlib import Path

from . import core, preferences, upstreams, wb2api

LOCAL_KEY = 'sk-local-ig5'  # Compatibility value for a loopback-only local bridge.


class FlowError(RuntimeError):
    pass


def accounts(home: Path | None = None) -> list[dict]:
    """Read only the application's known session files; return public status."""
    home = home or core.HOME
    rows = []
    for line in upstreams.ALL:
        row = {'name': line.name, 'label': line.label, 'ready': False, 'account': '',
               'detail': '未找到登录凭据'}
        try:
            data = json.loads((home / line.session_name).read_text(encoding='utf-8-sig'))
            auth = data.get('auth') or {}
            token = auth.get('accessToken') or data.get('accessToken')
            if not isinstance(token, str) or not token.strip():
                row['detail'] = '登录凭据不完整，请重新登录'
            else:
                expiry = core._jwt_exp(token)
                raw_expiry = auth.get('expiresAt') or auth.get('expires_at')
                if not expiry and isinstance(raw_expiry, (float, int)):
                    expiry = raw_expiry / 1000 if raw_expiry > 1e11 else raw_expiry
                row['ready'] = not expiry or expiry > time.time() + 30
                row['detail'] = '已读取本机登录凭据' if row['ready'] else '登录已过期，请重新登录'
                account = data.get('account') or {}
                row['account'] = str(account.get('nickname') or account.get('email') or '')
        except FileNotFoundError:
            pass
        except (OSError, ValueError, TypeError, AttributeError):
            row['detail'] = '凭据文件无法读取，请重新登录'
        rows.append(row)
    return rows


def ensure_runtime() -> Path:
    runtime = core.ROOT / 'gw/workbuddy2api/.venv/Scripts/python.exe'
    if runtime.exists():
        return runtime
    result = subprocess.run(['powershell', '-NoProfile', '-ExecutionPolicy', 'Bypass',
                             '-File', str(core.ROOT / 'scripts/bootstrap.ps1')],
                            cwd=str(core.ROOT), capture_output=True, timeout=300,
                            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    if result.returncode or not runtime.exists():
        raise FlowError('运行依赖尚未就绪。请先运行文件夹里的“一键安装.cmd”，再重试。')
    return runtime


def login(name: str) -> list[dict]:
    """Reuse the bundled client's browser login + token polling/session save."""
    if name not in ('intl', 'cn'):
        raise FlowError('请选择国际版或国内版')
    runtime = ensure_runtime()
    module, cls = (('workbuddy_ai_client_demo', 'WorkBuddyAIClient') if name == 'intl'
                   else ('codebuddy_client_demo', 'CodeBuddyClient'))
    script = (f'from {module} import {cls}\n'
              f'client = {cls}()\n'
              'client.login(timeout=300)\n')
    try:
        result = subprocess.run([str(runtime), '-B', '-c', script],
                                cwd=str(core.ROOT / 'gw/workbuddy2api/server'),
                                capture_output=True, timeout=330,
                                creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    except subprocess.TimeoutExpired:
        raise FlowError('登录等待超时，请重新点“去登录”后在浏览器中完成验证。') from None
    # Never surface the client's raw stdout/stderr: it may contain auth URLs/tokens.
    rows = accounts()
    if result.returncode or not next(r for r in rows if r['name'] == name)['ready']:
        raise FlowError('尚未完成登录。请重试，并在打开的浏览器中完成授权。')
    return rows


def validate(settings: dict, rows: list[dict]) -> dict:
    result = dict(settings)
    result['api_port'] = preferences.port(settings['api_port'])
    if settings.get('upstreams') not in ('intl', 'cn', 'both'):
        raise FlowError('请至少选择一个登录来源')
    backend = settings.get('backend', 'bundled')
    if backend not in ('bundled', 'wb2api'):
        raise FlowError('请选择内置国际版反代或已有 WB2API')
    if backend == 'wb2api':
        result['base_url'] = wb2api.base_url(settings.get('base_url', ''))
    selected = upstreams.parse_enabled(settings['upstreams'])
    ready = {row['name'] for row in rows if row['ready']}
    if backend == 'bundled' and any(line.name not in ready for line in selected):
        raise FlowError('所选来源尚未登录；请返回登录步骤，或只选择已登录的来源。')
    clients = settings.get('clients') or []
    if not clients or any(c not in ('codex', 'dsh') for c in clients):
        raise FlowError('请勾选 Codex、DeepSeek Harness，或同时勾选两者')
    result['clients'] = list(dict.fromkeys(clients))
    model = str(settings.get('model') or '').strip()
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._/:@+\-]{0,199}', model):
        raise FlowError('请选择或填写有效的模型名称')
    if backend == 'bundled' and model.startswith('cn/') and settings['upstreams'] == 'intl':
        raise FlowError('cn/ 开头的模型需要勾选国内版来源')
    if backend == 'bundled' and model.startswith('intl/') and settings['upstreams'] == 'cn':
        raise FlowError('intl/ 开头的模型需要勾选国际版来源')
    result['model'] = model
    return result


def _backup(paths: list[Path]) -> tuple[dict, list[str]]:
    saved, names = {}, []
    for path in paths:
        body = path.read_bytes() if path.exists() else None
        saved[path] = body
        if body is not None:
            backup = path.with_name(path.name + '.wbarmor-' + time.strftime('%Y%m%d-%H%M%S')
                                    + '-' + uuid.uuid4().hex[:6] + '.bak')
            backup.write_bytes(body)
            names.append(str(backup))
    return saved, names


def _restore(saved: dict) -> None:
    for path, body in saved.items():
        if body is None:
            path.unlink(missing_ok=True)
        else:
            path.write_bytes(body)


def _check_ports(settings: dict) -> None:
    ports = [u.port for u in upstreams.parse_enabled(settings['upstreams'])]
    ports.extend((8792, settings['api_port']))
    for port in ports:
        with socket.socket() as sock:
            sock.settimeout(0.3)
            if sock.connect_ex(('127.0.0.1', port)) != 0:
                continue
        try:
            health = core.http_json(f'http://127.0.0.1:{port}/health', timeout=2)
        except Exception:
            raise FlowError(f'端口 {port} 已被占用且无法确认服务，请先关闭占用程序。') from None
        if port == settings['api_port']:
            known = health.get('ok') and 'payload_chars' in health and 'upstream' in health
            # Reusing a live bridge is safe only when its enabled routes agree.
            active = health.get('upstreams')
            if isinstance(active, list):
                wanted = {u.name for u in upstreams.parse_enabled(settings['upstreams'])}
                names = {x if isinstance(x, str) else x.get('name') for x in active}
                known = known and names == wanted
        elif port == 8792:
            known = health.get('ok') and 'serve' in health
        else:
            known = health.get('status') == 'ok' and 'authenticated' in health
        if not known:
            raise FlowError(f'端口 {port} 上的服务与本次设置不一致，请先停止原反代再重试。')


def run(settings: dict, emit=lambda stage, detail: None, *, api_key: str = '') -> dict:
    """Start first, then deploy only selected clients; restore configs on failure."""
    settings = validate(settings, accounts())
    external = settings.get('backend') == 'wb2api'
    emit('check', '正在检查端口与运行环境…')
    previous = {'api_port': int(core.BRIDGE.rsplit(':', 1)[1]),
                'upstreams': os.environ.get('WB_UPSTREAMS', 'both')}
    saved = {}
    try:
        if external:
            emit('start', '正在验证 WB2API 密钥与实际模型列表…')
            available = wb2api.models(settings['base_url'], api_key)
            if settings['model'] not in available:
                raise FlowError('所选模型已不在 WB2API 列表中，请返回并重新读取模型')
            base = settings['base_url']
        else:
            _check_ports(settings)
            preferences.activate(settings, core)
            emit('start', '正在启动反代，首次启动需要准备运行依赖…')
            ok, _ = core.start_all()
            if not ok:
                raise FlowError('反代未能完整启动。请查看运行日志，处理端口或依赖问题后重试。')
            health = core.http_json(core.BRIDGE + '/health', timeout=5)
            if not health.get('ok'):
                raise FlowError('本地 API 健康检查未通过，请查看运行日志。')
            # Check each chosen upstream's session is actually loaded by its process.
            for line in upstreams.parse_enabled(settings['upstreams']):
                upstream_health = core.http_json(f'http://127.0.0.1:{line.port}/health', timeout=5)
                if not upstream_health.get('authenticated') or not upstream_health.get('token_valid', True):
                    raise FlowError(f'{line.label}服务未加载有效凭据，请停止原反代并重新启动。')
            base = core.BRIDGE + '/v1'
        emit('deploy', '正在备份原配置，并写入所选客户端…')
        paths = []
        if 'codex' in settings['clients']:
            paths += [core.CODEX_CFG, core.CODEX_CAT]
        if 'dsh' in settings['clients']:
            paths += [core.DSH_PATCH, core.DSH_PATCH.with_suffix('.yml.bak')]
        paths += [preferences.FILE]
        saved, backups = _backup(paths)
        files = []
        connection = {'base_url': base, 'api_key': api_key.strip()} if external else {}
        if 'codex' in settings['clients']:
            core.deploy_codex(model=settings['model'], **connection)
            files.append(str(core.CODEX_CFG))
        if 'dsh' in settings['clients']:
            core.deploy_dsh(model=settings['model'], persist_key=False, **connection)
            files.append(str(core.DSH_PATCH))
        preferences.save(settings)
        originals = iter(backups)
        receipt = []
        for path, body in saved.items():
            receipt.append({'path': str(path), 'backup': next(originals) if body is not None else None,
                            'before': hashlib.sha256(body).hexdigest() if body is not None else None,
                            'after': _file_hash(path)})
        emit('done', '反代已就绪，客户端接入配置已写入')
        return {'settings': settings, 'base_url': base, 'receipt': receipt,
                'files': files, 'backups': backups,
                'note': '请重新打开已经运行的客户端，使新配置生效。'}
    except Exception as error:
        _restore(saved)
        preferences.activate(previous, core)
        if isinstance(error, (FlowError, ValueError)):
            raise
        raise FlowError('本次接入未完成，原配置已恢复。反代可能仍在运行；可查看日志后重试。') from None


def _file_hash(path: Path) -> str | None:
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else None


def restore_connection(result: dict) -> list[str]:
    """Preflight all files before undo; never overwrite later user edits."""
    if result.get('restored') or not result.get('receipt'):
        raise FlowError('本次接入已经撤销，或没有可恢复的记录')
    saved = {}
    for row in result['receipt']:
        path = Path(row['path'])
        if _file_hash(path) != row['after']:
            raise FlowError('接入后配置已被其他操作修改，为保留你的更改，本次自动撤销已停止')
        if row['backup'] is None:
            saved[path] = None
        else:
            backup = Path(row['backup'])
            if _file_hash(backup) != row['before']:
                raise FlowError('原配置备份缺失或已改变，本次自动撤销已停止')
            saved[path] = backup.read_bytes()
    _restore(saved)
    preferences.activate(preferences.load(), core)
    result['restored'] = True
    return ['已恢复本次接入前的配置；重新打开客户端后生效。后台反代服务保持运行。']


def test_connection(result: dict, api_key: str = '') -> list[str]:
    if result.get('restored'):
        raise FlowError('接入已撤销，请重新接入后测试')
    settings = result['settings']
    key = api_key if settings.get('backend') == 'wb2api' else LOCAL_KEY
    return [wb2api.test(result['base_url'], key, settings['model'], responses=client == 'codex')
            for client in settings['clients']]


def model_choices(settings: dict) -> list[str]:
    result = [settings['model']]
    # Local catalog only: opening the GUI never starts services or makes requests.
    for path in (core.CODEX_SAMPLE, core.CODEX_CAT):
        try:
            data = json.loads(path.read_text(encoding='utf-8-sig'))
            for model in data.get('models', []):
                name = model.get('slug') or model.get('id')
                if isinstance(name, str) and name:
                    result.append(name)
        except (OSError, ValueError, TypeError, AttributeError):
            continue
    if settings['upstreams'] == 'cn':
        result += ['cn/' + name for name in result if not name.startswith(('cn/', 'intl/'))]
    return list(dict.fromkeys(result))


def open_client(which: str, *, api_key: str | None = None) -> list[str]:
    if which not in ('codex', 'dsh'):
        raise FlowError('请选择 Codex 或 DeepSeek Harness')
    if which == 'dsh':
        if not shutil.which('dsh'):
            raise FlowError('没有找到 DeepSeek Harness CLI，请先安装它后再点打开。接入补丁已保留。')
        env = os.environ.copy()
        # A child-process-only compatibility key; never override a real global key.
        env['DEEPSEEK_API_KEY'] = api_key or LOCAL_KEY
        subprocess.Popen(['cmd', '/c', 'start', '', 'dsh', '--profile', 'web', '--patch', str(core.DSH_PATCH)],
                         cwd=str(core.ROOT), env=env)
        return ['已使用本次补丁打开 DeepSeek Harness（web）']
    result = core._ps(str(core.ROOT / 'scripts/open-codex.ps1'), '-NoDeploy')
    if result.returncode:
        raise FlowError('Codex 未能自动打开。接入配置已保留，请手动重新打开 Codex。')
    return ['已打开 Codex']
