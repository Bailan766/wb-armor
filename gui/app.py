"""A single guided entry: accounts -> destination -> start and connect."""
from __future__ import annotations

import queue
import subprocess
import sys
import threading
import tkinter as tk
import webbrowser
from pathlib import Path
from tkinter import messagebox, ttk

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from wbarmor import __version__, core, preferences, wizard, wb2api


class App(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title(f"wb-armor {__version__}")
        self.geometry('820x740')
        self.minsize(760, 700)
        self.configure(background='#f4f6fa')
        self.settings = preferences.load()
        self.rows = []
        self.result = None
        self.external_key = ''
        self.available_models = []
        self.busy = False
        self.q = queue.Queue()
        self.actions = []
        self.line_vars = {}
        self.picked = set()
        self.events = []
        self.log_window = None
        self._style()
        header = ttk.Frame(self, padding=(30, 20))
        header.pack(fill='x')
        ttk.Label(header, text='wb-armor', style='Brand.TLabel').pack(side='left')
        self._button(header, '高级设置', self.open_advanced, side='right', style='Quiet.TButton')
        self._button(header, '运行日志', self.open_logs, side='right', style='Quiet.TButton')
        self.step = tk.StringVar(value='准备连接')
        ttk.Label(self, textvariable=self.step, style='Muted.TLabel', padding=(32, 0)).pack(fill='x')
        self.status = tk.StringVar(value='就绪')
        ttk.Label(self, textvariable=self.status, style='Muted.TLabel', padding=(32, 12),
                  wraplength=700).pack(side='bottom', fill='x')
        self.page = ttk.Frame(self, padding=(30, 18))
        self.page.pack(fill='both', expand=True)
        self.protocol('WM_DELETE_WINDOW', self.close)
        self.show_home()
        self.after(100, self._drain)

    def _style(self):
        style = ttk.Style(self)
        style.theme_use('clam')
        style.configure('.', font=('Microsoft YaHei UI', 10), background='#f4f6fa', foreground='#162338')
        style.configure('TFrame', background='#f4f6fa')
        style.configure('Card.TFrame', background='white')
        style.configure('Card.TLabel', background='white')
        style.configure('Title.TLabel', font=('Microsoft YaHei UI', 23, 'bold'))
        style.configure('Brand.TLabel', font=('Microsoft YaHei UI', 14, 'bold'))
        style.configure('Heading.TLabel', font=('Microsoft YaHei UI', 12, 'bold'), background='white')
        style.configure('Muted.TLabel', foreground='#607086')
        style.configure('Hint.TLabel', foreground='#607086', background='white')
        style.configure('TButton', padding=(14, 9))
        style.configure('Primary.TButton', background='#245cdd', foreground='white',
                        font=('Microsoft YaHei UI', 11, 'bold'), padding=(24, 13))
        style.map('Primary.TButton', background=[('disabled', '#a1b8eb'), ('active', '#174ac1')],
                  foreground=[('disabled', 'white')])
        style.configure('Quiet.TButton', padding=(10, 5))
        style.configure('TCheckbutton', background='white', padding=5)
        style.configure('TEntry', fieldbackground='white', padding=7)
        style.configure('TCombobox', fieldbackground='white', padding=7)

    def _button(self, parent, text, command, *, side='left', style='TButton'):
        button = ttk.Button(parent, text=text, command=command, style=style)
        button.pack(side=side, padx=(0, 8), pady=4)
        self.actions.append(button)
        return button

    def _clear(self, step):
        for widget in self.page.winfo_children():
            widget.destroy()
        self.actions = [w for w in self.actions if w.winfo_exists()]
        self.step.set(step)

    def _title(self, title, subtitle):
        ttk.Label(self.page, text=title, style='Title.TLabel').pack(anchor='w', pady=(0, 9))
        ttk.Label(self.page, text=subtitle, style='Muted.TLabel', wraplength=700,
                  justify='left').pack(anchor='w', pady=(0, 20))

    def _card(self):
        frame = ttk.Frame(self.page, style='Card.TFrame', padding=18)
        frame.pack(fill='x', pady=(0, 12))
        return frame

    def show_home(self):
        self._clear('准备连接')
        self._title('WorkBuddy 国际版，一键接入',
                    '读取已有授权，选择客户端，自动配置。国际版已登录时直接进入接入设置。')
        card = self._card()
        for title, body in (
            ('1   检查登录', '已有登录直接用；缺少凭据时，打开浏览器登录后自动读取。'),
            ('2   选择接入', '勾选 Codex、DeepSeek Harness 或两者，确认端口与模型。'),
            ('3   自动部署', '启动反代，备份原配置，写入 API 地址和本地接入参数。'),
        ):
            ttk.Label(card, text=title, style='Heading.TLabel').pack(anchor='w', pady=(3, 5))
            ttk.Label(card, text=body, style='Hint.TLabel', wraplength=640).pack(anchor='w', pady=(0, 15))
        controls = ttk.Frame(self.page)
        controls.pack(fill='x', pady=8)
        self._button(controls, '一键启动反代', self.begin, style='Primary.TButton')
        self._button(controls, '接入已有 WB2API', self.show_external)
        ttk.Label(self.page, text='登录凭据留在本机；客户端配置写入前会自动备份。',
                  style='Muted.TLabel').pack(anchor='w', pady=12)

    def begin(self):
        if self.settings.get('backend') == 'wb2api':
            self.settings['model'] = preferences.DEFAULTS['model']
        self.settings['backend'] = 'bundled'
        self.settings['upstreams'] = 'intl'
        self.external_key = ''
        self.available_models = []
        self.picked = {'intl'}
        self.status.set('正在读取本机登录状态…')
        self._job(wizard.accounts, self._after_accounts)

    def _after_accounts(self, rows):
        self.rows = rows
        if any(row['name'] == 'intl' and row['ready'] for row in rows):
            self.settings['upstreams'] = 'intl'
            self.show_options()
            self.status.set('已读取国际版授权，选好客户端后即可启动')
        else:
            self.show_accounts(rows)

    def show_external(self):
        self._clear('接入本机 WB2API')
        self._title('连接你已有的 WB2API',
                    '先启动 WB2API，在它的控制台授权 WorkBuddy 国际版。本向导读取实际模型并自动配置客户端。')
        card = self._card()
        ttk.Label(card, text='服务地址', style='Heading.TLabel').pack(anchor='w')
        self.external_url = tk.StringVar(value=self.settings.get('base_url', preferences.DEFAULTS['base_url']))
        ttk.Entry(card, textvariable=self.external_url, width=62).pack(fill='x', pady=(8, 18))
        ttk.Label(card, text='API Key', style='Heading.TLabel').pack(anchor='w')
        self.key_var = tk.StringVar(value=self.external_key)
        ttk.Entry(card, textvariable=self.key_var, show='●', width=62).pack(fill='x', pady=(8, 12))
        ttk.Label(card, text='使用“API 接入”页的 API Key；它与控制台管理密钥不同。',
                  style='Hint.TLabel', wraplength=630).pack(anchor='w')
        ttk.Label(card, text='密钥会写入你勾选客户端的本地配置，不写入偏好文件或运行记录。',
                  style='Hint.TLabel', wraplength=630).pack(anchor='w', pady=(10, 0))
        controls = ttk.Frame(self.page)
        controls.pack(fill='x', pady=8)
        self._button(controls, '连接并读取模型', self.load_external, style='Primary.TButton')
        self._button(controls, '打开 WB2API 控制台', self.open_external_console)
        self._button(controls, '返回', self.show_home)
        self.status.set('支持本机 WB2API；默认端口 7863，也可填写你自己的端口')

    def open_external_console(self):
        try:
            base = wb2api.base_url(self.external_url.get())
        except ValueError as error:
            self.status.set(str(error))
            return
        webbrowser.open(base.removesuffix('/v1') + '/')

    def load_external(self):
        try:
            base = wb2api.base_url(self.external_url.get())
        except ValueError as error:
            self.status.set(str(error))
            return
        key = self.key_var.get().strip()
        self.status.set('正在验证 API Key 并读取实际可用模型…')
        self._job(lambda: (base, key, wb2api.models(base, key)), self._external_ready)

    def _external_ready(self, value):
        base, self.external_key, self.available_models = value
        self.key_var.set('')
        self.settings.update(backend='wb2api', base_url=base, upstreams='intl')
        if self.settings['model'] not in self.available_models:
            self.settings['model'] = self.available_models[0]
        self.show_options()
        self.status.set(f'已从 WB2API 读取 {len(self.available_models)} 个模型；优先列出 global: 国际版模型')

    def show_accounts(self, rows, show_all=False):
        self.rows = rows
        self.show_all_accounts = show_all
        if not self.picked:
            ready = {r['name'] for r in rows if r['ready']}
            wanted = {'intl', 'cn'} if self.settings['upstreams'] == 'both' else {self.settings['upstreams']}
            self.picked = ready & wanted or ready or {'intl'}
        self._clear('第 1 步 / 3 · 登录来源')
        self._title('先确认从哪里接入', '已登录的来源会自动读取 Token。只需勾选你想使用的来源。')
        self.line_vars = {}
        for row in rows:
            if not show_all and row['name'] != 'intl':
                continue
            card = self._card()
            self.line_vars[row['name']] = tk.BooleanVar(value=row['name'] in self.picked)
            ttk.Checkbutton(card, text='WorkBuddy 国际版' if row['name'] == 'intl' else 'CodeBuddy 国内版',
                            variable=self.line_vars[row['name']]).pack(anchor='w')
            detail = ('已就绪' if row['ready'] else '需要登录') + ' · ' + row['detail']
            if row['account']:
                detail += ' · ' + row['account']
            ttk.Label(card, text=detail, style='Hint.TLabel', wraplength=630).pack(anchor='w', padx=5, pady=6)
            self._button(card, '重新登录' if row['ready'] else '去登录，自动读取 Token',
                         lambda name=row['name']: self.do_login(name), style='Quiet.TButton')
        controls = ttk.Frame(self.page)
        controls.pack(fill='x', pady=10)
        self._button(controls, '下一步：选择客户端', self.choose_clients, style='Primary.TButton')
        self._button(controls, '重新读取', self.refresh_accounts)
        self._button(controls, '返回', self.show_home)
        if not show_all:
            self._button(controls, '其他登录来源', lambda: self.show_accounts(self.rows, show_all=True),
                         style='Quiet.TButton')
        ttk.Label(self.page, text='浏览器中的账号验证由你完成，登录成功后向导会自动继续。',
                  style='Muted.TLabel').pack(anchor='w', pady=8)
        self.status.set('选择已登录的来源后，点击下一步')

    def _remember_lines(self):
        self.picked = {name for name, var in self.line_vars.items() if var.get()}

    def refresh_accounts(self):
        self._remember_lines()
        self._job(wizard.accounts, lambda rows: self.show_accounts(rows, show_all=self.show_all_accounts))

    def do_login(self, name):
        self._remember_lines()
        self.picked.add(name)
        self.status.set('正在准备登录，请在打开的浏览器中完成验证（最多等待 5 分钟）…')
        self._job(lambda: wizard.login(name), self._after_login)

    def _after_login(self, rows):
        self.rows = rows
        ready = {row['name'] for row in rows if row['ready']}
        if self.picked and self.picked <= ready:
            self.settings['upstreams'] = 'both' if len(self.picked) == 2 else next(iter(self.picked))
            self.show_options()
            self.status.set('授权成功，已自动进入客户端选择')
        else:
            self.show_accounts(rows, show_all=len(self.picked) > 1 or 'cn' in self.picked)

    def choose_clients(self):
        self._remember_lines()
        ready = {r['name'] for r in self.rows if r['ready']}
        if not self.picked or not self.picked <= ready:
            self.status.set('请先登录所选来源，或取消勾选尚未登录的来源')
            return
        self.settings['upstreams'] = 'both' if len(self.picked) == 2 else next(iter(self.picked))
        self.show_options()

    def show_options(self):
        external = self.settings.get('backend') == 'wb2api'
        self._clear('第 2 步 / 3 · 接入设置')
        self._title('把反代接到哪里？', '可以同时选择两个客户端。地址与本地接入参数会自动填入，无需手动复制。')
        card = self._card()
        self.client_vars = {}
        for key, label in (('codex', 'Codex'), ('dsh', 'DeepSeek Harness')):
            var = tk.BooleanVar(value=key in self.settings['clients'])
            self.client_vars[key] = var
            ttk.Checkbutton(card, text=label, variable=var).pack(anchor='w', pady=4)
        ttk.Label(card, text='DeepSeek Harness 使用 web 配置 + 本次接入补丁打开。',
                  style='Hint.TLabel').pack(anchor='w', padx=5, pady=7)
        form = self._card()
        if external:
            ttk.Label(form, text='WB2API 地址', style='Card.TLabel').grid(row=0, column=0, sticky='w', padx=(0, 16), pady=5)
            ttk.Label(form, text=self.settings['base_url'], style='Hint.TLabel').grid(row=0, column=1, columnspan=2, sticky='w')
        else:
            self._port_form(form)
        ttk.Label(form, text='默认模型', style='Card.TLabel').grid(row=1, column=0, sticky='w', pady=10)
        self.model_var = tk.StringVar(value=self.settings['model'])
        self.model_entry = ttk.Combobox(form, textvariable=self.model_var,
                                      values=self.available_models if external else wizard.model_choices(self.settings),
                                      state='readonly' if external else 'normal', width=38)
        self.model_entry.grid(row=1, column=1, columnspan=2, sticky='ew', pady=10)
        self.url_var = tk.StringVar(value='将写入：' + self.settings['base_url'] if external else '')
        if not external:
            self.port_var.trace_add('write', self._preview_url)
            self._preview_url()
        ttk.Label(form, textvariable=self.url_var, style='Hint.TLabel').grid(row=2, column=0, columnspan=3, sticky='w', pady=8)
        controls = ttk.Frame(self.page)
        controls.pack(fill='x', pady=8)
        self._button(controls, '保存并自动接入' if external else '启动并自动接入', self.connect, style='Primary.TButton')
        self._button(controls, '上一步', self.show_external if external else lambda: self.show_accounts(self.rows))
        self.status.set('确认后，将备份并更新勾选客户端的配置')

    def _port_form(self, form):
        ttk.Label(form, text='API 端口', style='Card.TLabel').grid(row=0, column=0, sticky='w', padx=(0, 16), pady=5)
        self.port_var = tk.StringVar(value=str(self.settings['api_port']))
        self.port_entry = ttk.Entry(form, textvariable=self.port_var, width=12)
        self.port_entry.grid(row=0, column=1, sticky='w', pady=5)
        ttk.Label(form, text='默认 8790，一般保持即可', style='Hint.TLabel').grid(row=0, column=2, padx=12)

    def _preview_url(self, *_):
        self.url_var.set(f'将写入：http://127.0.0.1:{self.port_var.get().strip()}/v1')

    def connect(self):
        settings = dict(self.settings, api_port=self.settings['api_port'] if self.settings.get('backend') == 'wb2api' else self.port_var.get(), model=self.model_var.get(),
                        clients=[name for name, var in self.client_vars.items() if var.get()])
        try:
            settings = wizard.validate(settings, self.rows)
        except (ValueError, wizard.FlowError) as error:
            self.status.set(str(error))
            return
        self.settings = settings
        self._clear('第 3 步 / 3 · 启动与部署')
        self._title('正在为你接通', '启动成功后才会写入客户端配置。请保持窗口打开。')
        self.progress_text = tk.StringVar(value='准备检查运行环境…')
        card = self._card()
        ttk.Label(card, textvariable=self.progress_text, style='Heading.TLabel', wraplength=630).pack(anchor='w', pady=16)
        self.progress = ttk.Progressbar(card, mode='indeterminate', length=580)
        self.progress.pack(fill='x', pady=12)
        self.progress.start(15)
        self._job(lambda: wizard.run(settings, lambda stage, detail: self.q.put(('progress', detail)), api_key=self.external_key),
                  self.show_result, self.show_failure)

    def show_result(self, result):
        self.result = result
        self._clear('连接已完成')
        self._title('配置已写入，试一下连接', result['note'])
        card = self._card()
        ttk.Label(card, text='本地 API 地址', style='Hint.TLabel').pack(anchor='w')
        entry = ttk.Entry(card, width=60)
        entry.insert(0, result['base_url'])
        entry.configure(state='readonly')
        entry.pack(fill='x', pady=(8, 12))
        labels = {'codex': 'Codex', 'dsh': 'DeepSeek Harness'}
        ttk.Label(card, text='已接入：' + '、'.join(labels[c] for c in self.settings['clients']),
                  style='Heading.TLabel').pack(anchor='w', pady=5)
        ttk.Label(card, text='模型：' + self.settings['model'], style='Hint.TLabel').pack(anchor='w', pady=5)
        ttk.Label(card, text='可测试真实模型回复，也可在本窗口撤销本次接入。', style='Hint.TLabel').pack(anchor='w', pady=5)
        controls = ttk.Frame(self.page)
        controls.pack(fill='x', pady=8)
        for client in self.settings['clients']:
            self._button(controls, '打开 ' + labels[client],
                         lambda name=client: self._job(lambda: wizard.open_client(name, api_key=self.external_key or None), self._opened),
                         style='Primary.TButton')
        secondary = ttk.Frame(self.page)
        secondary.pack(fill='x', pady=5)
        self._button(secondary, '复制 API 地址', self.copy_url)
        self._button(secondary, '测试连接', self.check_connection)
        self._button(secondary, '撤销本次接入', self.undo_connection)
        self._button(secondary, '调整接入设置', self.begin)
        ttk.Label(self.page, text='“测试连接”会按所选客户端各发送一次短请求，消耗少量账号额度。',
                  style='Muted.TLabel', wraplength=690).pack(anchor='w', pady=6)
        for path in result['files']:
            self.events.append('已写入：' + path)
        for path in result['backups']:
            self.events.append('备份：' + path)
        self.status.set('配置已写入 · 真实模型回复尚待测试 · 服务在后台运行')

    def check_connection(self):
        self.status.set('正在测试所选客户端使用的 API 协议，请稍候…')
        self._job(lambda: wizard.test_connection(self.result, self.external_key), self._opened)

    def undo_connection(self):
        if messagebox.askyesno('撤销本次接入', '恢复本次接入前的客户端配置？后台服务将保持运行。'):
            self._job(lambda: wizard.restore_connection(self.result), self._undone)

    def _undone(self, lines):
        self.events.extend(lines)
        self.result = None
        self.settings = preferences.load()
        self.show_home()
        self.status.set(lines[0])

    def copy_url(self):
        self.clipboard_clear()
        self.clipboard_append(self.result['base_url'])
        self.status.set('API 地址已复制')

    def _opened(self, lines):
        self.events.extend(lines)
        self.status.set('；'.join(lines))

    def show_failure(self, error):
        self._clear('接入尚未完成')
        self._title('还有一步需要处理', str(error))
        controls = ttk.Frame(self.page)
        controls.pack(fill='x', pady=15)
        self._button(controls, '返回设置后重试', self.show_options, style='Primary.TButton')
        self._button(controls, '查看日志', self.open_logs)
        self.status.set('请按提示处理后重试；失败不会显示为接入成功')

    def _job(self, fn, on_ok, on_error=None):
        if self.busy:
            return
        self.busy = True
        for widget in self.actions:
            if widget.winfo_exists():
                widget.state(['disabled'])
        def work():
            try:
                self.q.put(('success', (fn(), on_ok)))
            except Exception as error:
                message = str(error) if isinstance(error, (wizard.FlowError, ValueError)) else '操作未完成，请查看运行日志后重试。'
                self.q.put(('failure', (message, on_error)))
        threading.Thread(target=work, daemon=True).start()

    def _drain(self):
        try:
            while True:
                kind, value = self.q.get_nowait()
                if kind == 'progress':
                    self.events.append(value)
                    self.status.set(value)
                    if hasattr(self, 'progress_text'):
                        self.progress_text.set(value)
                    continue
                self.busy = False
                for widget in self.actions:
                    if widget.winfo_exists():
                        widget.state(['!disabled'])
                if hasattr(self, 'progress') and self.progress.winfo_exists():
                    self.progress.stop()
                if kind == 'success':
                    result, callback = value
                    callback(result)
                else:
                    error, callback = value
                    self.events.append(error)
                    (callback or self.status.set)(error)
        except queue.Empty:
            pass
        self.after(100, self._drain)

    def open_logs(self):
        if self.log_window and self.log_window.winfo_exists():
            self.log_window.lift()
            return
        self.log_window = tk.Toplevel(self)
        self.log_window.title('运行日志')
        self.log_window.geometry('800x460')
        text = tk.Text(self.log_window, wrap='word', padx=12, pady=12, font=('Consolas', 10))
        text.pack(fill='both', expand=True)
        text.insert('end', '\n'.join(self.events) or '尚无运行记录。点击“一键启动反代”开始。')
        text.configure(state='disabled')
        self._job(lambda: core.logs_tail(40), lambda lines: self._show_log_lines(text, lines))

    @staticmethod
    def _show_log_lines(text, lines):
        if text.winfo_exists():
            text.configure(state='normal')
            text.insert('end', '\n\n' + '\n'.join(lines))
            text.configure(state='disabled')

    def open_advanced(self):
        subprocess.Popen([sys.executable, str(ROOT / 'gui/advanced.py')], cwd=str(ROOT))
        self.status.set('已打开高级设置；日常接入使用“一键启动反代”即可')

    def close(self):
        if self.busy:
            messagebox.showinfo('正在处理', '当前任务尚未结束，请完成浏览器登录或等待当前步骤返回。')
            return
        self.destroy()


def main():
    App().mainloop()


if __name__ == '__main__':
    main()
