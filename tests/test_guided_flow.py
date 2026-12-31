"""Guided connection regressions. External auth/start boundaries are stubbed."""
import base64
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import threading
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import time
import tomllib
from types import SimpleNamespace
import urllib.request

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from wbarmor import core, preferences, wizard


@pytest.fixture
def project(tmp_path, monkeypatch):
    root = tmp_path / '中文 空格 project'
    root.mkdir()
    home = tmp_path / 'home'
    home.mkdir()
    config = root / 'config'
    config.mkdir()
    sample = config / 'catalog.sample.json'
    sample.write_text('{"models": []}', encoding='utf-8')
    locations = {
        'ROOT': root, 'HOME': home, 'CODEX_CFG': home / '.codex/config.toml',
        'CODEX_CAT': home / '.codex/catalog.json', 'CODEX_SAMPLE': sample,
        'DSH_PATCH': config / 'dsh-wb.patch.yml', 'BRIDGE': 'http://127.0.0.1:8790',
        'PORTS': {'8788': 'proxy-intl', '8789': 'proxy-cn', '8790': 'bridge', '8792': 'free-shim'},
    }
    for key, value in locations.items():
        monkeypatch.setattr(core, key, value)
    monkeypatch.setattr(preferences, 'FILE', root / '.wbarmor-ui.json')
    monkeypatch.setenv('WB_UPSTREAMS', 'intl')
    monkeypatch.setenv('IG5_PORT', '8790')
    (home / '.workbuddy-ai-session.json').write_text(
        json.dumps({'auth': {'accessToken': 'fixture-access'}, 'account': {'nickname': 'Fixture'}}),
        encoding='utf-8')
    monkeypatch.setattr(wizard, '_check_ports', lambda settings: None)
    monkeypatch.setattr(core, 'start_all', lambda: (True, 'fixture start'))
    monkeypatch.setattr(core, 'http_json', lambda url, **kw: {'ok': True, 'authenticated': True, 'token_valid': True})
    monkeypatch.setattr(core, '_ensure_dsh_key', lambda: pytest.fail('Must not change global key'))
    return root, home


def options(clients=None):
    return dict(api_port=18990, upstreams='intl', clients=clients or ['codex'], model='fixture-model')


def test_accounts_reports_status_without_tokens(project):
    _, home = project
    rows = wizard.accounts(home)
    assert rows[0]['ready'] and rows[0]['account'] == 'Fixture'
    assert not rows[1]['ready']
    assert 'fixture-access' not in json.dumps(rows)
    body = base64.urlsafe_b64encode(b'{"exp": 1}').decode().rstrip('=')
    (home / '.workbuddy-ai-session.json').write_text(json.dumps({'auth': {'accessToken': f'e30.{body}.fixture'}}))
    assert not wizard.accounts(home)[0]['ready']
    (home / '.codebuddy-session.json').write_text('[]')
    assert not wizard.accounts(home)[1]['ready']


@pytest.mark.parametrize('value', ['0', '65536', '8788', '8792', 'abc', '18990.0'])
def test_bad_port_prevents_start(project, monkeypatch, value):
    monkeypatch.setattr(core, 'start_all', lambda: pytest.fail('invalid input started services'))
    with pytest.raises(ValueError):
        wizard.run(dict(options(), api_port=value))


def test_missing_login_and_empty_clients_prevent_start(project, monkeypatch):
    monkeypatch.setattr(core, 'start_all', lambda: pytest.fail('invalid selection started services'))
    with pytest.raises(wizard.FlowError, match='尚未登录'):
        wizard.run(dict(options(), upstreams='both'))
    with pytest.raises(wizard.FlowError, match='勾选'):
        wizard.run(dict(options(), clients=[]))


def test_codex_only_updates_existing_provider_and_preserves_others(project):
    _, home = project
    core.CODEX_CFG.parent.mkdir()
    original = ('model_provider = "other"\nmodel = "old"\n'
                '[model_providers.ig5] # existing provider\nbase_url = "http://127.0.0.1:8790/v1"\n'
                'wire_api = "responses"\n[model_providers.other]\nbase_url = "https://example.invalid/v1"\n'
                '[features]\nshell_tool = true\n')
    core.CODEX_CFG.write_text(original, encoding='utf-8')
    original_bytes = core.CODEX_CFG.read_bytes()
    core.DSH_PATCH.write_text('unchanged dsh', encoding='utf-8')
    events = []
    result = wizard.run(options(), lambda stage, detail: events.append(stage))
    data = tomllib.loads(core.CODEX_CFG.read_text(encoding='utf-8'))
    assert data['model_provider'] == 'ig5'
    assert data['model'] == 'fixture-model'
    assert data['model_providers']['ig5']['base_url'] == result['base_url'] == 'http://127.0.0.1:18990/v1'
    assert data['model_providers']['ig5']['requires_openai_auth'] is False
    assert data['model_providers']['other']['base_url'] == 'https://example.invalid/v1'
    assert data['features']['shell_tool'] is True
    assert core.DSH_PATCH.read_text() == 'unchanged dsh'
    assert any(Path(name).read_bytes() == original_bytes for name in result['backups'])
    assert events == ['check', 'start', 'deploy', 'done']
    assert 'fixture-access' not in json.dumps(result)
    assert preferences.load()['api_port'] == 18990
    assert os.environ['IG5_PORT'] == '18990'


