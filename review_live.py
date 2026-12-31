"""Live, billable two-task review of this project's four source files only."""
from pathlib import Path
import sys,time,json,uuid
import server as s

ROOT = Path(__file__).resolve().parent
TASKS = [('server.py','copytools.py','队列、取消、任务状态与并发一致性','queue'),
         ('bridge.py','worker.py','多轮工具回传、协议兼容和错误处理','protocol')]

def main():
    if sys.argv[1:] not in (['--live'],['--live','queue'],['--live','protocol']):
        raise SystemExit('Use --live [queue|protocol] for billable review.')
    s.init()
    pending={}
    for name,ref,area,tag in TASKS:
        if len(sys.argv)>2 and sys.argv[2]!=tag:continue
        prompt=f'实际工程代码审查和修复。用 read_copy 读取 {name}，{ref} 只读参考。独立找出{area}中一个最有实际影响且可复现的正确性 bug，给出最小修复，不要泛泛重构。为避免全文件重写，只用 stage_copy 创建 {tag}.json，格式为 {{"edits":[{{"old":"原文件中可唯一匹配的代码段","new":"替换代码段"}}],"test":"完整的独立 Python unittest 测试代码字符串"}}。只允许修复 {name}。测试仅用离线临时目录和模拟数据，不调用网络或真实凭据。不要运行命令，不需要 request_gpt。最后中文说明原因、复现与修复。'
        files={f:(ROOT/f).read_bytes().decode('utf8') for f in (name,ref)}
        i=s.enqueue(str(ROOT),prompt,files,'review-'+uuid.uuid4().hex)['id']
        print(tag,i,flush=True)
        pending[i]=tag
    ok=True
    last={}
    try:
        while pending:
            for i,tag in list(pending.items()):
                status=s.ds_status(i)
                state=status['state']
                event=status['events'][-1:] or [{}]
                if last.get(i)!=(state,event):
                    print(tag,state,status['elapsed'],event,flush=True)
                    last[i]=(state,event)
                if state=='waiting':
                    s.ds_reply(i,status['request']['id'],'No operations delegated. Return your review.')
                if state not in s.ACTIVE and state!='waiting':
                    print(tag,status['routing'],status['requests'],status['error'],flush=True)
                    ok &= state=='review' and tag+'.json' in s.ds_changes(i)['baseline_sha256']
                    del pending[i]
            if pending:time.sleep(2)
    finally:
        for i in pending:s.ds_cancel(i)
    if not ok: raise SystemExit(1)

if __name__=='__main__':main()
