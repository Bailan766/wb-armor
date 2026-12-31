"""Regression checks for release metadata, documented CLI and setup dry runs.

Run with pytest, or directly: python -B tests/test_project_contract.py.
"""
import ast
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from wbarmor import __version__, core, setup as setup_mod, upstreams
from wbarmor.cli import build_parser, cmd_deploy, cmd_token_browser


def file_hashes(root):
    return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in root.rglob('*') if p.is_file()
            # PowerShell itself may create an engine startup cache under HOME.
            # Compare every project/config file while excluding that host cache.
            and not p.relative_to(root).as_posix().startswith('home/AppData/Local/Microsoft/PowerShell/')}


class ProjectContractTests(unittest.TestCase):
    def test_versions_and_gui_title_agree(self):
        package = json.loads((ROOT / 'package.json').read_text(encoding='utf-8'))
        self.assertEqual(package['version'], __version__)
        readme = (ROOT / 'README.md').read_text(encoding='utf-8')
        self.assertEqual(readme.splitlines()[0], f'# wb-armor {__version__}')
        tree = ast.parse((ROOT / 'gui/app.py').read_text(encoding='utf-8'))
        title = next(n.args[0] for n in ast.walk(tree)
                     if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
                     and n.func.attr == 'title')
        self.assertEqual(eval(compile(ast.Expression(title), '<title>', 'eval'),
                              {'__version__': __version__}), f'wb-armor {__version__}')

    def test_documented_deploy_commands_dispatch(self):
        for name in ('codex', 'dsh'):
            args = build_parser().parse_args(['deploy', name])
            self.assertEqual(args.what, name)
            self.assertIs(args.fn, cmd_deploy)
            with patch.object(core, 'deploy_codex', return_value=[]) as codex, \
                 patch.object(core, 'deploy_dsh', return_value=[]) as dsh:
                self.assertEqual(args.fn(args), 0)
                self.assertEqual(codex.call_count, int(name == 'codex'))
                self.assertEqual(dsh.call_count, int(name == 'dsh'))
        for path in ('README.md', 'scripts/build-release.ps1'):
            text = (ROOT / path).read_text(encoding='utf-8-sig')
            self.assertNotIn('deploy-codex', text)
            self.assertNotIn('deploy-dsh', text)

    def test_login_hint_parses(self):
        from contextlib import redirect_stdout
        from io import StringIO
        output = StringIO()
        args = build_parser().parse_args(['adv', 'token-browser'])
        with patch.object(core, 'open_login_browser', return_value=[]), redirect_stdout(output):
            self.assertEqual(cmd_token_browser(args), 0)
        command = output.getvalue().split('python -m wbarmor ', 1)[1].strip()
        self.assertTrue(build_parser().parse_args(command.split()).capture)

    def test_check_plan_respects_skip_flags_without_actions(self):
        from unittest.mock import Mock
        stub = Mock()
        snap = {'python': (3, 12), 'node': (20,), 'sessions': {}, 'lines': upstreams.ALL}
        with patch.object(setup_mod, 'snapshot', return_value=snap):
            ok, lines = setup_mod.run(stub, check_only=True, skip_login=True, no_start=True)
        self.assertTrue(ok)
        self.assertEqual(stub.mock_calls, [])
        self.assertTrue(any('[skip] login-intl:' in s for s in lines))
        self.assertTrue(any('[skip] login-cn:' in s for s in lines))
        self.assertTrue(any('[skip] start:' in s for s in lines))

    def test_powershell_check_never_reaches_mutating_boundaries(self):
        shells = list(dict.fromkeys(filter(None, (shutil.which('powershell'), shutil.which('pwsh')))))
        if not shells:
            self.skipTest('PowerShell is not installed')
        harness = ROOT / 'tests/setup-check-probe.ps1'
        for shell in shells:
            for scenario in ('missing', 'no-node', 'ready'):
                with self.subTest(shell=shell, scenario=scenario):
                    command = [shell, '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', str(harness), '-Source',
                               str(ROOT / 'scripts/setup.ps1'), '-Scenario', scenario]
                    result = subprocess.run(command, capture_output=True, text=True,
                                            encoding='utf-8', errors='replace', timeout=30)
                    self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                    self.assertNotIn('SIDE_EFFECT', result.stdout + result.stderr)
                    self.assertIn('[skip] Start services' if scenario == 'missing'
                                  else '--check --skip-login --no-start', result.stdout)

    def test_real_check_preserves_clean_project_and_home(self):
        shells = list(dict.fromkeys(filter(None, (shutil.which('powershell'), shutil.which('pwsh')))))
        if not shells:
            self.skipTest('PowerShell is not installed')
        with tempfile.TemporaryDirectory(prefix='wbarmor-check-') as tmp:
            fixture = Path(tmp) / '中文 空格 project'
            fixture.mkdir()
            for name in ('wbarmor', 'scripts'):
                shutil.copytree(ROOT / name, fixture / name, ignore=shutil.ignore_patterns('__pycache__'))
            home = Path(tmp) / 'home'
            home.mkdir()
            before = file_hashes(Path(tmp))
            env = os.environ.copy()
            env.update(HOME=str(home), USERPROFILE=str(home), PYTHONDONTWRITEBYTECODE='1',
                       PYTHONUTF8='1', PYTHONIOENCODING='utf-8')
            env['PATH'] = str(Path(sys.executable).parent) + os.pathsep + env.get('PATH', '')
            for shell in shells:
                result = subprocess.run([shell, '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', str(fixture / 'scripts/setup.ps1'),
                                         '-Check', '-SkipLogin', '-NoStart'], env=env,
                                        capture_output=True, text=True, encoding='utf-8',
                                        errors='replace', timeout=30)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertIn('[skip] start:', result.stdout)
                self.assertEqual(file_hashes(Path(tmp)), before)


if __name__ == '__main__':
    unittest.main(verbosity=2)