def test_dsh_only_does_not_touch_codex_or_global_key(project, monkeypatch):
    monkeypatch.setenv('DEEPSEEK_API_KEY', 'fixture-real-global-key')
    result = wizard.run(options(['dsh']))
    assert not core.CODEX_CFG.exists()
    body = core.DSH_PATCH.read_text(encoding='utf-8')
    assert 'http://127.0.0.1:18990/v1' in body and 'fixture-model' in body
    assert os.environ['DEEPSEEK_API_KEY'] == 'fixture-real-global-key'
    assert result['files'] == [str(core.DSH_PATCH)]


def test_both_clients_deploy_and_dsh_launch_uses_patch(project, monkeypatch):
    wizard.run(options(['codex', 'dsh']))
    assert core.CODEX_CFG.exists() and core.DSH_PATCH.exists()
    calls = []
    monkeypatch.setattr(shutil, 'which', lambda name: 'fixture-dsh')
    monkeypatch.setattr(subprocess, 'Popen', lambda args, **kw: calls.append((args, kw)))
    wizard.open_client('dsh')
    args, kw = calls[0]
    assert args[-2:] == ['--patch', str(core.DSH_PATCH)]
    assert kw['env']['DEEPSEEK_API_KEY'] == wizard.LOCAL_KEY


def test_failure_restores_all_original_client_files(project, monkeypatch):
    core.CODEX_CFG.parent.mkdir()
    core.CODEX_CFG.write_bytes(b'model_provider = "other"\n')
    core.CODEX_CAT.write_bytes(b'{"models": []}')
    core.DSH_PATCH.write_bytes(b'original dsh')
    core.DSH_PATCH.with_suffix('.yml.bak').write_bytes(b'original dsh backup')
    preferences.FILE.write_bytes(b'{"api_port": 8790}')
    tracked = [core.CODEX_CFG, core.CODEX_CAT, core.DSH_PATCH,
               core.DSH_PATCH.with_suffix('.yml.bak'), preferences.FILE]
    before = {p: p.read_bytes() for p in tracked}
    def fail(**kwargs):
        core.DSH_PATCH.write_text('partial dsh')
        raise OSError('fixture sensitive exception')
    monkeypatch.setattr(core, 'deploy_dsh', fail)
    events = []
    with pytest.raises(wizard.FlowError, match='原配置已恢复'):
        wizard.run(options(['codex', 'dsh']), lambda stage, detail: events.append(stage))
    assert {p: p.read_bytes() for p in tracked} == before
    assert 'done' not in events
    assert core.BRIDGE == 'http://127.0.0.1:8790'


def test_failed_start_never_deploys(project, monkeypatch):
    monkeypatch.setattr(core, 'start_all', lambda: (False, 'fixture startup failure'))
    monkeypatch.setattr(core, 'deploy_codex', lambda **kw: pytest.fail('deployed after startup failure'))
    with pytest.raises(wizard.FlowError, match='未能完整启动'):
        wizard.run(options())
    assert not preferences.FILE.exists()


def test_expired_running_upstream_does_not_deploy(project, monkeypatch):
    monkeypatch.setattr(core, 'http_json', lambda url, **kw: {'ok': True, 'authenticated': True, 'token_valid': False})
    with pytest.raises(wizard.FlowError, match='未加载有效凭据'):
        wizard.run(options())
    assert not core.CODEX_CFG.exists()


def test_login_routes_both_sources_and_never_exposes_raw_output(project, monkeypatch):
    calls = []
    monkeypatch.setattr(wizard, 'ensure_runtime', lambda: Path(sys.executable))
    def run(args, **kw):
        calls.append(args)
        (core.HOME / '.codebuddy-session.json').write_text('{"auth":{"accessToken":"fixture-cn"}}')
        return SimpleNamespace(returncode=0, stdout='fixture-secret', stderr='fixture-secret')
    monkeypatch.setattr(subprocess, 'run', run)
    for line, module in (('intl', 'workbuddy_ai_client_demo'), ('cn', 'codebuddy_client_demo')):
        rows = wizard.login(line)
        assert module in calls[-1][-1]
        assert 'fixture-secret' not in json.dumps(rows)


def test_dry_deploy_writes_nothing(project):
    before = {p: p.read_bytes() for p in core.ROOT.rglob('*') if p.is_file()}
    core.deploy_codex(dry=True)
    core.deploy_dsh(dry=True, persist_key=False)
    assert {p: p.read_bytes() for p in core.ROOT.rglob('*') if p.is_file()} == before
    assert not core.CODEX_CFG.parent.exists()


