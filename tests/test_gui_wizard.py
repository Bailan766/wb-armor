"""Exercise real Tk widgets with fixture accounts, without client or auth actions."""
import importlib.util
from pathlib import Path
import sys
from unittest.mock import patch

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from wbarmor import preferences


@pytest.fixture(scope='module')
def gui_root():
    spec = importlib.util.spec_from_file_location('wizard_gui_fixture', ROOT / 'gui/app.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    with patch.object(preferences, 'load', lambda: dict(preferences.DEFAULTS, clients=['codex'])):
        instance = module.App()
    instance.withdraw()
    yield instance
    instance.destroy()


@pytest.fixture
def app(gui_root):
    gui_root.settings = dict(preferences.DEFAULTS, clients=['codex'])
    gui_root.picked = set()
    gui_root.show_home()
    return gui_root


def rows(ready=True):
    return [dict(name='intl', label='国际版', ready=ready, account='', detail='fixture'),
            dict(name='cn', label='国内版', ready=False, account='', detail='fixture')]


def test_ready_international_skips_account_screen(app):
    app._after_accounts(rows())
    assert hasattr(app, 'client_vars') and app.settings['upstreams'] == 'intl'
    assert '读取国际版授权' in app.status.get()


def test_missing_account_shows_only_international_by_default(app):
    app._after_accounts(rows(False))
    assert set(app.line_vars) == {'intl'}
    app.show_accounts(rows(False), show_all=True)
    assert set(app.line_vars) == {'intl', 'cn'}


def test_successful_login_moves_to_client_selection(app):
    app.show_accounts(rows(False))
    app.picked = {'intl'}
    app._after_login(rows())
    assert set(app.client_vars) == {'codex', 'dsh'}


def test_external_form_keeps_key_masked_and_uses_actual_models(app):
    app.show_external()
    entries = [widget for card in app.page.winfo_children() for widget in card.winfo_children()
               if widget.winfo_class() == 'TEntry']
    assert entries[1].cget('show') == '●'
    app._external_ready(('http://127.0.0.1:7863/v1', 'fixture-key', ['global:actual']))
    assert app.settings['model'] == 'global:actual'
    assert tuple(app.model_entry['values']) == ('global:actual',)
    assert str(app.model_entry['state']) == 'readonly'
    assert app.key_var.get() == ''


def test_begin_returns_to_bundled_international(app, monkeypatch):
    app.settings.update(backend='wb2api', model='global:actual')
    calls = []
    monkeypatch.setattr(app, '_job', lambda fn, callback: calls.append(callback))
    app.begin()
    assert app.settings['backend'] == 'bundled' and app.settings['upstreams'] == 'intl'
    assert app.settings['model'] == preferences.DEFAULTS['model']
    assert calls[0] == app._after_accounts
