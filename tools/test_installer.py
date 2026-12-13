#!/usr/bin/env python3
"""Offline tests for installer-specific assumptions; optional real, loopback-only HTTP smoke."""
import argparse,ast,http.client,json,os,shlex,shutil,socket,subprocess,tempfile,time
from pathlib import Path
from http.client import HTTPConnection
from install_config import APP,B,DATA,RELEASE,STATE,TG,catalog,domain_name,new_instance,seeds
from prepare import META,REPO,bindings,load,stage,verify
from ubuntu_install import TELEGRAM,SHARED_LIB,principal

def rejected(call):
    try:call()
    except ValueError:return
    raise AssertionError('Invalid input accepted')

def port():
    with socket.socket() as s:s.bind(('127.0.0.1',0));return s.getsockname()[1]

def http(p,path,cookie=''):
    c=HTTPConnection('127.0.0.1',p,timeout=6);c.request('GET',path,headers={'Cookie':cookie});r=c.getresponse();data=r.read();heads=r.headers;c.close();return r.status,data,heads

def actual(tree,cfg,seed,tmp):
    panel=tree/APP[1:];store=tree/DATA[1:];home=tmp/'home';home.mkdir();p=port();q=port();assert p!=q
    env={'PATH':str(Path(shutil.which('node')).parent)+':/usr/bin:/bin','HOME':str(home),'PORT':str(p),'PI_WEB_TELEGRAM_DATA':str(store),'PI_WEB_TELEGRAM_BASE':str(tree/TG[1:]/'working-rules.md'),'PI_WEB_PASSWORD':cfg['panelPassword']}
    for line in seed['/etc/pi-web-instance/profile-catalog.env'][0].splitlines():
        k,v=line.split('=',1);env[k]=shlex.split(v)[0]
    # Relocate the file-backed registry only in this disposable HTTP fixture; the fresh-host test uses the real paths.
    catalog_path=tree/'etc/pi-web-instance/telegram-accounts.json';regs=json.loads(catalog_path.read_bytes());main=panel/'server/main.ts';needle="'/etc/pi-web-instance/telegram-accounts.json'";text=main.read_text();assert text.count(needle)==1;main.write_text(text.replace(needle,json.dumps(str(catalog_path))))
    for script in (main,panel/'server/agent.ts',panel/'server/pi-context-extension.ts'):
        script.write_text(script.read_text().replace('/usr/local/lib/',str(tree/'usr/local/lib')+'/'))
    for reg in regs:
        for field in ('state','data','base','identity','inspection'):reg[field]=str(tree/reg[field].lstrip('/'))
        Path(reg['inspection']).mkdir(parents=True,exist_ok=True)
    catalog_path.write_text(json.dumps(regs))
    subprocess.run(['npm','ci','--no-fund','--no-audit','--ignore-scripts'],cwd=panel,env=env,check=True)
    entry_conf=tree/B[1:]/'etc/site-entry.json';j=json.loads(entry_conf.read_bytes());j['apps'][0]['url']=f'http://127.0.0.1:{p}/';entry_conf.write_text(json.dumps(j));procs=[]
    with (tmp/'smoke.log').open('w+') as log:
        try:
            procs.append(subprocess.Popen(['node','--import','tsx','server/main.ts'],cwd=panel,env=env,stdout=log,stderr=log));procs.append(subprocess.Popen(['node','main.mjs'],cwd=tree/B[1:]/'opt/site-entry',env={**env,'PORT':str(q),'SITE_ENTRY_CONFIG':str(entry_conf)},stdout=log,stderr=log))
            for _ in range(150):
                if any(s.poll() is not None for s in procs):
                    log.seek(0)
                    raise RuntimeError('Reference process exited in isolated fixture: '+log.read()[-2000:])
                try:
                    if http(p,'/profiles')[0]==401 and http(q,'/?key=not-an-entry-key')[0]==401:break
                except OSError:pass
                time.sleep(.1)
            else:raise RuntimeError('Reference HTTP service unavailable')
            s,_,h=http(q,'/?key='+cfg['entryKey']);assert s==303 and h['location']=='/';cookie=h['set-cookie'];assert all(i in cookie for i in ('cl_sid=','Secure','HttpOnly'));cookie=cookie.split(';')[0]
            s,data,_=http(p,'/api/conversation-profiles',cookie)
            assert s==200,(s,data[:160]);*profiles,web=json.loads(data)['profiles']
            assert web['id']=='web' and web['kind']=='web' and web['settings']['root'] is False
            for account in ('nikita','dim'):
                url='/api/telegram/accounts/'+account+'/profiles'
                status,body,_=http(p,url,cookie);assert status==200
                *items,other_web=json.loads(body)['profiles'];assert other_web==web
                assert [e['label'] for e in items]==[e['label'] for e in catalog(cfg,account)]
                assert not any(e['chatId'] or e.get('publicNotesAvailable') or e.get('inspectionAvailable') or e.get('historyAvailable') or 'projectTaskGate' in e for e in items)
                for e in items:
                    expected=load(META/'reference-defaults.json')['accounts'][account]['profiles'][e['id']]
                    assert all(e['settings'].get(k)==val for k,val in expected.items() if k!='publicNotes'),(account,e['id'],[k for k,val in expected.items() if e['settings'].get(k)!=val])
                assert http(p,'/api/telegram/accounts/'+account+'/inspection',cookie)[0]==403
                status,body,_=http(p,url+'?view=peers',cookie);assert status==200
                assert 'web' not in {row['id'] for row in json.loads(body)}
            assert [e['id'] for e in profiles]==[e['id'] for e in catalog(cfg)]
            assert json.loads(data)['title']=='Nikita' and all(e['independent'] for e in profiles)
            assert [e['label'] for e in profiles]==[e['label'] for e in catalog(cfg)]
            defaults=load(META/'reference-defaults.json'); assert len(profiles)==11
            assert all(e['chatId'] is None for e in profiles)
            assert (tree/B[1:]/'etc/browser-system.txt').read_text()==''
            assert all((tree/TG[1:]/name).read_text()=='' for name in defaults['roleFiles'])
            assert all(not any(e['settings'].get(k) for k in ('basePrompt','customPrompt','character','tail')) for e in profiles)
            assert http(p,'/profiles',cookie)[0]==200;assert http(p,'/api/conversation-profiles')[0]==401
            print('Real panel + site-entry: fresh link, secure cookie, eleven unbound Nikita profiles and the same Web profile from both account views. No Telegram or provider contact.')
        finally:
            for s in procs:s.terminate()
            for s in procs:s.wait(timeout=10)

