import os,sys,json,tempfile,subprocess,time,threading,shutil
from pathlib import Path
from bridge import Bridge, MODELS, READ_TIMEOUT
ROOT=Path(__file__).resolve().parent
def cli():
    path=os.getenv('CODEX_APP_RUNTIME_CLI_PATH')
    if path and Path(path).is_file(): return path
    if (ROOT/'cli.path').is_file():
        path=(ROOT/'cli.path').read_text(encoding='utf-8-sig').strip()
        if Path(path).is_file(): return path
    found=next((Path(os.environ['APPDATA'])/'npm/node_modules/@openai/codex').rglob('codex.exe'),None)
    if found:return str(found)
    raise FileNotFoundError('Install the official Codex CLI or put the full path to codex.exe in cli.path.')

def catalog(model):
    return {'models':[dict(slug=model,display_name=model,description='DeepSeek V4.1 Flash 1214',
        default_reasoning_level='max',supported_reasoning_levels=[dict(effort=x,description=x) for x in ['low','high','max']],
        shell_type='disabled',visibility='list',supported_in_api=True,priority=1,
        base_instructions='You are a coding subagent. Work only on delegated copy files. Use only the offered tools. Report changes, tests and limitations. Never claim actions not performed.',
        supports_reasoning_summaries=False,support_verbosity=False,default_reasoning_summary='none',
        truncation_policy=dict(mode='tokens',limit=10000),supports_parallel_tool_calls=False,
        context_window=1048576,max_context_window=1048576,effective_context_window_percent=95,
        experimental_supported_tools=[],input_modalities=['text'],prefer_websockets=False)]}

def run(folder,prompt,provider,report,check,simulate=False,debug=False):
    folder=Path(folder).resolve()
    with tempfile.TemporaryDirectory(dir=folder,ignore_cleanup_errors=True) as td, Bridge(provider,report,check,simulate) as br:
        home=Path(td)
        work=home/'work'
        work.mkdir()
        model=MODELS[provider]
        (home/'models.json').write_text(json.dumps(catalog(model)))
        conf=f'''model = "{model}"
model_provider = "ds"
model_reasoning_effort = "max"
model_context_window = 1048576
model_auto_compact_token_limit = 940000
model_catalog_json = {json.dumps(str(home/'models.json'))}
approval_policy = "never"
sandbox_mode = "read-only"
web_search = "disabled"
[features]
shell_tool = false
[agents]
enabled = false
[model_providers.ds]
name = "DS"
base_url = "{br.url}"
env_key = "DS_LOCAL"
wire_api = "responses"
request_max_retries = 0
stream_max_retries = 0
stream_idle_timeout_ms = {(READ_TIMEOUT + 90) * 1000}
'''
        if (ROOT/'copytools.py').exists():
            conf+=f'''[mcp_servers.copy]
command = {json.dumps(sys.executable)}
args = {json.dumps([str(ROOT/'copytools.py'),str(folder)])}
startup_timeout_sec = 25
tool_timeout_sec = 890
tools.list_copy.approval_mode = "approve"
tools.read_copy.approval_mode = "approve"
tools.stage_copy.approval_mode = "approve"
tools.request_gpt.approval_mode = "approve"
'''
        (home/'config.toml').write_text(conf,encoding='utf-8')
        env={k:v for k,v in os.environ.items() if k.upper() in ('SYSTEMROOT','WINDIR','PATH','COMSPEC','PATHEXT','TEMP','TMP','USERPROFILE','LOCALAPPDATA','APPDATA','PROGRAMFILES','SYSTEMDRIVE','PROGRAMDATA','HOMEDRIVE','HOMEPATH','NUMBER_OF_PROCESSORS','PROCESSOR_ARCHITECTURE')}
        env.update(CODEX_HOME=td,DS_LOCAL=br.token,PYTHONUTF8='1')
        cmd=[cli(),'exec','--ephemeral','--skip-git-repo-check','--json','-s','read-only','-']
        with tempfile.TemporaryFile() as err:
            check()
            proc=subprocess.Popen(cmd,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=err,cwd=work,env=env,creationflags=subprocess.CREATE_NO_WINDOW)
            data=prompt.encode()
            try:
                while True:
                    try:
                        out=proc.communicate(data,timeout=.5)[0]
                        break
                    except subprocess.TimeoutExpired:
                        data=None
                        check()
            finally:
                if proc.poll() is None:
                    subprocess.run([str(Path(os.environ['SYSTEMROOT'])/'System32/taskkill.exe'),'/T','/F','/PID',str(proc.pid)],capture_output=True)
                    proc.wait(timeout=5)
            msgs=[]
            complete=False
            if debug:
                err.seek(0)
                print(err.read().decode(errors='replace')[:850].replace(br.token,'***'))
            for line in out.splitlines():
                try: ev=json.loads(line)
                except ValueError: continue
                item=ev.get('item',{})
                if ev.get('type')=='turn.completed':complete=True
                if debug: print(str(ev)[:280].replace(br.token,'***'))
                if ev.get('type')=='item.completed':
                    report(dict(item=item.get('type'),tool=item.get('tool'),status=item.get('status')))
                    if item.get('type')=='mcp_tool_call' and item.get('status')!='completed':
                        raise RuntimeError('tool-failed')
                    if item.get('type')=='agent_message': msgs.append(item.get('text',''))
            report(dict(usage=br.usage,exit=proc.returncode))
            if br.error or proc.returncode or not msgs or not complete: raise RuntimeError(br.error or 'cli-failed')
            return msgs[-1]

if __name__=='__main__':
    with tempfile.TemporaryDirectory(dir=ROOT,ignore_cleanup_errors=True) as t:
        deadline=time.time()+100
        def check():
            if time.time()>deadline: raise TimeoutError
        print(run(t,'Call list_copy once to inspect the delegated file list. Then reply exactly DS_OK. No other actions.', 'opendesign' if 'od' in sys.argv else 'official',print,check,'mock' in sys.argv,True))
