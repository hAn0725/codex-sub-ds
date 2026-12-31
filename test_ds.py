import unittest,tempfile,time,os,sys,asyncio,json,threading,subprocess
from pathlib import Path
from unittest.mock import patch
import server as s,manage,bridge,copytools
from mcp import ClientSession,StdioServerParameters
from mcp.client.stdio import stdio_client

class Tests(unittest.TestCase):
    def test_windows_credential_type(self):
        import credentials as creds
        def write(row,flags):
            self.assertIsInstance(row['CredentialBlob'],str)
        with patch.object(creds.win32cred,'CredWrite',write), patch.object(creds.win32cred,'CredRead') as read:
            read.return_value={'CredentialBlob':'dummy'.encode('utf-16-le')}
            creds.save('opendesign','dummy')
            self.assertEqual(creds.key('opendesign'),'dummy')
            read.return_value={'CredentialBlob':'different'}
            with self.assertRaises(RuntimeError):
                creds.save('opendesign','dummy')
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(dir=Path(__file__).parent)
        self.addCleanup(self.tmp.cleanup)
        self.p=Path(self.tmp.name)
        for name,obj in [('DATA',self.p/'data'),('desktop',lambda: True),('key',lambda x:'fake')]:
            a=patch.object(s,name,obj)
            a.start()
            self.addCleanup(a.stop)
        s.init()
    def test_config(self):
        f=self.p/'config.toml'
        f.write_bytes(b'[mcp_servers.other]\ncommand="example"')
        a=self.p/'AGENTS.md'
        a.write_bytes('原有规则'.encode())
        for _ in range(2):manage.deploy(self.p,s.DATA)
        self.assertEqual(a.read_bytes().count(manage.START.encode()),1)
        with a.open('ab') as h:h.write(b'\nAdditional guidance\n')
        manage.deploy(self.p,s.DATA,True)
        self.assertEqual(a.read_bytes(),'原有规则\nAdditional guidance\n'.encode())
        self.assertEqual(f.read_bytes(),b'[mcp_servers.other]\ncommand="example"')
    def test_deny(self):
        with patch.object(s,'desktop',lambda:False):
            with self.assertRaises(ValueError):s.ds_submit('c:/demo','task',{},'id')
        for p in ['../a','C:/x','a\\b','a/.git/config','con.txt','a:b','a/../../b']:
            self.assertFalse(copytools.valid(p),p)
    def test_conflict(self):
        with patch.object(s,'pool') as pool:
            i=s.ds_submit('p','fix',{'a':'old\n'},'1')['id']
            self.assertEqual(s.ds_submit('p','fix',{},'1')['id'],i)
            self.assertEqual(pool.submit.call_count,1)
            s.write(i,'copy.json',{'a':'new\n'})
            self.assertIn('+new',s.ds_changes(i)['text'])
            with patch.object(s,'SESSION','other'):
                with self.assertRaises(ValueError):s.ds_status(i)
            s.ds_switch('project',False,'p')
            self.assertEqual(s.ds_status(i)['state'],'cancelled')
            with self.assertRaises(ValueError):s.ds_submit('p','fix',{},'2')
    def test_retry(self):
        with patch.object(s.time,'sleep'), patch.object(s,'run',side_effect=[RuntimeError('http-429'),'success']) as m:
            self.assertEqual(s.route(self.p,'',lambda x:None,lambda:None),'success')
            self.assertEqual([x.args[2] for x in m.call_args_list],['opendesign','opendesign'])
        with patch.object(s,'run',side_effect=RuntimeError('tool-failed')) as m:
            with self.assertRaises(RuntimeError):s.route(self.p,'',lambda x:None,lambda:None)
            self.assertEqual(m.call_count,1)
    def test_concurrency_git(self):
        subprocess.run(['git','init','-q',str(self.p)],check=True)
        f=self.p/'a'
        f.write_text('uncommitted')
        peak=[]
        def job(folder,prompt,*a):
            with s.db() as c:peak.append(c.execute("select count(*) from tasks where state='running'").fetchone()[0])
            time.sleep(.4)
            s.write(folder.name,'copy.json',{'a':prompt})
            return 'review'
        with patch.object(s,'run',job):
            ids=[s.ds_submit(str(self.p),str(k),{'a':f.read_text()},str(k))['id'] for k in range(3)]
            for i in ids:self.assertEqual(s.ds_status(i,5)['state'],'review')
            self.assertEqual(max(peak),2)
            self.assertEqual(f.read_text(),'uncommitted')
            self.assertEqual([s.ds_changes(i,'a')['text'] for i in ids],['0','1','2'])
            for i in ids:s.ds_finish(i)
    def test_recover(self):
        with patch.object(s,'pool'):
            i=s.ds_submit('p','task',{},'id')['id']
            with s.db() as c:
                c.execute('UPDATE tasks SET pid=0')
                s.recover(c)
            self.assertEqual(s.ds_status(i)['state'],'interrupted')
    def test_timeout(self):
        def timeout(*args):raise TimeoutError
        with patch.object(s,'run',timeout):
            i=s.ds_submit('p','task',{},'id')['id']
            self.assertEqual(s.ds_status(i,4)['error'],'timeout')
    def test_protocol(self):
        hist={}
        out=bridge.convert({'choices':[{'message':{'tool_calls':[{'id':'x','function':{'name':'read_copy','arguments':'{}'}}],'reasoning_content':'test'}}]},hist)
        b=bridge.chat(dict(input=out+[dict(type='function_call_output',call_id='x',output='ok')],tools=[],model='m'),hist)
        self.assertEqual(b['reasoning_effort'],'max')
        self.assertEqual(b['messages'][1]['reasoning_content'],'test')
        self.assertEqual(b['messages'][2]['role'],'tool')
    def test_refuse_lower_effort(self):
        with bridge.Bridge('official',lambda x:None,lambda:None,True) as br:
            with self.assertRaisesRegex(ValueError,'missing-max'):
                br.handle({'reasoning':{'effort':'xhigh'}})
    def test_no_replay_after_change(self):
        with patch.object(s,'pool'):
            i=s.ds_submit('p','fix',{'a':'old'},'1')['id']
            s.write(i,'copy.json',{'a':'changed'})
        with patch.object(s,'run',side_effect=RuntimeError('network')) as m:
            with self.assertRaisesRegex(RuntimeError,'partial-work-review-first'):
                s.route(s.DATA/i,'',lambda x:None,lambda:None)
            self.assertEqual(m.call_count,1)
        self.assertIn('-old\n',s.diff(i))
    def test_user_cancellation(self):
        stopped=threading.Event()
        started=threading.Event()
        def wait(folder,prompt,provider,report,check):
            started.set()
            try:
                for _ in range(40):
                    check()
                    time.sleep(.05)
            finally:stopped.set()
        with patch.object(s,'run',wait):
            i=s.ds_submit('p','fix',{},'cancel')['id']
            self.assertTrue(started.wait(3))
            s.ds_cancel(i)
            self.assertTrue(stopped.wait(3))
            time.sleep(.15)
            self.assertEqual(s.ds_status(i)['state'],'cancelled')
    def test_stdio(self):
        async def check():
            params=StdioServerParameters(command=sys.executable,args=['-I',str(s.Path(__file__).parent.resolve()/'entry.py')],env={'LOCALAPPDATA':str(self.p),'APPDATA':os.environ['APPDATA'],'CODEX_APP_RUNTIME_CLI_PATH':s.cli()})
            async with stdio_client(params) as (r,w),ClientSession(r,w) as session:
                await session.initialize()
                tools=await session.list_tools()
                self.assertEqual(len(tools.tools),9)
                a=await session.call_tool('ds_health',{})
                self.assertFalse(a.isError)
                self.assertFalse((a.structuredContent or json.loads(a.content[0].text))['desktop'])
        asyncio.run(asyncio.wait_for(check(),20))
if __name__=='__main__':unittest.main(verbosity=2)
