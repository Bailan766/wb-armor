"""Real loopback HTTP and isolated client configuration for WB2API integration."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import threading
import tomllib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from wbarmor import core, preferences, wizard, wb2api

KEY = 'fixture-api-key'


@pytest.fixture
def local_api():
    state = {'status': 200, 'calls': [], 'models': ['cn:fixture', 'global:fixture-model'],
             'redirect': False, 'empty': False, 'bad_json': False}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            self.answer()

        def do_POST(self):
            self.answer()

        def answer(self):
            length = int(self.headers.get('Content-Length', 0))
            body = json.loads(self.rfile.read(length)) if length else None
            state['calls'].append((self.path, self.headers.get('Authorization'), body))
            if state['redirect']:
                self.send_response(302)
                self.send_header('Location', '/redirected')
                self.end_headers()
                return
            if state['status'] != 200:
                self.send_response(state['status'])
                self.end_headers()
                self.wfile.write(KEY.encode())
                return
            text = '' if state['empty'] else 'OK'
            if self.path.endswith('/models'):
                payload = {'data': [{'id': name} for name in state['models']]}
            elif self.path.endswith('/responses'):
                payload = {'output': [{'content': [{'type': 'output_text', 'text': text}]}]}
            else:
                payload = {'choices': [{'message': {'content': text}}]}
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.end_headers()
            self.wfile.write(b'not json' if state['bad_json'] else json.dumps(payload).encode())

    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f'http://127.0.0.1:{server.server_port}/v1', state
    server.shutdown()
    server.server_close()
    thread.join(timeout=2)


@pytest.fixture
def sandbox(tmp_path, monkeypatch):
    root = tmp_path / '中文 空格 project'
    root.mkdir()
    home = tmp_path / 'home'
    home.mkdir()
    config = root / 'config'
    config.mkdir()
    sample = config / 'catalog.sample.json'
    sample.write_text('{"models": []}', encoding='utf-8')
    for key, value in {
        'ROOT': root, 'HOME': home, 'CODEX_CFG': home / '.codex/config.toml',
        'CODEX_CAT': home / '.codex/catalog.json', 'CODEX_SAMPLE': sample,
        'DSH_PATCH': config / 'dsh-wb.patch.yml', 'BRIDGE': 'http://127.0.0.1:8790',
        'PORTS': {'8790': 'bridge'},
    }.items():
        monkeypatch.setattr(core, key, value)
    monkeypatch.setattr(preferences, 'FILE', root / '.wbarmor-ui.json')
    monkeypatch.setattr(core, 'start_all', lambda: pytest.fail('External connector started bundled services'))
    monkeypatch.setattr(wizard, '_check_ports', lambda _: pytest.fail('External connector checked bundled ports'))
    monkeypatch.setenv('WB_UPSTREAMS', 'intl')
    monkeypatch.setenv('IG5_PORT', '8790')
    return root, home


def settings(base, clients=None):
    return dict(api_port=8790, upstreams='intl', clients=clients or ['codex', 'dsh'],
                model='global:fixture-model', backend='wb2api', base_url=base)


@pytest.mark.parametrize('url', ['https://example.com/v1', 'http://127.0.0.1.evil/v1',
                                'file:///tmp', 'http://a:b@localhost:7863/v1',
                                'http://localhost:7863/v1?key=secret', 'http://localhost:99999',
                                'http://localhost:7863/admin', 'http://localhost:7863/#secret'])
def test_remote_and_ambiguous_urls_rejected(url):
    with pytest.raises(ValueError):
        wb2api.base_url(url)


def test_normalizes_loopback_and_preserves_global_ids(local_api):
    base, state = local_api
    state['models'] += ['global:fixture-model', 'bad\nmodel']
    assert wb2api.base_url(base.removesuffix('/v1') + '/') == base
    assert wb2api.models(base, KEY) == ['global:fixture-model', 'cn:fixture']
    assert state['calls'][0][1] == 'Bearer ' + KEY


@pytest.mark.parametrize('status', [401, 403, 500])
def test_http_errors_never_expose_response_or_key(local_api, status):
    base, state = local_api
    state['status'] = status
    with pytest.raises(ValueError) as error:
        wb2api.models(base, KEY)
    assert KEY not in str(error.value)


def test_redirect_does_not_forward_credentials(local_api):
    base, state = local_api
    state['redirect'] = True
    with pytest.raises(ValueError, match='302'):
        wb2api.models(base, KEY)
    assert len(state['calls']) == 1


@pytest.mark.parametrize('key', ['', 'abc\r\nAuthorization: bad', '非ASCII'])
def test_bad_key_rejected_before_request(local_api, key):
    base, state = local_api
    with pytest.raises(ValueError):
        wb2api.models(base, key)
    assert not state['calls']


@pytest.mark.parametrize('clients', [['codex'], ['dsh'], ['codex', 'dsh']])
def test_selected_clients_directly_configured_without_bundled_login(sandbox, local_api, clients):
    base, _ = local_api
    result = wizard.run(settings(base, clients), api_key=KEY)
    assert core.CODEX_CFG.exists() == ('codex' in clients)
    assert core.DSH_PATCH.exists() == ('dsh' in clients)
    if 'codex' in clients:
        data = tomllib.loads(core.CODEX_CFG.read_text(encoding='utf-8'))
        assert data['model_provider'] == 'wb2api'
        assert data['model'] == 'global:fixture-model'
        assert data['model_providers']['wb2api']['base_url'] == base
        assert data['model_providers']['wb2api']['experimental_bearer_token'] == KEY
        assert json.loads(core.CODEX_CAT.read_text())['models'][0]['slug'] == 'global:fixture-model'
    if 'dsh' in clients:
        body = core.DSH_PATCH.read_text(encoding='utf-8')
        assert base in body and 'global:fixture-model' in body
        api_line = next(line for line in body.splitlines() if 'apiKey:' in line)
        assert json.loads(api_line.split('apiKey:', 1)[1]) == KEY
    assert KEY not in json.dumps(result)
    assert KEY not in preferences.FILE.read_text()


def test_unavailable_model_and_wrong_key_do_not_write(sandbox, local_api):
    base, state = local_api
    state['models'] = ['global:other']
    with pytest.raises(wizard.FlowError, match='模型'):
        wizard.run(settings(base), api_key=KEY)
    state['status'] = 401
    with pytest.raises(ValueError, match='API Key'):
        wizard.run(settings(base), api_key=KEY)
    assert not core.CODEX_CFG.exists() and not core.DSH_PATCH.exists()
    assert not preferences.FILE.exists()


def test_undo_restores_exact_original_bytes_and_preserves_unrelated_provider(sandbox, local_api):
    base, _ = local_api
    core.CODEX_CFG.parent.mkdir()
    original = b'model = "old"\r\n[model_providers.ig5]\r\nname = "keep"\r\n'
    core.CODEX_CFG.write_bytes(original)
    result = wizard.run(settings(base), api_key=KEY)
    parsed = tomllib.loads(core.CODEX_CFG.read_text())
    assert parsed['model_providers']['ig5']['name'] == 'keep'
    assert wizard.restore_connection(result)
    assert core.CODEX_CFG.read_bytes() == original
    assert not core.CODEX_CAT.exists() and not core.DSH_PATCH.exists() and not preferences.FILE.exists()
    with pytest.raises(wizard.FlowError):
        wizard.restore_connection(result)


def test_undo_preflight_preserves_later_user_edits_without_partial_restore(sandbox, local_api):
    base, _ = local_api
    result = wizard.run(settings(base), api_key=KEY)
    codex_before = core.CODEX_CFG.read_bytes()
    core.DSH_PATCH.write_bytes(b'user edited later')
    with pytest.raises(wizard.FlowError, match='其他操作修改'):
        wizard.restore_connection(result)
    assert core.CODEX_CFG.read_bytes() == codex_before
    assert core.DSH_PATCH.read_bytes() == b'user edited later'


def test_missing_backup_refuses_undo_without_partial_restore(sandbox, local_api):
    base, _ = local_api
    core.DSH_PATCH.write_bytes(b'original')
    result = wizard.run(settings(base), api_key=KEY)
    snapshot = core.CODEX_CFG.read_bytes()
    Path(result['backups'][0]).unlink()
    with pytest.raises(wizard.FlowError, match='备份'):
        wizard.restore_connection(result)
    assert core.CODEX_CFG.read_bytes() == snapshot


def test_partial_deployment_restores_external_client_files(sandbox, local_api, monkeypatch):
    base, _ = local_api
    core.DSH_PATCH.write_bytes(b'original dsh')
    def fail(**kwargs):
        core.DSH_PATCH.write_bytes(b'partial')
        raise OSError('private-detail')
    monkeypatch.setattr(core, 'deploy_dsh', fail)
    with pytest.raises(wizard.FlowError, match='原配置已恢复'):
        wizard.run(settings(base), api_key=KEY)
    assert core.DSH_PATCH.read_bytes() == b'original dsh'
    assert not core.CODEX_CFG.exists() and not core.CODEX_CAT.exists()


def test_real_protocol_tests_require_text_and_are_only_explicit(sandbox, local_api):
    base, state = local_api
    result = wizard.run(settings(base), api_key=KEY)
    assert [call[0] for call in state['calls']] == ['/v1/models']
    lines = wizard.test_connection(result, KEY)
    assert len(lines) == 2 and 'Responses' in lines[0] and 'Chat Completions' in lines[1]
    assert [call[0] for call in state['calls']][-2:] == ['/v1/responses', '/v1/chat/completions']
    state['empty'] = True
    with pytest.raises(ValueError, match='有效文本'):
        wizard.test_connection(result, KEY)
    wizard.restore_connection(result)
    with pytest.raises(wizard.FlowError, match='已撤销'):
        wizard.test_connection(result, KEY)


def test_dsh_launch_receives_key_only_in_child(sandbox, local_api, monkeypatch):
    base, _ = local_api
    wizard.run(settings(base), api_key=KEY)
    monkeypatch.setenv('DEEPSEEK_API_KEY', 'original-global')
    monkeypatch.setattr(shutil, 'which', lambda name: 'dsh')
    calls = []
    monkeypatch.setattr(subprocess, 'Popen', lambda args, **kwargs: calls.append((args, kwargs)))
    wizard.open_client('dsh', api_key=KEY)
    assert calls[0][1]['env']['DEEPSEEK_API_KEY'] == KEY
    assert os.environ['DEEPSEEK_API_KEY'] == 'original-global'


def test_invalid_json_and_empty_models_report_actionable_errors(local_api):
    base, state = local_api
    state['bad_json'] = True
    with pytest.raises(ValueError, match='JSON API'):
        wb2api.models(base, KEY)
    state.update(bad_json=False, models=[])
    with pytest.raises(ValueError, match='授权 WorkBuddy 国际版'):
        wb2api.models(base, KEY)
