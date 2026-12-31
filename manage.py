import sys,os,json,tomllib,shutil,uuid,hashlib,subprocess
from pathlib import Path
from server import DATA,init,db,cancel,ds_health
from worker import ROOT,cli
HOME=Path.home()/'.codex'
START='# >>> codex-ds-managed v1'
END='# <<< codex-ds-managed v1'

def parts():
    cfg='''[mcp_servers.ds_orchestrator]
command = %s
args = %s
env_vars = ["APPDATA", "LOCALAPPDATA", "USERPROFILE", "SystemRoot", "TEMP", "TMP"]
startup_timeout_sec = 30
tool_timeout_sec = 60
enabled = true
'''%(json.dumps(sys.executable),json.dumps(['-I',str(ROOT/'entry.py')]))
    return {'config.toml':cfg,'AGENTS.md':(ROOT/'rules.md').read_text(encoding='utf8')}

def atomic(path,b):
    tmp=path.with_name(path.name+'.'+uuid.uuid4().hex+'.tmp')
    tmp.write_bytes(b)
    os.replace(tmp,path)

def deploy(home,store,remove=False):
    home.mkdir(parents=True,exist_ok=True)
    original={}
    revised={}
    manifest=store/'install.json'
    saved=json.loads(manifest.read_text(encoding='utf8')) if manifest.exists() else {}
    for name,section in parts().items():
        f=home/name
        if f.is_symlink():raise ValueError('Refusing linked config')
        raw=f.read_bytes() if f.exists() else b''
        original[name]=raw
        text=raw.decode('utf-8')
        if name=='config.toml':tomllib.loads(text.lstrip('\ufeff'))
        if START in text or END in text:
            if text.count(START)!=1 or text.count(END)!=1:raise ValueError('Ambiguous markers')
            a,b=text.index(START),text.index(END)+len(END)
            block=text[a:b]
            # Codex can insert unrelated tables before our trailing comment.
            # Only detach those tables when our exact original prefix is intact.
            expected=START+'\n'+section.strip()+'\n'
            if (name=='config.toml' and block.startswith(expected)
                    and block[len(expected):-len(END)].lstrip().startswith('[')
                    and hashlib.sha256((expected+END).encode()).hexdigest()==saved.get(name,{}).get('hash')):
                if not remove:continue
                extra=block[len(expected):-len(END)]
                block=expected+END
                text=text[:a]+block+'\n'+extra+text[b:]
                b=a+len(block)
            if hashlib.sha256(block.encode()).hexdigest()!=saved.get(name,{}).get('hash'):raise ValueError('Managed block changed: '+name)
            if not remove:
                new=START+'\n'+section.strip()+'\n'+END
                if new==block:continue
                text=text[:a]+new+text[b:]
                saved[name]['hash']=hashlib.sha256(new.encode()).hexdigest()
                if name=='config.toml':tomllib.loads(text.lstrip('\ufeff'))
                revised[name]=text.encode()
                continue
            prefix=saved[name].get('prefix','')
            if text[:a].endswith(prefix):a-=len(prefix)
            if text[b:].startswith('\n'):b+=1
            text=text[:a]+text[b:]
        elif remove:continue
        else:
            if name=='config.toml' and 'ds_orchestrator' in tomllib.loads(text.lstrip('\ufeff')).get('mcp_servers',{}):raise ValueError('Conflicting server')
            prefix='' if not text or text.endswith('\n') else '\n'
            block=START+'\n'+section.strip()+'\n'+END
            saved[name]=dict(hash=hashlib.sha256(block.encode()).hexdigest(),prefix=prefix)
            text+=prefix+block+'\n'
        if name=='config.toml':tomllib.loads(text.lstrip('\ufeff'))
        revised[name]=text.encode()
    if not revised:return
    backup=store/'backups'/uuid.uuid4().hex
    backup.mkdir(parents=True)
    for name in revised:(backup/name).write_bytes(original[name])
    done=[]
    try:
        for name,data in revised.items():
            f=home/name
            if (f.read_bytes() if f.exists() else b'')!=original[name]:raise ValueError('Concurrent edit')
            atomic(f,data)
            done.append(name)
        atomic(manifest,json.dumps({} if remove else saved).encode())
    except Exception:
        for name in done:
            if (home/name).read_bytes()==revised[name]:atomic(home/name,original[name])
        raise
    print('Backup:',backup)

def switch(enabled):
    init()
    with db() as c:
        if enabled:c.execute("DELETE FROM disabled WHERE scope='all'")
        else:
            c.execute("INSERT OR IGNORE INTO disabled VALUES('all')")
            for x in c.execute("SELECT id FROM tasks WHERE state IN ('queued','running')").fetchall():cancel(c,x[0])

if __name__=='__main__':
    action=sys.argv[1] if len(sys.argv)>1 else 'status'
    if action=='install':
        if not ds_health()['credentials']['opendesign']:raise SystemExit('OpenDesign key required')
        if not Path(cli()).is_file():raise SystemExit('Missing CLI')
        if (HOME/'AGENTS.override.md').exists():raise SystemExit('Global AGENTS override in use')
        deploy(HOME,DATA)
        switch(True)
    elif action=='uninstall':
        switch(False)
        deploy(HOME,DATA,True)
    elif action in ('enable','disable'):switch(action=='enable')
    elif action!='status':raise SystemExit('install | status | enable | disable | uninstall')
    print(ds_health())
    print('Registered:',all((HOME/n).exists() and START in (HOME/n).read_text(encoding='utf8') for n in parts()))
    if (DATA/'desktop-start.txt').is_file():print('Last desktop MCP start:',(DATA/'desktop-start.txt').read_text())
    if (DATA/'tasks.db').exists():
        with db() as c:
            print('Disabled globally:',bool(c.execute("SELECT 1 FROM disabled WHERE scope='all'").fetchone()))
            print('Task counts:',[tuple(x) for x in c.execute("SELECT state,count(*) FROM tasks GROUP BY state")])
