import asyncio, json, os, signal, stat, subprocess, sys, tempfile, time, unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import task_memory as m

async def ok():return True
async def public(action,params):
    return dict(url='https://help.figma.com/design?utm=discard',title='Vector networks',text='Factual finding: 42',data=None)

def task(store, key='a', source=272, previous=None):
    return m.Task(store,key,source,'Synthetic goal only',live_check=lambda:True,restore=ok,previous=previous)

async def hard(path):
    job=task(m.Store(path));job.begin()
    await job.tool('browser',{'operation':'read','url':'https://help.figma.com/intro?code=discard'}, public)
    async def effect(*args):
        (Path(path)/'effect').write_text('once')
        os.kill(os.getpid(),signal.SIGKILL)
    await job.tool('curvelab_command',{'command':'write a file once'},effect)

DONE=(0,SimpleNamespace(text='done',settled=True,failed=None))
class Checkpoints(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)/'jobs';self.store=m.Store(self.path);self.job=task(self.store)
    async def read(self,job=None):
        return await (job or self.job).tool('browser',dict(operation='read',url='https://help.figma.com/intro?code=discard'),public)
    def raw(self):return b''.join(p.read_bytes() for p in self.path.rglob('*') if p.is_file())
    async def test_crash_before_ack(self):
        p=subprocess.run([sys.executable,'-B',__file__,'--kill',str(self.path)])
        self.assertEqual(p.returncode,-signal.SIGKILL)
        row=self.store.find('a',None);self.assertEqual(row['pending'],2)
        job=task(self.store,previous=row)
        async def recovery(context):
            self.assertIn('42',context);self.assertIn('pending',context)
            self.assertEqual((self.path/'effect').read_text(),'once')
            for name,args in [('curvelab_command',dict(command='write a file once')),('curvelab_command',dict(command='@publish')),('browser',dict(operation='evaluate')),('telegram',{}),('send_article',{}),('curvelab_profile',{})]:
                with self.assertRaises(ValueError):await job.tool(name,args,None)
            return DONE
        self.assertEqual(await job.run(recovery,lambda:None),DONE)
        self.assertIsNone(self.store.find('a',None))
    async def test_cycle(self):
        cycles=[]
        async def work(context):
            cycles.append(context)
            if not context:
                await self.read()
                await self.job.tool('curvelab_command',{'command':'@checkpoint Remember milestone 7'},None)
                await asyncio.sleep(10)
            self.assertIn('milestone 7',context);self.assertIn('42',context)
            self.assertNotIn('discard',context);self.assertIn('Synthetic goal',context)
            receipt=await self.job.tool('curvelab_command',dict(command='@recall 1'),None)
            self.assertIn('Vector networks',receipt['output'])
            return DONE
        self.assertEqual(await self.job.run(work,lambda:None,period=.06),DONE)
        self.assertEqual(len(cycles),2);self.assertEqual(self.store.entries()[0]['state'],'completed')
    async def test_abort_not_timer(self):
        calls=[]
        async def work(ctx):
            calls.append(1);await self.read();return 0,SimpleNamespace(text='',settled=False,failed='aborted')
        await self.job.run(work,lambda:None,period=5)
        self.assertEqual(len(calls),1);self.assertEqual(self.store.entries()[0]['state'],'interrupted')
    async def test_budget(self):
        async def work(context):
            await self.read();await asyncio.sleep(10)
        await self.job.run(work,lambda:None,period=.05)
        self.assertEqual(self.job.data['cycle'],3);self.assertEqual(self.job.data['state'],'interrupted')
    async def test_no_memory_for_chat(self):
        async def work(context):return DONE
        self.assertEqual(await self.job.run(work,lambda:None),DONE);self.assertFalse(self.path.exists())
    async def test_no_replay_after_delivery(self):
        async def work(context):
            await self.read();await self.job.tool('deliver_file',{},public);await asyncio.sleep(5)
        await self.job.run(work,lambda:None,period=.06)
        self.assertEqual(self.job.data['state'],'sealed');self.assertIsNone(self.store.find('a',None))
    async def test_control_isolation(self):
        ready=asyncio.Event()
        async def work(context):
            await self.read();ready.set();await asyncio.sleep(10)
        running=asyncio.create_task(self.job.run(work,lambda:None))
        await ready.wait()
        self.assertNotIn(self.job.id,await self.store.control('other','status',self.job.id))
        await self.store.control('other','stop');self.assertFalse(running.done())
        self.assertIn(self.job.id,await self.store.control('a','status'))
        self.assertIn(self.job.id,await self.store.control('a','pause'))
        await running;row=self.store.find('a',None);self.assertEqual(row['state'],'paused')
        await self.store.control('a','stop',row['id']);self.assertIsNone(self.store.find('a',None))
        with self.assertRaises(ValueError):task(self.store,previous=row).begin()
    async def test_stop_with_active_child(self):
        ready=asyncio.Event();end=asyncio.Event()
        async def work(ctx):
            try:await self.read();ready.set();await asyncio.sleep(10)
            finally:end.set()
        running=asyncio.create_task(self.job.run(work,lambda:None))
        await ready.wait();self.assertIn('остановлена',await self.store.control('a','stop'))
        self.assertTrue(end.is_set());await running
        self.assertIsNone(m.Store(self.path).find('a',None))
    async def test_dont_store_secrets_or_tg_goal(self):
        j=self.job;j.begin();await self.read()
        async def sensitive(*a):return dict(exit=0,output='never-store',stderr='never-store',data='never-store',text='Authorization: never-store')
        await j.tool('curvelab_command',{'command':'echo never-store'},sensitive)
        await j.tool('browser',{'operation':'screenshot','target':'workspace'},sensitive)
        await j.tool('browser',{'operation':'read','url':'https://example.org/a?auth=never-store'},sensitive)
        await j.tool('browser',{'operation':'read','url':'https://t.me/never-store'},sensitive)
        await j.tool('web_search',{'query':'safe'},lambda a,b:asyncio.sleep(0,result=dict(results=[dict(title='study',url='https://example.org/site?secret=never-store',snippet='sk-never-store-hiddentoken')])) )
        j.finish('interrupted');data=self.raw()
        for value in (b'never-store',b'discard',b'Synthetic goal only'):self.assertNotIn(value,data)
        self.assertIn(b'42',data);self.assertIn(b'output_hash',data)
        for p in self.path.rglob('*'):self.assertEqual(p.stat().st_mode&0o077,0)
        for bad in ['Authorization: never-store','password=123','user@example.org','https://a:x@example.net']:
            self.assertFalse(m.valid_source(bad))
    async def test_authorization_and_source_revocation(self):
        async def invalid():return False
        self.job.restore=invalid
        async def work(context):
            self.assertIsNone(context);await self.read();await asyncio.sleep(5)
        await self.job.run(work,lambda:None,period=.06);self.assertEqual(self.job.data['state'],'sealed')
        self.assertEqual(len(set(m.scope(17,a,t,e) for a in (1,2) for t in ('web','tg') for e in ('a','b'))),8)
    async def test_quotas_and_ttl(self):
        j=self.job;j.begin()
        with patch.object(m,'MAX_OUTPUT',1),patch.object(m,'MAX_STEPS',1):
            await self.read();self.assertTrue(j.recall(1)['truncated'])
            with self.assertRaises(ValueError):await self.read()
        j.finish('paused')
        future=time.time()+m.TTL+1
        with patch.object(m.time,'time',return_value=future):
            self.assertEqual(self.store.mine('a'),[]);self.store.sweep()
            self.assertFalse(j.folder.exists())
    async def test_intent_failure_fails_closed(self):
        self.job.begin();called=[]
        with patch.object(m,'save',side_effect=OSError('full')):
            with self.assertRaises(OSError):await self.job.tool('curvelab_command',dict(command='edit'),lambda a,b:called.append(1))
        self.assertFalse(called)
    async def test_113_reads_with_long_public_links(self):
        # Synthetic volumes only. No reconstruction of any Telegram content.
        j=self.job;j.begin()
        for n in range(113):
            link='https://help.figma.com/hc/en-us/articles/'+str(123456780000+n)+'-Synthetically-long-slug-about-editing-vector-network-branches?tracking=discard'
            self.assertTrue(m.valid_source('Inspect: '+link))
            async def source(*args):return dict(url=link,title='Example '+str(n),text=('example material '+str(n)+' ')*150)
            await j.tool('browser',dict(operation='read',url=link),source)
        j.finish('interrupted');row=m.Store(self.path).find('a',None)
        restored=task(self.store,previous=row);ctx=restored.context()
        self.assertIn('123456780000',ctx);self.assertIn('123456780112',ctx)
        self.assertNotIn('discard',ctx);self.assertIn('example material 0',restored.recall(1)['evidence']['text'])
        self.assertEqual(row['pages'],113);self.assertLess(len(ctx),82000)
    async def test_room_scope_config_and_experiments(self):
        def room(config,**kwargs):
            return m.Task(self.store,'room',91,'Synthetic study',live_check=lambda:True,restore=ok,
                          automatic=False,project='nikita_command',configuration=config,**kwargs)
        job=room('v1');job.begin()
        async def sample(action,params):
            return {'exit_code':0,'stdout':{'text':'secret marker=must-not-copy\nvalue = 0.00024\ncount: 113\n123456789012\n','truncated':False}}
        async def failed(action,params):return {'exit_code':1,'stdout':{'text':'value=54'}}
        for f in (sample,failed):await job.tool('science',{'action':'python','code':'must-not-copy'},f)
        self.assertEqual(job.recall(1)['evidence'],['value = 0.00024','count: 113']);self.assertEqual(job.data['experiments'],1)
        self.assertEqual(job.recall(2)['status'],'failed');self.assertNotIn('evidence',job.recall(2))
        self.assertNotIn(b'must-not-copy',self.raw());self.assertNotIn(b'123456789012',self.raw())
        async def code(action,params):return {'exit':0,'output':'a'*64+' '+'b'*64+'\n2: must-not-copy'}
        await job.tool('nikita_command',{'command':'@read agent_runtime.py 2:2'},code)
        await job.tool('nikita_command',{'command':'@checkpoint [1,3] historical experiment'},None)
        await job.tool('nikita_command',{'command':'@checkpoint [4] follow-up'},None)
        self.assertNotIn(b'must-not-copy',self.raw());job.finish('interrupted')
        row=self.store.find('room',None)
        with self.assertRaises(ValueError):task(self.store,key='room',previous=row)
        fresh=room('v2',previous=row);fresh.begin();await fresh.revalidate()
        self.assertEqual(fresh.validity,{1:'recheck',2:'unverified',3:'unverified',4:'recheck',5:'recheck'})
        for name,params in [('science',{'action':'python','code':'no'}),('nikita_command',{'command':'date'}),('curvelab_command',{'command':'@read README.md'}),('workspace',{'operation':'read'})]:
            with self.assertRaises(ValueError):await fresh.tool(name,params,None)
        fresh.finish('completed')
    async def test_legacy_and_reset_during_tool(self):
        j=self.job;j.begin();await self.read();j.finish('paused')
        row=self.store.find('a',None)
        for key in ('configuration','project'):row.pop(key)
        m.save(j.folder/'task.json',row)
        restored=task(self.store,previous=row);restored.begin();self.assertIn('42',restored.context())
        enabled=True
        restored.live_check=lambda:enabled
        async def reset(action,params):
            nonlocal enabled
            enabled=False
            return {'text':'not-retained-after-reset'}
        with self.assertRaises(ValueError):await restored.tool('browser',{'operation':'read','url':'https://example.net/'},reset)
        restored.finish('interrupted');self.assertIsNone(self.store.find('a',None))
        self.assertNotIn(b'not-retained-after-reset',self.raw())
    async def test_capacity_by_scope(self):
        with patch.object(m,'PER_SCOPE',1):
            self.job.begin();await self.read();self.job.finish('paused')
            x=task(self.store,'a');x.begin()
            with self.assertRaises(ValueError):await self.read(x)
            x.finish('interrupted');y=task(self.store,'b');y.begin();await self.read(y);y.finish('completed')
            self.assertEqual(self.store.find('a',None)['id'],self.job.id)
    async def test_affectionate_help_only(self):
        for text in ('Никитушка',' никитушка! ','НИКИТУШКА )))','Никитушка😂','Никитушка…','Никитушка ))'):
            self.assertEqual(m.command(text),('help',None))
        for text in ('Никита','Никит','Ника','Ники','Никитушка, расскажи сказку','«Никитушка»','Моя Никитушка','Никитушка\nстоп'):
            self.assertIsNone(m.command(text))
        self.assertEqual(m.command('Никитушка, стоп!'),('stop',None))
        self.job.begin();await self.read()
        before=self.raw()
        result=await self.store.control('a',*m.command('Никитушка'))
        self.assertEqual(result,m.command_help());self.assertEqual(self.raw(),before)
        self.assertIn('🌹 Как со мной разговаривать',result)
        self.assertIn('⚙️ Когда я занята',result)
        self.assertIn('Пауза обратима. Стоп — нет. Уже сделанное стоп не отменяет.',result)
        for line in ['Никит, расскажи сказку… — напишу','Ника, расскажи сказку… — расскажу голосом',
                     'Ники, расскажи сказку… — запишу видеокружок','Никитушка — открою эту памятку']:
            self.assertIn(line,result)
        for action in ('статус','пауза','продолжай','стоп','задачи'):
            self.assertIn('Никит, '+action+' —',result)
        self.assertIsNone(m.command('Никитушка, объясни квантовую запутанность'))
        self.assertIsNone(m.command('Никитушка, это тебе. 🌹'))
        web=m.command_help(web=True)
        for guide in (result,web):
            self.assertTrue(guide.startswith('⚡ Никита. Руководство по обращению со мной\n\nМ-м? 😊'))
            self.assertIn('Если ты просто хотел меня позвать — я здесь.',guide)
            self.assertIn('🪄 Если забыл вообще всё',guide)
            self.assertIn('\nНикитушка )))\n',guide)
            self.assertIn('только собственными задачами в том чате, где они созданы.',guide)
            self.assertTrue(guide.endswith('Мной — по взаимной договорённости. 🌹'))
            self.assertLess(len(guide.encode('utf-16-le'))//2,3900)
            self.assertIsNone(m.command(guide))
        self.assertIn('кнопкой Stop',web)
        for fragment in ('видеокружок','голосом','Никит, пауза —','Не обязательно ждать'):
            self.assertNotIn(fragment,web)
        self.assertIsNone(self.job.reason);self.job.finish('completed')
    async def test_vocative_controls(self):
        for name in ('Никита','Никит','Никитка','Никитушка','Ника','Ники','Ник','Нике',next(name for name in m.TASK_NAMES if name.startswith('@'))):
            for verb,op in [('стоп','stop'),('статус','status'),('пауза','pause'),('задачи','tasks'),('продолжай','resume'),('команды','help')]:
                for fmt in ['{}, {}.','{} {}','{} — {}!!!','{}!! {} ))','{}, {} 😂']:
                    self.assertEqual(m.command(fmt.format(name,verb.upper())),(op,None))
        self.assertEqual(m.command('Никит, продолжай задачи.'),('resume',None))
        self.assertEqual(m.command('Никит, напомни заклинания'),('help',None))
        self.assertEqual(m.command('Сова, стоп',('Сова',)),('stop',None))
        self.assertEqual(m.command('Ники, продолжи задачу A123456789AB!'),('resume','a123456789ab'))
        self.assertEqual(m.command(m.resume_command('a123456789ab')),('resume','a123456789ab'))
        for cmd in ('/tasks','/stop','/status','/pause','/resume'):
            self.assertEqual(m.command(cmd),(cmd[1:],None))
        for text in ['Никит','Никит, а ты можешь сказать стоп?','Ники, продолжай рассказ','Никита, стоп-слово',
                     '«Никит, стоп»','> Ника, стоп','`Никит, продолжай`','стоп','статус','продолжай','/stop@other_fixture_bot',
                     'Никита, стоп\nи продолжай','Ник, продолжай 123','Никита, стоп пожалуйста','Иван, стоп','Никит, команды a123456789ab',
                     'Имя, статус','Дотс, стоп','Dots, стоп','@other_fixture_bot стоп','Ника, какой статус задачи?','Ники, кружок: стоп']:
            self.assertIsNone(m.command(text,('Дотс','Dots')),text)
    async def test_human_management(self):
        j=self.job;j.begin();await self.read();j.finish('paused')
        for action in ('status','tasks','help'):
            result=await self.store.control('a',action);self.assertNotIn('/',result);self.assertIn('Никит, продолжай',result)
        self.assertEqual(self.store.find('a',None)['id'],j.id)
        await self.store.control('a',*m.command('Ники, стоп '+j.id));self.assertIsNone(self.store.find('a',j.id))
    async def test_source_paths_and_controls(self):
        for path in ('/etc/profiles','public/a.js;echo','project/../docs/a.md','docs/x.md -1','public/b.js && true','docs/x.md 1;ls','server/.env','docs/a.md\n;date'):
            with self.assertRaises(ValueError):m.read_command(path)
        self.assertIn('project/curvelab.html 1',m.read_command('project/curvelab.html'))
        self.assertEqual(m.command('Никита, стоп!'),('stop',None));self.assertIsNone(m.command('Он говорит: Никита, стоп!'))
        self.assertIsNone(m.command('/stop\nrm'));self.assertEqual(m.command('/resume a123456789ab'),('resume','a123456789ab'))

if __name__=='__main__':
    if len(sys.argv)>1 and sys.argv[1]=='--kill':asyncio.run(hard(sys.argv[2]))
    else:unittest.main(verbosity=2)