def test_preferences_ignores_token_fields(project):
    preferences.save(dict(options(), accessToken='do-not-persist'))
    text = preferences.FILE.read_text()
    assert 'accessToken' not in text and 'do-not-persist' not in text
    assert preferences.load()['model'] == 'fixture-model'


def test_bridge_really_listens_on_selected_port(tmp_path):
    node = shutil.which('node')
    if not node:
        pytest.skip('Node is not installed')
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        selected_port = sock.getsockname()[1]
    neutral = tmp_path / 'neutral.txt'
    neutral.write_text('Local connection health fixture.', encoding='utf-8')
    env = dict(os.environ, IG5_PORT=str(selected_port), WB_UPSTREAMS='intl',
               IG5_PAYLOAD=str(neutral), IG5_DEBUG='')
    process = subprocess.Popen([node, str(Path(__file__).resolve().parent.parent / 'src/ig5-bridge.mjs')],
                               env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        deadline = time.monotonic() + 10
        health = None
        while time.monotonic() < deadline:
            try:
                with urllib.request.urlopen(f'http://127.0.0.1:{selected_port}/health', timeout=1) as response:
                    health = json.load(response)
                break
            except OSError:
                time.sleep(0.1)
        assert health and health['ok']
        assert [row['name'] for row in health['upstreams']] == ['intl']
    finally:
        process.terminate()
        process.communicate(timeout=10)


@pytest.mark.parametrize('ending', ['completed', 'error', 'untyped-error', 'truncated'])
def test_bridge_preserves_response_stream_terminal_events(tmp_path, ending):
    node = shutil.which('node')
    if not node:
        pytest.skip('Node is not installed')
    if ending == 'completed':
        event = {'type': 'response.completed', 'response': {
            'id': 'resp_fixture', 'status': 'completed', 'output': [
                {'type': 'message', 'role': 'assistant', 'content': [
                    {'type': 'output_text', 'text': 'Long completed response. ' * 40}]}]}}
    elif ending in ('error', 'untyped-error'):
        event = {'type': 'error', 'error': {
            'code': 'channel_rejected', 'message': 'Upstream rejected the request. ' * 20}}
    else:
        event = {'type': 'response.output_text.delta', 'delta': 'Unfinished response.'}
    event_name = event['type']
    if ending == 'untyped-error':
        del event['type']
    wire = ('event: ' + event_name + '\ndata: ' + json.dumps(event) + '\n\n').encode()

    class Upstream(BaseHTTPRequestHandler):
        def do_POST(self):
            self.rfile.read(int(self.headers.get('Content-Length', '0')))
            self.send_response(200)
            self.send_header('Content-Type', 'text/event-stream')
            self.send_header('Content-Length', str(len(wire)))
            self.end_headers()
            self.wfile.write(wire[:25])
            self.wfile.flush()
            time.sleep(0.05)
            self.wfile.write(wire[25:])

        def log_message(self, *_args):
            pass

    upstream = ThreadingHTTPServer(('127.0.0.1', 0), Upstream)
    thread = threading.Thread(target=upstream.serve_forever, daemon=True)
    thread.start()
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        port = sock.getsockname()[1]
    neutral = tmp_path / 'neutral.txt'
    neutral.write_text('Local stream protocol fixture.', encoding='utf-8')
    env = dict(os.environ, IG5_PORT=str(port), WB_UPSTREAMS='intl',
               IG5_PAYLOAD=str(neutral), IG5_DEBUG='',
               IG5_UPSTREAM=f'http://127.0.0.1:{upstream.server_port}/v1')
    env.pop('IG5_ONLY_FALLBACK', None)
    process = subprocess.Popen([node, str(Path(__file__).resolve().parent.parent / 'src/ig5-bridge.mjs')],
                               env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        deadline = time.monotonic() + 10
        while True:
            try:
                with opener.open(f'http://127.0.0.1:{port}/health', timeout=1):
                    break
            except OSError:
                if time.monotonic() >= deadline:
                    pytest.fail('Bridge did not start')
                time.sleep(0.1)
        request = urllib.request.Request(f'http://127.0.0.1:{port}/v1/responses',
                                         data=json.dumps({'model': 'fixture', 'input': 'hello',
                                                          'stream': True}).encode(),
                                         headers={'Content-Type': 'application/json'})
        with opener.open(request, timeout=10) as response:
            received = response.read()
        assert received.startswith(wire)
        if ending == 'truncated':
            assert b'event: response.failed' in received
            assert b'upstream_stream_broken' in received
        else:
            assert received == wire
    finally:
        process.terminate()
        process.communicate(timeout=10)
        upstream.shutdown()
        upstream.server_close()
        thread.join(timeout=5)
