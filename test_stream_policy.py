import contextlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx
import server
import bridge
import provider_policy as policy


class RoutingTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory(dir=Path(__file__).parent)
        self.addCleanup(tmp.cleanup)
        self.path=Path(tmp.name)
        for obj,name,value in [(server,'DATA',self.path.parent),
                               (policy,'SETTINGS',self.path/'setting.json'),
                               (server,'key',lambda _: 'dummy'),
                               (bridge,'key',lambda _: 'dummy')]:
            p=patch.object(obj,name,value)
            p.start()
            self.addCleanup(p.stop)

    def test_only_two_signals(self):
        for status,code,expected in [
            (402,'insufficient_balance','quota-exhausted'),
            (429,'insufficient_quota','quota-exhausted'),
            (503,'service_stopped','service-stopped'),
            (503,'service_unavailable',None),
            (429,'rate_limit_exceeded',None),
            (401,'insufficient_quota',None),
            (403,'invalid_token',None),
            (402,'',None),(500,'',None),(502,'',None),(504,'',None)
        ]:
            with self.subTest(code=code,status=status):
                self.assertEqual(policy.classify(status,{'error':{'code':code}}),expected)
        self.assertEqual(policy.classify(402,{'error':{'message':'余额不足'}}),'quota-exhausted')

    def test_conditional_fallback(self):
        for reason in policy.FALLBACK_REASONS:
            for setting in (True,False):
                policy.set_enabled(setting)
                with patch.object(server,'run',side_effect=[RuntimeError(reason),'ok']) as run:
                    if setting:
                        self.assertEqual(server.route(self.path,'',lambda _:None,lambda:None),'ok')
                    else:
                        with self.assertRaisesRegex(RuntimeError,'official-disabled'):
                            server.route(self.path,'',lambda _:None,lambda:None)
                    self.assertEqual([x.args[2] for x in run.call_args_list],
                                     ['opendesign','official'] if setting else ['opendesign'])

    def test_no_payment_for_other_failures(self):
        for err in ('http-429','http-503','http-401','http-402','network','connect-failed',
                    'provider-read-timeout','protocol','model-mismatch','empty','stream-truncated'):
            with self.subTest(err=err),patch.object(server.time,'sleep'),patch.object(server,'run',side_effect=RuntimeError(err)) as run:
                with self.assertRaisesRegex(RuntimeError,err):
                    server.route(self.path,'',lambda _:None,lambda:None)
                self.assertTrue(all(x.args[2]=='opendesign' for x in run.call_args_list))
                if err in ('network','provider-read-timeout','stream-truncated'):
                    self.assertEqual(run.call_count,1)

    def test_missing_key(self):
        with patch.object(server,'key',lambda p: 'dummy' if p=='official' else ''),patch.object(server,'run') as run:
            with self.assertRaisesRegex(RuntimeError,'missing-key'):
                server.route(self.path,'',lambda _:None,lambda:None)
            run.assert_not_called()

    def test_primary_budget_never_buys_fallback(self):
        def run(folder,prompt,provider,report,check):
            self.assertEqual(provider,'opendesign')
            with patch.object(server.time,'monotonic',return_value=1300):
                check()
            return 'ok'
        with patch.object(server,'run',run),patch.object(server.time,'monotonic',return_value=0):
            with self.assertRaises(TimeoutError):
                server.route(self.path,'',lambda _:None,lambda:None)
            policy.set_enabled(False)
            self.assertEqual(server.route(self.path,'',lambda _:None,lambda:None),'ok')

    def test_switch_rechecked_and_corrupt_config_fails_closed(self):
        self.assertTrue(policy.enabled())
        policy.SETTINGS.write_text('broken')
        self.assertFalse(policy.enabled())
        policy.set_enabled(False)
        with bridge.Bridge('official',lambda _:None,lambda:None) as b,patch.object(httpx,'stream') as stream:
            with self.assertRaisesRegex(ValueError,'official-disabled'):
                b.handle(dict(reasoning={'effort':'max'},tools=[],input=[]))
            stream.assert_not_called()

    def send(self,frames):
        metrics=[]
        @contextlib.contextmanager
        def simulate(*args,**kwargs):
            self.assertTrue(kwargs['json']['stream'])
            data=''.join('data: '+json.dumps(f)+'\n\n' for f in frames)+'data: [DONE]\n\n'
            yield httpx.Response(200,headers={'content-type':'text/event-stream'},content=data.encode())
        with patch.object(httpx,'stream',simulate),bridge.Bridge('opendesign',metrics.append,lambda:None) as b:
            out=b.handle(dict(reasoning={'effort':'max'},tools=[],input=[]))
            return out,metrics

    def test_completed_and_missing_final_output(self):
        msg=bridge.message('done')
        out,metrics=self.send([{'type':'response.output_item.done','item':msg,'output_index':0},
                               {'type':'response.completed','response':{'model':bridge.MODELS['opendesign']}}])
        self.assertEqual(out[-1]['response']['output'][0]['content'][0]['text'],'done')
        self.assertTrue(any(m.get('chunks')==2 for m in metrics))

    def test_reject_partial_and_error(self):
        with self.assertRaisesRegex(ValueError,'stream-truncated'):
            self.send([{'type':'response.output_text.delta','delta':'partial'}])
        with self.assertRaisesRegex(ValueError,'quota-exhausted'):
            self.send([{'type':'error','code':'insufficient_quota'}])
        with self.assertRaisesRegex(ValueError,'upstream-incomplete'):
            self.send([{'type':'response.incomplete'}])
        with self.assertRaisesRegex(ValueError,'restricted-tool'):
            self.send([{'type':'response.completed','response':{
                'model':bridge.MODELS['opendesign'],'output':[dict(type='function_call',name='shell')]}}])

    def test_chat_partial_tool_is_not_marked_complete(self):
        for reason in ('length','content_filter'):
            response=httpx.Response(200,json={'model':bridge.MODELS['opendesign'],
                'choices':[{'finish_reason':reason,'message':{'content':'partial'}}]})
            with bridge.Bridge('opendesign',lambda _:None,lambda:None) as b, \
                 patch.object(httpx,'stream',return_value=contextlib.nullcontext(response)):
                b.compat=True
                with self.assertRaisesRegex(ValueError,'upstream-incomplete'):
                    b.handle(dict(reasoning={'effort':'max'},tools=[],input=[]))

    def test_config_keeps_other_tables(self):
        import manage
        home=self.path/'home'
        store=self.path/'data'
        manage.deploy(home,store)
        config=home/'config.toml'
        original=config.read_text()
        config.write_text(original.replace(manage.END,'\n[unrelated]\nvalue=42\n'+manage.END),newline='\n')
        manage.deploy(home,store,True)
        self.assertEqual(manage.tomllib.loads(config.read_text()),{'unrelated':{'value':42}})
