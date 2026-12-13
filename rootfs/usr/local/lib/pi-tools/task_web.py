"""Bounded requests from a single authenticated panel turn. No session-file access.

The panel serializes turns. A lost child is interrupted, never replayed.
All identities and timestamps are supplied by the panel, not tool arguments.
"""
import asyncio
import json
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).parent))
import task_memory as m


def main(req):
    op=req['op']
    if op=='names':return {'names':sorted(m.TASK_NAMES)}
    if op=='command':
        parsed=m.command(req.get('text'))
        if not parsed:return {}
        action,ident=parsed
        if action=='help':return {'reply':m.command_help(web=True)}
        if action=='pause':return {'reply':'Текстовая пауза доступна в Telegram. В этом окне во время работы есть кнопка Stop, она завершает задачу окончательно.'}
        return {'op':action,'target':ident,'hint':m.NO_RESUME}
    store=m.Store(Path.cwd()/'.research-tasks')
    if op=='cleanup':
        store.sweep();return {}
    key=m.scope('owner',req['session'],'native-web',req['epoch'])
    config=req['config']
    ident=req.get('id')
    if ident and not m.ID.fullmatch(ident):raise ValueError('Bad task')
    if op=='lookup':
        row=store.find(key,ident)
        if not row or row.get('blocked'):return {}
        return {'source':row['source'],'id':row['id'],'hash':row['goal_hash']}
    if op in ('tasks','status'):
        rows=[row for row in store.mine(key) if not ident or row['id']==ident]
        return {'rows':[dict({k:item[k] for k in ('id','source','state','steps','pages','goal_hash')},
                             resume=m.resume_command(item['id'])) for item in rows[:40]]}
    if op=='stop':
        row=store.find(key,ident)
        if not row:return {'text':'No matching interrupted task.'}
        row['state']='stopped';m.save(store.path/row['id']/'task.json',row)
        return {'text':'Task stopped. No automatic replay.'}
    if op in ('new','resume'):
        if not m.valid_source(req['goal']) or type(req['source']) is not int:return {}
        previous=None
        if op=='resume':
            previous=store.find(key,ident)
            if (not previous or previous['source']!=req['source'] or previous['goal_hash']!=m.digest(req['goal'])
                    or previous['blocked']):return {}
        task=m.Task(store,key,req['source'],req['goal'],live_check=lambda:True,restore=None,
                    previous=previous,project=None,configuration=config,automatic=False)
        task.begin()
        if previous:
            asyncio.run(task.revalidate())
            return {'id':task.id,'context':task.context(max_bytes=90_000)}
        # Called lazily on the first eligible tool, not on ordinary messages.
        task.commit();return {'id':task.id}
    if not ident:raise ValueError('Missing task')
    folder=store.path/ident
    if store.path.is_symlink() or folder.is_symlink():raise ValueError('Invalid task path')
    row=m.load(folder/'task.json')
    if row['scope']!=key or row['id']!=ident or row['state']!='active':raise ValueError('Inactive task')
    task=m.Task(store,key,row['source'],'',live_check=lambda:True,restore=None,project=None,
                configuration=config,automatic=False)
    task.data=row;task.id=ident;task.folder=folder;task.started=True;store.live[key]=task
    if op=='finish':
        state=req['state']
        if state not in ('completed','stopped','sealed','interrupted'):raise ValueError('Invalid state')
        task.finish(state);return {}
    if op=='start':
        kind=req.get('kind')
        if kind not in ('read','local-read','shell','edit','write','capture','evaluate'):raise ValueError('Unsupported step')
        item=task.intent(kind,m.url(req.get('url')) if kind=='read' else '')
        return {'step':item['step']}
    if op=='end':
        num=req['step']
        if type(num) is not int:raise ValueError('Invalid step')
        item=task.recall(num)
        if item['status']!='pending':return {}
        item['status']='failed' if req.get('failed') else 'ok'
        if isinstance(req.get('hash'),str) and len(req['hash'])==64:item['output_hash']=req['hash']
        evidence=None
        if item['kind']=='read' and item['status']=='ok' and isinstance(req.get('page'),dict):
            evidence=task.public_page(item['label'],req['page'])
        task.receipt(item,evidence);return {}
    raise ValueError('Unknown request')


if __name__=='__main__':
    while True:
        line=sys.stdin.buffer.readline(160000)
        if not line:break
        if not line.endswith(b'\n'):raise SystemExit(1)
        try:print(json.dumps(main(json.loads(line)),ensure_ascii=False),flush=True)
        except Exception:print('{"unavailable":true}',flush=True)
