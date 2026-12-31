"""Per-run Responses transport. Never dispatch model tools here."""
import httpx, json, secrets, threading, uuid, re, time
from httpx_sse import EventSource
import provider_policy as policy
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from credentials import key

ENDPOINTS={'official':'https://api.deepseek.com/responses',
           'opendesign':'https://amr-link.open-design.ai/v1/responses'}
MODELS={'official':'deepseek-flash','opendesign':'deepseek-v4.1-flash-1214'}
ALLOWED=('read_copy','stage_copy','request_gpt','list_copy')
# Maximum silence between network reads, not a limit on total generation time.
READ_TIMEOUT = 420
PROVIDER_TIMEOUT = httpx.Timeout(30, connect=12, read=READ_TIMEOUT)
def verify_flash():
    r=httpx.get('https://api-docs.deepseek.com/quick_start/pricing/',timeout=12)
    text=re.sub('<[^>]*>','',r.text)
    return r.status_code==200 and 'deepseek-flash as the model name. It is now served by DeepSeek-V4.1-Flash-1214,' in text
def allowed(name):
    return name=='update_plan' or any(name in (n,'mcp__copy__'+n) for n in ALLOWED)

def chat(body,history):
    messages=[dict(role='system',content=body.get('instructions') or 'Follow the task.')]
    for x in body['input']:
        t=x.get('type','message')
        if t=='message':
            c=x['content']
            if isinstance(c,list): c='\n'.join(a['text'] for a in c if 'text' in a)
            messages.append(dict(role='system' if x['role']=='developer' else x['role'],content=c))
        elif t=='function_call':
            cid=x['call_id']
            f=dict(id=cid,type='function',function=dict(name=x['name'],arguments=x['arguments']))
            if messages[-1].get('tool_calls'): messages[-1]['tool_calls'].append(f)
            else: messages.append(dict(role='assistant',content='',tool_calls=[f],reasoning_content=history.get(cid,'')))
        elif t=='function_call_output':
            c=x['output']
            messages.append(dict(role='tool',tool_call_id=x['call_id'],content=c if isinstance(c,str) else json.dumps(c)))
    tools=[dict(type='function',function={k:x[k] for k in ('name','parameters','description') if k in x}) for x in body['tools']]
    return dict(model=body['model'],messages=messages,reasoning_effort='max',thinking={'type':'enabled'},**({'tools':tools} if tools else {}))

def convert(res,history):
    m=res['choices'][0]['message']
    out=[]
    for f in m.get('tool_calls') or []:
        history[f['id']]=m.get('reasoning_content','')
        out.append(dict(id='fc_'+uuid.uuid4().hex,type='function_call',call_id=f['id'],**f['function']))
    if m.get('content') and not out: out.append(message(m['content']))
    if not out: raise ValueError('empty')
    return out

def message(s):
    return dict(id='msg_'+uuid.uuid4().hex,type='message',role='assistant',content=[dict(type='output_text',text=s,annotations=[])])

def events(items,usage):
    resp=dict(id='resp_'+uuid.uuid4().hex,object='response',output=[],status='in_progress')
    yield dict(type='response.created',response=resp.copy())
    for i,item in enumerate(items):
        item['status']='completed'
        yield dict(type='response.output_item.added',output_index=i,item={**item,'status':'in_progress',**({'content':[]} if item['type']=='message' else {})})
        if item['type']=='message':
            for j,c in enumerate(item.get('content') or []):
                if c.get('type')=='output_text':
                    yield dict(type='response.output_text.delta',output_index=i,content_index=j,item_id=item['id'],delta=c['text'])
        yield dict(type='response.output_item.done',output_index=i,item=item)
    resp.update(output=items,status='completed',usage=usage)
    yield dict(type='response.completed',response=resp)