def main():
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('--http',action='store_true');a=ap.parse_args();mf,sc=verify()
    instance=new_instance
    cfg=instance('install.example');v=bindings(sc,cfg['bindings']);other=instance('install.example');seed=seeds(cfg)
    assert domain_name('','8.8.4.4')=='8-8-4-4.sslip.io';rejected(lambda:domain_name('','127.0.0.1'));rejected(lambda:domain_name('a/b.example',''));rejected(lambda:instance('a.example',{'PANEL_HOST':'a.example'}));rejected(lambda:instance('a.example',{'OWNER_ID':'0'}))
    for key in ('entryKey','panelPassword'):assert cfg[key]!=other[key] and len(cfg[key])>=32
    assert cfg['bindings']['SALON_COOKIE']!=other['bindings']['SALON_COOKIE']
    assert not any(k.startswith('/var/lib/nikita-publications/') for k in seed)
    ownership=load(META/'ownership.json')
    for kind,names in ownership.items():
        if kind in ('dirs','files'):
            for n,i in names.items():assert all(principal(n,i)[k] for k in ('user','group'))
    for lib, names in ((SHARED_LIB, ('host.ts','browser.ts','registry.ts','policy.json','profile_prompt.py')),):
        lib=lib.lstrip('/')
        assert ownership['dirs'][lib]=={'mode':'0755','user':'root','group':'root'}
        for name in names:
            path=lib+'/'+name
            assert mf['files'][path]['mode']=='0644' and ownership['files'][path]=={'mode':'0644','user':'root','group':'root'}
    assert all(seed[n][1] in (0o600,0o640) for n in [B+'/etc/site-entry.json',B+'/etc/pi-web.env']);assert not any(p.endswith(('.session','/telegram-client.json','/telegram-enrolled','/auth.json','/google-key','/anam-key','/heygen-key')) for p in seed)
    allow='/etc/opt/nikita-dots-chats.json'
    assert json.loads(seed[allow][0])=={'home':None,'also':[]} and seed[allow][1:]==(0o640,'root','www-data')
    group={'PROJECT_PEER':'1002000000001','LAB_PEER':'1002000000002','DOTS_HANDLE':'fixturebot'}
    multiple=instance('install.example',dict(group,DOTS_ALSO=['LAB_PEER']))
    assert json.loads(seeds(multiple)[allow][0])=={'home':'-1002000000001','also':['-1002000000002']}
    for bad in (['OWNER_ID'],['LAB_PEER']*2,['LC_PEER'],['PROJECT_PEER'],['unknown'],True):
        rejected(lambda:instance('install.example',dict(group,DOTS_ALSO=bad)))
    rejected(lambda:instance('install.example',{'DIARY_OWNER':'example'}))
    rejected(lambda:instance('install.example',{'DIARY_OWNER':'example','DIARY_REPO':'../other'}))
    entries=catalog(cfg)
    assert [p['label'] for p in entries]==['Pi Web','CurveLab','ARRI','LightCone','Soul Lake','My Simeiz','Salon Niki','My DM','Other DMs','Personal DM 1','Personal DM 2']
    assert all(p['chatId'] is None for p in entries) and cfg['bindings']['OWNER_ID'] is None
    assert seed[APP+'/data/browser-model.txt'][0].startswith('openai/')
    profiles=json.loads(seed[DATA+'/conversation-profiles.json'][0])['profiles']
    secondary=json.loads(seed['/var/lib/pi-telegram-accounts/dim/panel/data/conversation-profiles.json'][0])
    assert (len(profiles),len(secondary['profiles']))==(11,10) and not secondary['bindings']
    for p in [*profiles.values(),*secondary['profiles'].values(),json.loads(seed[APP+'/data/browser-settings.json'][0])['profiles']['web']]:
        assert not any(p.get(k) for k in ('character','basePrompt','customPrompt','tail','nikitaRules','nikitaCharacter','publicNotes','root'))
    assert not any('identity-bound' in path or 'user0.json' in path for path in seed)
    bound=instance('install.example',{'LAB_PEER':'1002000009876','PERSONAL_DM_ID':'142','SECOND_DM_ID':'143'})
    assert [(p['label'],p['chatId']) for p in catalog(bound) if p['chatId']]==[('CurveLab',-1002000009876),('Personal DM 1',142),('Personal DM 2',143)]
    assert 'dm_142' in json.loads(seeds(bound)[DATA+'/conversation-profiles.json'][0])['profiles']
    assert seed[DATA+'/conversation-profiles.json'][1:]==(0o640,'pi-browser','pi-nikita')
    for name in TELEGRAM:
        assert load(META/'platform.json')['unitStates'].get(name)!='enabled'
    assert all(e['chatId'] is None for e in catalog(bound,'dim'))
    for name in ('tools/ubuntu_install.py','tools/install_config.py','tools/pack_release.py','tools/test_installer.py'):ast.parse((REPO/name).read_text())
    # Keep the Unix socket path below the macOS and Linux byte limits.
    with tempfile.TemporaryDirectory(dir='/tmp') as d:
        tmp=Path(d);tree=tmp/'image';stage(mf,v,tree)
        for p,(text,_,_,_) in seed.items():
            dst=tree/p[1:];assert not dst.exists(),p;dst.parent.mkdir(parents=True,exist_ok=True);dst.write_text(text)
        assert (tree/APP[1:]/'models.json').is_file() and (tree/APP[1:]/'server/pi-context-reader.mjs').is_file()
        assert json.loads((tree/DATA[1:]/'settings.json').read_bytes())['character']==''
        # A Telegram handle is not a JavaScript identifier. Check rendered browser code, not just HTML status.
        public=tree/APP[1:]/'public'
        for name in ('chat.js','chat-images.js'):
            script=public/name
            assert 'PiWebChatImages' in script.read_text()
            subprocess.run(['node','--check',script],check=True)
        unit=tree/'etc/systemd/system/pi-nikita.service';envfiles=[]
        for part in [unit,*sorted(unit.with_suffix('.service.d').glob('*.conf'))]:
            for line in part.read_text().splitlines():
                if line=='EnvironmentFile=':envfiles.clear()
                elif line.startswith('EnvironmentFile='):envfiles.append(line.split('=',1)[1].lstrip('-'))
        assert envfiles==[B+'/etc/pi-web.env','/etc/pi-web-instance/profile-catalog.env'],envfiles
        for path in list((tree/'etc/nginx/sites-available').glob('*')):
            assert '@@' not in path.read_text()
        protected=(tree/'etc/nginx/snippets/nikita-home-save.conf').read_text();assert 'auth_request' in protected and '/run/nikita-home-save.sock' in protected
        if a.http:actual(tree,cfg,seed,tmp)
    print('Fresh-instance bindings, ownership resolution, private file modes, Telegram fences, reference routes and rendered inputs: OK (offline; not a Linux installation).')
if __name__=='__main__':main()
