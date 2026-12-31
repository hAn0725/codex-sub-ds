"""Synthetic integration only, no caller project or auth files in test snapshots."""
import tempfile,time,sys,json
from pathlib import Path
import server as s
from unittest.mock import patch
with tempfile.TemporaryDirectory(dir=s.Path(__file__).parent,ignore_cleanup_errors=True) as tmp:
    s.DATA=Path(tmp)
    s.init()
    s.LIMIT=150
    with patch.object(s,'desktop',return_value=True):
        a=s.ds_submit(tmp,'Use read_copy on sum.py, fix add to return the sum using stage_copy. Then call request_gpt to ask the parent to test. Do not run commands. After receiving test result summarize in one sentence.',{'sum.py':'def add(a,b):\n    return a-b\n'},'synthetic')
        i=a['id']
        replied=False
        while True:
            r=s.ds_status(i,10)
            print(r['state'],r['elapsed'],r.get('error'),flush=True)
            if r['state']=='waiting':
                if not replied:
                    v=s.ds_changes(i,'sum.py')['text']
                    print('Staged:',repr(v[:120]))
                    import ast
                    target=ast.dump(ast.parse('def add(a,b): return a+b'))
                    assert ast.dump(ast.parse(v))==target
                    s.ds_reply(i,r['request']['id'],'AST comparison passed. Stop now.')
                    replied=True
                time.sleep(.4)
            elif r['state'] not in s.ACTIVE:break
        print(r['events'])
        assert r['state']=='review' and replied
        s.ds_finish(i)
        print('End-to-end virtual copy passed.')
