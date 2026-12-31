import os, getpass, win32cred, pywintypes

def key(provider):
    assert provider in ('official','opendesign')
    try:
        blob=win32cred.CredRead('CodexDS:'+provider,1)['CredentialBlob']
        return blob if isinstance(blob,str) else blob.decode('utf-16-le')
    except pywintypes.error:
        name={'official':'DEEPSEEK_API_KEY','opendesign':'OPENDESIGN_API_KEY'}[provider]
        if os.getenv(name):return os.environ[name].strip()
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER,'Environment') as k:
                return winreg.QueryValueEx(k,name)[0].strip()
        except OSError:return ''

def save(name,secret):
    win32cred.CredWrite(dict(Type=1,TargetName='CodexDS:'+name,UserName=name,
      CredentialBlob=secret,Persist=win32cred.CRED_PERSIST_LOCAL_MACHINE),0)
    blob=win32cred.CredRead('CodexDS:'+name,1)['CredentialBlob']
    if (blob if isinstance(blob,str) else blob.decode('utf-16-le'))!=secret:
        raise RuntimeError('Credential verification failed.')

def dialog():
    import tkinter as tk
    from tkinter import ttk
    import httpx
    root=tk.Tk()
    root.title('OpenDesign API Key')
    root.geometry('560x225')
    root.attributes('-topmost', True)
    frame=ttk.Frame(root,padding=16)
    frame.pack(fill='both',expand=True)
    ttk.Label(frame,text='请粘贴 OpenDesign Router 完整 API Key（Ctrl+V）').pack(anchor='w')
    ttk.Label(frame,text='仅向 amr-link.open-design.ai 验证，成功后保存到 Windows 凭据管理器。').pack(anchor='w')
    v=tk.StringVar()
    entry=ttk.Entry(frame,textvariable=v,show='*',width=70)
    entry.pack(fill='x',pady=10)
    label=ttk.Label(frame,text='等待输入')
    label.pack(anchor='w')
    v.trace_add('write',lambda *_: label.config(text=f'已输入 {len(v.get().strip())} 个字符'))
    def submit(*_):
        s=v.get().strip()
        if len(s)<16 or not s.isascii() or not s.isprintable() or ' ' in s:
            label.config(text='请检查长度和格式，只粘贴密钥本身。')
            return
        label.config(text='正在验证…')
        root.update_idletasks()
        try:
            r=httpx.post('https://amr-link.open-design.ai/v1/chat/completions',headers={'Authorization':'Bearer '+s},json={},timeout=10)
            if r.status_code not in (400,422,200):
                label.config(text=f'接口返回 {r.status_code}，未保存。请核对该入口的密钥。')
                return
            save('opendesign',s)
        except Exception as exc:
            label.config(text='未完成验证，请重试。'+type(exc).__name__)
            return
        v.set('')
        label.config(text='凭据已保存并回读成功。可关闭窗口，无需重启。')
        btn.config(state='disabled')
        root.after(4500,root.destroy)
    btn=ttk.Button(frame,text='验证并保存',command=submit)
    btn.pack(pady=12)
    root.bind('<Return>',submit)
    entry.focus_force()
    root.mainloop()

if __name__=='__main__':
    import sys
    if '--gui' in sys.argv:
        dialog()
        sys.exit()
    name='official' if 'official' in sys.argv else 'opendesign'
    secret=getpass.getpass(f'{name} API key (hidden, Enter to cancel): ').strip()
    if secret:
        save(name,secret)
        print('Saved and verified in Windows Credential Manager.')
    else:
        print('Cancelled. No change.')
