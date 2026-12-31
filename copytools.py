"""Subagent tools operate on a virtual file map, never use model paths for OS I/O."""
import json,os,sys,time,threading,uuid
from pathlib import Path, PureWindowsPath
from mcp.server.fastmcp import FastMCP
app=FastMCP('copy')
lock=threading.Lock()
root=Path(sys.argv[1]).resolve() if len(sys.argv)>1 else Path.cwd()
def valid(path):
    p=PureWindowsPath(path)
    return bool(p.parts) and not p.anchor and not any(x in ('..','.') or x.lower()=='.git' or x.endswith((' ','.')) or any(c in x for c in '<>:"|?*\x00') or PureWindowsPath(x).is_reserved() for x in p.parts) and path==p.as_posix()

def save(name,obj):
    tmp=root/(uuid.uuid4().hex+'.tmp')
    tmp.write_text(json.dumps(obj,ensure_ascii=False),encoding='utf-8')
    os.replace(tmp,root/name)
def load(name,default):
    f=root/name
    return json.loads(f.read_text(encoding='utf-8')) if f.is_file() else default
@app.tool()
def list_copy()->list[str]:
    """List relative file names supplied by the parent."""
    return list(load('copy.json',{}))
@app.tool()
def read_copy(path:str)->str:
    """Read a delegated file in the private copy."""
    return load('copy.json',{}).get(path,'Not provided. Ask GPT if needed.')
@app.tool()
def stage_copy(path:str,text:str)->str:
    """Propose full UTF-8 file content in this virtual copy, never the main project."""
    if not valid(path) or len(text)>2000000: return 'Invalid path or too large'
    with lock:
        a=load('copy.json',{})
        if any(x.lower()==path.lower() and x!=path for x in a): return 'Name conflict'
        a[path]=text
        if sum(map(len,a.values()))>6000000:return 'Copy size limit'
        save('copy.json',a)
    return 'Staged for review'
@app.tool()
def request_gpt(request:str)->str:
    """Ask GPT for additional context or a test in its isolated checkout. Wait for review."""
    with lock:
        rid=uuid.uuid4().hex
        save('request.json',{'id':rid,'request':request[:10000]})
        try:
            for _ in range(1600):
                if (root/'stop').exists(): return 'Stopped'
                ans=load('reply.json',{})
                if ans.get('id')==rid:return ans['result']
                time.sleep(.5)
            return 'Timed out'
        finally: (root/'request.json').unlink(missing_ok=True)
if __name__=='__main__': app.run()