class Bridge:
    def __init__(self,provider,report,check,simulate=False):
        self.provider=provider
        self.report=report
        self.check=check
        self.simulate=simulate
        self.token=secrets.token_urlsafe(32)
        self.history={}
        self.compat=False
        self.error=''
        self.rounds=0
        self.usage=[]
        self.last_heartbeat=0
        self.heartbeat=None
        obj=self
        class Handler(BaseHTTPRequestHandler):
            def log_message(self,*a): pass
            def do_POST(self):
                if self.path!='/'+obj.token+'/responses' or self.headers.get('Authorization')!='Bearer '+obj.token:
                    return self.send_error(403)
                try:
                    n=int(self.headers['Content-Length'])
                    if not 0<n<=24000000: raise ValueError('size')
                    data=json.loads(self.rfile.read(n))
                    def keep_alive():
                        if not getattr(self,'started',False):
                            self.send_response(200)
                            self.send_header('Content-Type','text/event-stream')
                            self.end_headers()
                            self.started=True
                        self.wfile.write(b': keepalive\n\n')
                    obj.heartbeat=keep_alive
                    result=obj.handle(data)
                    if not getattr(self,'started',False):
                        keep_alive()
                    for e in result:
                        self.wfile.write(('data: '+json.dumps(e)+'\n\n').encode())
                    self.wfile.write(b'data: [DONE]\n\n')
                except Exception as e:
                    obj.error=obj.error or ('network' if isinstance(e,httpx.HTTPError) else type(e).__name__)
                    obj.report(dict(error=obj.error))
                    if not getattr(self,'started',False):
                        self.send_error(400,'DS request unavailable')
                finally:
                    obj.heartbeat=None
        self.srv=ThreadingHTTPServer(('127.0.0.1',0),Handler)
        self.url='http://127.0.0.1:%s/%s'%(self.srv.server_port,self.token)
    def __enter__(self):
        threading.Thread(target=self.srv.serve_forever,daemon=True).start()
        return self
    def __exit__(self,*a):
        self.srv.shutdown()
        self.srv.server_close()
    def fail(self,reason):
        self.error=reason
        raise ValueError(reason)
    def receive(self,r,metrics):
        if 'text/event-stream' not in r.headers.get('content-type','').lower():
            r.read()
            return r.json()
        metrics['stream']=True
        completed={}
        last=0
        for event in EventSource(r).iter_sse():
            self.check()
            now=time.monotonic()
            if self.heartbeat and now-self.last_heartbeat>=12:
                self.heartbeat()
                self.last_heartbeat=now
            if not event.data:continue
            if event.data.strip()=='[DONE]':
                metrics['premature_done']=True
                break
            frame=event.json()
            kind=frame.get('type',event.event)
            if isinstance(kind,str) and re.fullmatch(r'response\.[a-z_.]{1,64}',kind):
                metrics['last_event']=kind
            metrics['chunks']+=1
            if now-last>=30:
                self.report(dict(stream_chunks=metrics['chunks'],request=self.rounds))
                last=now
            if kind in ('error','response.failed','response.incomplete'):
                self.fail(policy.classify(200,frame.get('response',frame)) or 'upstream-incomplete')
            if kind=='response.output_item.done':
                completed[frame.get('output_index',len(completed))]=frame['item']
            if kind=='response.completed':
                result=frame['response']
                if not result.get('output') and completed:
                    result['output']=[completed[i] for i in sorted(completed)]
                return result
        self.fail('stream-truncated')
    def handle(self,b):
        self.check()
        p=self.provider
        if self.error: self.fail(self.error)
        if b.get('reasoning',{}).get('effort')!='max': self.fail('missing-max')
        b['model']=MODELS[p]
        group=next((a for a in b['tools'] if a.get('name')=='mcp__copy' and a['type']=='namespace'),None)
        if group:
            b['tools']=group['tools']
            for entry in b['input']:
                if entry.get('namespace')=='mcp__copy': entry.pop('namespace')
        names=[a.get('name',a['type']) for a in b.get('tools',[])]
        b['tools']=[a for a in b.get('tools',[]) if a['type']=='function' and allowed(a['name'])]
        self.rounds+=1
        self.report(dict(round=self.rounds,model=b['model'],effort='max',tools=[t['name'] for t in b['tools']],available=names[:15]))
        if self.simulate:
            if self.rounds==1 and 'list_copy' in names:
                return list(events([dict(id='fc_test',call_id='test',type='function_call',namespace='mcp__copy',name='list_copy',arguments='{}')],None))
            return list(events([message('DS_OK')],None))
        if p=='official' and not policy.enabled():self.fail('official-disabled')
        secret=key(p)
        if not secret: self.fail('missing-key')
        if self.rounds==1 and p=='official' and not verify_flash(): self.fail('version-unconfirmed')
        url=ENDPOINTS[p]
        for attempt in range(2):
            self.check()
            payload=chat(b,self.history) if self.compat else {**b,'stream':True,'store':False}
            if self.compat: url=ENDPOINTS[p].replace('/responses','/chat/completions')
            if p=='official' and not policy.enabled():self.fail('official-disabled')
            metrics=dict(request=self.rounds,stream=False,chunks=0)
            started=time.monotonic()
            try:
                with httpx.stream('POST',url,json=payload,headers={'Authorization':'Bearer '+secret},timeout=PROVIDER_TIMEOUT) as r:
                    metrics['http']=r.status_code
                    if r.status_code!=200:
                        r.read()
                        try: error=r.json()
                        except ValueError: error={}
                        signal=policy.classify(r.status_code,error)
                        if signal:self.fail(signal)
                        if not self.compat and p=='opendesign' and r.status_code in (400,404,405,422,501):
                            self.compat=True
                            continue
                        self.fail('http-'+str(r.status_code))
                    d=self.receive(r,metrics)
                    if d.get('error') or d.get('status') in ('failed','incomplete','cancelled'):
                        self.fail(policy.classify(200,d) or 'upstream-incomplete')
            except httpx.HTTPError as exc:
                metrics['exception']=type(exc).__name__
                if isinstance(exc,httpx.ReadTimeout):self.fail('provider-read-timeout')
                if isinstance(exc,(httpx.ConnectTimeout,httpx.ConnectError)):self.fail('connect-failed')
                self.fail('network')
            finally:
                self.report(dict(metrics,seconds=round(time.monotonic()-started,2)))
            if self.compat and (d.get('choices') or [{}])[0].get('finish_reason') not in (None,'stop','tool_calls','function_call'):
                self.fail('upstream-incomplete')
            actual=d.get('model','')
            self.report(dict(returned=actual[:80],protocol='chat' if self.compat else 'responses'))
            if actual.lower() not in (MODELS[p],'deepseek-v4.1-flash-1214'): self.fail('model-mismatch')
            out=convert(d,self.history) if self.compat else d['output']
            if not out: self.fail('empty')
            for item in out:
                if item['type']=='function_call' and allowed(item['name']) and item['name'] in [t['name'] for t in b['tools']]:
                    item.pop('namespace',None)
                    if group: item['namespace']='mcp__copy'
                    continue
                if item['type'] not in ('message','reasoning'): self.fail('restricted-tool')
            u=d.get('usage') or {}
            if u:
                self.usage.append([u.get('input_tokens',u.get('prompt_tokens')),u.get('output_tokens',u.get('completion_tokens'))])
            self.check()
            return list(events(out,None if self.compat else u))
        self.fail('protocol')
