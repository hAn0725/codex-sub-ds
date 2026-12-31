"""The only paid failover signals accepted from the primary provider."""
import json
import os
import uuid
from pathlib import Path

SETTINGS = Path.home() / 'AppData' / 'Local' / 'CodexDS' / 'official-backup.json'
FALLBACK_REASONS = {'quota-exhausted', 'service-stopped'}
QUOTA = {'insufficient_quota', 'quota_exhausted', 'insufficient_balance',
         'balance_exhausted', 'account_quota_exceeded', 'billing_hard_limit_reached'}
STOPPED = {'service_discontinued', 'service_shutdown', 'service_suspended',
           'provider_shutdown', 'service_stopped', 'service_offline', 'service_under_maintenance'}


def enabled():
    try:
        return json.loads(SETTINGS.read_text(encoding='utf8')).get('enabled') is True
    except FileNotFoundError:
        return True
    except (OSError, ValueError, AttributeError):
        return False


def set_enabled(value):
    if type(value) is not bool:
        raise ValueError('Expected a boolean')
    SETTINGS.parent.mkdir(parents=True, exist_ok=True)
    tmp = SETTINGS.with_suffix('.' + uuid.uuid4().hex)
    tmp.write_text(json.dumps({'enabled': value}), encoding='utf8')
    os.replace(tmp, SETTINGS)
    if enabled() != value:
        raise OSError('Unable to verify fallback setting')


def classify(status, body):
    """No inference from slow connections, arbitrary error text or bare 429/503."""
    if status in (401, 403):
        return None
    if not isinstance(body, dict):
        body = {}
    error = body.get('error') or body
    if not isinstance(error, dict):
        error = {}
    codes = {str(error.get(k, '')).strip().lower() for k in ('code', 'type')}
    if codes & {'rate_limit_exceeded', 'rate_limit_error', 'invalid_api_key', 'invalid_token'}:
        return None
    if codes & QUOTA:
        return 'quota-exhausted'
    if codes & STOPPED:
        return 'service-stopped'
    if status in (402,429) and str(error.get('message','')).strip().lower().rstrip('.。') in {
        'insufficient balance','quota exhausted','账户余额不足','余额不足','额度已用完','额度已耗尽'
    }:
        return 'quota-exhausted'
    return None


def dialog():
    import tkinter as tk
    from tkinter import ttk
    root = tk.Tk()
    root.title('DeepSeek 官方备用渠道')
    root.resizable(False, False)
    pane = ttk.Frame(root, padding=20)
    pane.pack()
    ttk.Label(pane, text='首选渠道始终为 OpenDesign', font=('Microsoft YaHei UI', 12)).pack(anchor='w')
    ttk.Label(pane, text='开启后，仅在明确提示额度耗尽或服务停止时允许官方付费调用。\n限流、网络错误和超时不会触发切换。关闭不撤回已经发送的请求。').pack(pady=12)
    status = ttk.Label(pane)
    status.pack()
    row = ttk.Frame(pane)
    row.pack(pady=10)
    def refresh():
        active = enabled()
        status.config(text='当前状态：' + ('允许有条件使用官方备用' if active else '只使用 OpenDesign'))
        on.config(state='disabled' if active else 'normal')
        off.config(state='normal' if active else 'disabled')
    def change(value):
        try:
            set_enabled(value)
            refresh()
        except OSError:
            status.config(text='保存失败，请检查本机文件权限')
    on = ttk.Button(row, text='开启官方备用', command=lambda: change(True))
    off = ttk.Button(row, text='关闭官方备用', command=lambda: change(False))
    on.pack(side='left', padx=8)
    off.pack(side='left', padx=8)
    refresh()
    root.mainloop()


if __name__ == '__main__':
    dialog()
