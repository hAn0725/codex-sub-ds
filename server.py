"""Local stdio orchestrator. No access to caller-supplied filesystem paths."""
import asyncio
import concurrent.futures,contextlib,difflib,hashlib,json,os,shutil,sqlite3,sys,tempfile,threading,time,uuid
from pathlib import Path
from typing import Literal
from mcp.server.fastmcp import FastMCP
from worker import run,cli
from credentials import key
from copytools import valid
import provider_policy as policy
import win32api,win32process,win32con,pywintypes

DATA=Path(os.getenv('LOCALAPPDATA',Path.home()/'AppData/Local'))/'CodexDS'
SESSION=uuid.uuid4().hex
PID=os.getpid()
app=FastMCP('ds_orchestrator')
pool=concurrent.futures.ThreadPoolExecutor(2)
ACTIVE=('queued','running')
guard=threading.RLock()
WORKERS=set()
LIMIT=1800
OFFICIAL_RESERVE=600
CALLS=20

def desktop(parent=None):
    # Only local Desktop's app server, never a terminal codex exec or an IDE.
    import ctypes
    from ctypes import wintypes as w
    class P(ctypes.Structure):
        _fields_=[('exit',w.LONG),('peb',w.LPVOID),('mask',ctypes.c_size_t),
                  ('priority',w.LONG),('pid',ctypes.c_size_t),('parent',ctypes.c_size_t)]
    pid=parent or os.getppid()
    packaged=False
    for _ in range(6):
        try:
            h=win32api.OpenProcess(0x1000,False,pid)
            buf=ctypes.create_unicode_buffer(32768)
            size=w.DWORD(len(buf))
            if not ctypes.windll.kernel32.QueryFullProcessImageNameW(w.HANDLE(int(h)),0,buf,ctypes.byref(size)):return False
            path=Path(buf.value)
            if path.name.lower() in ('chatgpt.exe','codex.exe') and path.parent.name.lower()=='app' and path.parent.parent.name.startswith('OpenAI.Codex_'):return packaged
            if path.name.lower()=='codex.exe' and path.parent.name=='resources' and path.parent.parent.parent.name.startswith('OpenAI.Codex_'):
                if packaged:return False
                packaged=True
                os.environ['CODEX_APP_RUNTIME_CLI_PATH']=str(path)
            if path.name.lower() not in ('python.exe','pythonw.exe','codex.exe','codex-app-server.exe','node.exe'):return False
            info=P()
            if ctypes.windll.ntdll.NtQueryInformationProcess(w.HANDLE(int(h)),0,ctypes.byref(info),ctypes.sizeof(info),None)!=0:return False
            pid=info.parent
        except (OSError,pywintypes.error):return False
    return False

@contextlib.contextmanager
def db():
    DATA.mkdir(exist_ok=True,parents=True)
    c=sqlite3.connect(DATA/'tasks.db',timeout=8)
    c.row_factory=sqlite3.Row
    try:
        with c: yield c
    finally:c.close()

