"""Start official CLI with an isolated clone of just the installed MCP section.
A local deterministic Responses fixture requests only ds_health; no GPT or DS API calls.
"""
from pathlib import Path
import json,os,sys,tempfile,subprocess
from manage import START,END,HOME
from bridge import Bridge,events,message
from worker import cli
class Fixture(Bridge):
    seen=False
    def handle(self,b):
        names=[t.get('name','') for t in b.get('tools',[])]
        group=next((a for a in b['tools'] if 'ds_orchestrator' in a.get('name','') and a['type']=='namespace'),None)
        if not self.seen:
            if group:
                print('CLI MCP tools:',[a['name'] for a in group['tools']])
                tool=dict(namespace=group['name'],name='ds_health')
            else:
                print('CLI tools:',names)
                tool=dict(name=next(x for x in names if x.endswith('ds_health')))
            self.seen=True
            return list(events([dict(id='fc_health',call_id='health',type='function_call',arguments='{}',**tool)],None))
        return list(events([message('done')],None))
with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td, Fixture('official',print,lambda:None,True) as fx:
    snippet=(HOME/'config.toml').read_text(encoding='utf8').split(START)[1].split(END)[0]
    raw=f'''model_provider="fixture"
model="gpt-5.4"
[model_providers.fixture]
name="fixture"
base_url="{fx.url}"
env_key="DS_LOCAL"
wire_api="responses"
request_max_retries=0
stream_max_retries=0
'''+snippet+'\ntools.ds_health.approval_mode="approve"\n'
    (Path(td)/'config.toml').write_text(raw,encoding='utf8')
    env={k:v for k,v in os.environ.items() if not k.startswith(('CODEX','DEEPSEEK','OPENAI','OPENDESIGN'))}
    env.update(CODEX_HOME=td,DS_LOCAL=fx.token)
    r=subprocess.run([cli(),'exec','-s','read-only','--ephemeral','--skip-git-repo-check','--json','-'],input=b'Local health test',env=env,cwd=td,capture_output=True,timeout=60)
    calls=[json.loads(line)['item'] for line in r.stdout.splitlines() if b'item.completed' in line and b'mcp_tool_call' in line]
    print(str(calls)[:900])
    if not calls:print(r.stderr.decode(errors='replace').replace(fx.token,'***')[:500])
    assert calls and calls[0]['status']=='completed' and 'false' in str(calls[0]['result']).lower()