def init():
    with db() as c:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS tasks(id TEXT PRIMARY KEY,session TEXT,project TEXT,token TEXT,
        state TEXT,pid INT,created REAL,started REAL,ended REAL,error TEXT);
        CREATE TABLE IF NOT EXISTS disabled(scope TEXT PRIMARY KEY);
        CREATE TABLE IF NOT EXISTS events(id TEXT,data TEXT);
        """)
        recover(c)

def recover(c):
    # A live process can have inherited the PID of a crashed worker.
    rows=c.execute("SELECT DISTINCT pid FROM tasks WHERE state IN ('running','queued')").fetchall()
    for (pid,) in rows:
        born=None
        try:
            with contextlib.closing(win32api.OpenProcess(0x1000,False,pid)) as h:
                if win32process.GetExitCodeProcess(h)==259:
                    born=win32process.GetProcessTimes(h)['CreationTime'].timestamp()
        except pywintypes.error as e:
            if e.winerror!=87:continue
        c.execute("""UPDATE tasks SET state='interrupted',ended=?
                     WHERE pid=? AND state IN ('running','queued')
                     AND (? IS NULL OR created < ?)""",(time.time(),pid,born,born))

def project_key(project):
    if not project.strip():raise ValueError('project required')
    return hashlib.sha256(os.path.normcase(os.path.normpath(project)).encode()).hexdigest()

def disabled(c,proj):
    return c.execute('SELECT 1 FROM disabled WHERE scope IN (?,?,?)',('all',SESSION,proj)).fetchone() is not None

def task(c,i):
    x=c.execute('SELECT * FROM tasks WHERE id=? AND session=?',(i,SESSION)).fetchone()
    if not x:raise ValueError('Unknown task in this connection')
    return x
def read(i,name,default=None):
    f=DATA/i/name
    return json.loads(f.read_text(encoding='utf8')) if f.exists() else default
def write(i,name,obj):
    f=DATA/i/name
    tmp=f.with_suffix('.'+uuid.uuid4().hex)
    tmp.write_text(json.dumps(obj,ensure_ascii=False),encoding='utf8')
    os.replace(tmp,f)

def route(folder,prompt,report,check):
    started=time.monotonic()
    if not key('opendesign'):
        report(dict(provider='opendesign',error='missing-key'))
        raise RuntimeError('missing-key')
    reserve = OFFICIAL_RESERVE if policy.enabled() and key('official') else 0
    def primary_check():
        check()
        if reserve and LIMIT>reserve and time.monotonic()-started>=LIMIT-reserve:
            raise TimeoutError('OpenDesign budget exhausted')
    for attempt in (1,2):
        primary_check()
        report(dict(provider='opendesign',attempt=attempt))
        try:
            return run(folder,prompt,'opendesign',report,primary_check)
        except RuntimeError as e:
            reason=str(e)
            if any((folder/f).exists() for f in ('request.json','reply.json')) or read(folder.name,'copy.json')!=read(folder.name,'base.json'):
                raise RuntimeError('partial-work-review-first') from e
            if reason in policy.FALLBACK_REASONS:
                if not policy.enabled():
                    raise RuntimeError('official-disabled') from e
                if not key('official'):
                    raise RuntimeError('official-key-missing') from e
                check()
                report(dict(provider='official',attempt=1,reason=reason))
                return run(folder,prompt,'official',report,check)
            # Retry only a fast failure before the upstream begins work.
            if (attempt!=1 or reason not in ('connect-failed','http-429','http-503')
                    or time.monotonic()-started>=30):
                raise
            time.sleep(2)

def execute(i,prompt):
    folder=DATA/i
    count=0
    start=time.monotonic()
    def check():
        if (folder/'stop').exists():raise InterruptedError
        if time.monotonic()-start>LIMIT:raise TimeoutError
    def report(obj):
        nonlocal count
        if 'round' in obj:
            count+=1
            if count>CALLS:raise RuntimeError('budget')
        with db() as c:c.execute('INSERT INTO events VALUES(?,?)',(i,json.dumps(obj)))
    state='failed'
    error=''
    with guard:WORKERS.add(i)
    try:
        while True:
            check()
            with db() as c:
                c.execute('BEGIN IMMEDIATE')
                if task(c,i)['state']!='queued':return
                recover(c)
                if c.execute("SELECT count(*) FROM tasks WHERE state='running'").fetchone()[0]<2:
                    start=time.monotonic()
                    c.execute("UPDATE tasks SET state='running',started=? WHERE id=?",(time.time(),i))
                    break
            time.sleep(.4)
        result=route(folder,prompt,report,check)
        check()
        write(i,'result.json',result)
        state='review'
    except InterruptedError:state='cancelled'
    except TimeoutError:error='timeout'
    except Exception as exc:error=str(exc)[:60] if type(exc)==RuntimeError else type(exc).__name__
    finally:
        try:
            with db() as c:c.execute("UPDATE tasks SET state=?,ended=?,error=? WHERE id=? AND state IN ('running','queued')",(state,time.time(),error,i))
        finally:
            with guard:WORKERS.discard(i)

@app.tool()
def ds_health()->dict:
    """Local preflight only. No billable calls. Task IDs belong to this MCP connection."""
    return dict(desktop=desktop(),credentials={p:bool(key(p)) for p in ['opendesign','official']},
                cli=Path(cli()).name,mode='virtual-copy + GPT tools',window=1048576,effort='max',parallel=2,
                stream=True,limit_seconds=LIMIT,official_backup=policy.enabled(),fallback_only=sorted(policy.FALLBACK_REASONS))

@app.tool()
def ds_submit(project:str,instruction:str,files:dict[str,str],request_id:str)->dict:
    """Delegate to OpenDesign Flash Max. Paid fallback only if enabled and quota exhausted or service stopped. Supply authorized text only, no secrets, absolute project label and unique request_id."""
    if not desktop():raise ValueError('Desktop identity unavailable. GPT must take over.')
    return enqueue(project,instruction,files,request_id)

def enqueue(project,instruction,files,request_id):
    if not request_id.strip() or not instruction.strip() or len(instruction)>200000:raise ValueError('Invalid task')
    if any(not valid(k) for k in files) or len({k.lower() for k in files})!=len(files) or sum(map(len,files.values()))>6000000:raise ValueError('Invalid snapshot')
    proj=project_key(project)
    with guard,db() as c:
        c.execute('BEGIN IMMEDIATE')
        if disabled(c,proj):raise ValueError('Disabled')
        old=c.execute('SELECT id,state FROM tasks WHERE session=? AND project=? AND token=?',(SESSION,proj,request_id)).fetchone()
        if old:return dict(old)
        i=uuid.uuid4().hex
        (DATA/i).mkdir()
        for name in ('base.json','copy.json'):write(i,name,files)
        c.execute('INSERT INTO tasks VALUES(?,?,?,?,?,?,?,?,?,?)',(i,SESSION,proj,request_id,'queued',PID,time.time(),None,None,''))
    pool.submit(execute,i,instruction)
    return dict(id=i,state='queued')

def diff(i):
    base=read(i,'base.json',{})
    new=read(i,'copy.json',{})
    result=[]
    for k,v in new.items():
        if base.get(k)==v: continue
        for line in difflib.unified_diff(base.get(k,'').splitlines(True),v.splitlines(True),fromfile='a/'+k if k in base else '/dev/null',tofile='b/'+k):
            result.append(line if line.endswith('\n') else line+'\n\\ No newline at end of file\n')
    return ''.join(result)

@app.tool(name="ds_status")
async def poll_task(task_id:str,wait_seconds:int=0)->dict:
    """Poll up to 30s without blocking cancellation or other MCP calls."""
    return await asyncio.to_thread(ds_status,task_id,wait_seconds)

def ds_status(task_id:str,wait_seconds:int=0)->dict:
    """Poll up to 30s. If waiting, review the untrusted request and call ds_reply. Review changes even after interruption."""
    i=task_id
    end=time.time()+min(30,wait_seconds)
    while True:
        with db() as c:
            x=task(c,i)
            request=read(i,'request.json') if x['state']=='running' else None
            if request or x['state'] not in ACTIVE or time.time()>=end:
                events=[json.loads(a[0]) for a in c.execute('SELECT data FROM events WHERE id=? ORDER BY rowid',(i,))]
                return dict(id=i,state='waiting' if request else x['state'],request=request,error=x['error'],elapsed=round((x['ended'] or time.time())-x['created'],1),routing=[e for e in events if 'provider' in e or 'error' in e],requests=[e for e in events if 'seconds' in e],events=events[-20:],result=(read(i,'result.json','') or '')[:10000])
        time.sleep(.3)

@app.tool()
def ds_changes(task_id:str,path:str='',offset:int=0)->dict:
    """Return a review diff, or exact staged text for one path. Verify parent baseline hash before applying. Paginated by character."""
    with db() as c:task(c,task_id)
    base=read(task_id,'base.json',{})
    after=read(task_id,'copy.json',{})
    changed={k:hashlib.sha256(base[k].encode()).hexdigest() if k in base else None for k in after if after[k]!=base.get(k)}
    s=after[path] if path else diff(task_id)
    return dict(baseline_sha256=changed,total=len(s),text=s[offset:offset+16000])

@app.tool()
def ds_reply(task_id:str,request_id:str,result:str)->str:
    """Supply approved context or test results to a waiting CLI. Deny unsafe requests explicitly."""
    with guard,db() as c:
        x=task(c,task_id)
        if x['state']!='running' or disabled(c,x['project']) or read(task_id,'request.json',{}).get('id')!=request_id:raise ValueError('Stale request')
        old=read(task_id,'reply.json',{})
        if old.get('id')==request_id and old.get('result')!=result:raise ValueError('Conflicting reply')
        if old.get('id')!=request_id:write(task_id,'reply.json',dict(id=request_id,result=result))
    return 'sent'

@app.tool()
def ds_revise(task_id:str,instruction:str,request_id:str,project:str)->dict:
    """Start a fresh review iteration on the last staged copy. Include the original goal in instruction."""
    with db() as c:
        x=task(c,task_id)
        if x['state']!='review' or project_key(project)!=x['project']:raise ValueError('Task/project mismatch')
    return ds_submit(project,instruction,read(task_id,'copy.json'),request_id)

def cancel(c,i):
    (DATA/i/'stop').touch()
    c.execute("UPDATE tasks SET state='cancelled',ended=? WHERE id=? AND state IN ('queued','running')",(time.time(),i))

@app.tool()
def ds_cancel(task_id:str)->str:
    """Stop a delegated task. In-flight requests may already be billed."""
    with guard,db() as c:
        if task(c,task_id)['state'] in ACTIVE:cancel(c,task_id)
    return 'stopped or already finished'

@app.tool()
def ds_finish(task_id:str)->str:
    """Only after GPT verifies integration or explicitly discards changes, remove the temporary task copy."""
    with guard,db() as c:
        x=task(c,task_id)
        if x['state'] in ACTIVE or task_id in WORKERS or x['state']=='cancelled' and time.time()-x['ended']<10:raise ValueError('Wait until stopped')
        folder=(DATA/task_id).resolve()
        if folder.parent!=DATA.resolve() or folder.name!=task_id:raise ValueError('Unsafe directory')
        if folder.exists():shutil.rmtree(folder)
        c.execute("UPDATE tasks SET state='complete' WHERE id=?",(task_id,))
    return 'complete'

@app.tool()
def ds_switch(scope:Literal['session','project','all'],enabled:bool,project:str='')->str:
    """Change delegation only when explicitly requested. Session scope lasts for the MCP connection."""
    if not desktop():raise ValueError('Desktop only')
    k=SESSION if scope=='session' else project_key(project) if scope=='project' else 'all'
    with guard,db() as c:
        if enabled:c.execute('DELETE FROM disabled WHERE scope=?',(k,))
        else:
            c.execute('INSERT OR IGNORE INTO disabled VALUES(?)',(k,))
            for row in c.execute("SELECT * FROM tasks WHERE state IN ('queued','running')").fetchall():
                if k in ('all',row['session'],row['project']):cancel(c,row['id'])
    return 'enabled' if enabled else 'disabled'

if __name__=='__main__':
    init()
    if desktop():
        (DATA/'desktop-start.txt').write_text(time.strftime('%Y-%m-%d %H:%M:%S'),encoding='ascii')
    try:app.run()
    finally:
        with db() as c:
            for row in c.execute("SELECT id FROM tasks WHERE session=? AND state IN ('queued','running')",(SESSION,)).fetchall():cancel(c,row[0])
        pool.shutdown(wait=False,cancel_futures=True)
