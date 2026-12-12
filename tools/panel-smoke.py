#!/usr/bin/env python3
"""Exercise the local fixture or an explicitly isolated piweb.test Ubuntu installation."""
import argparse
import json
from pathlib import Path
from urllib.parse import urlsplit
from install_config import STATE, catalog
from prepare import META, PAYLOAD, load, verify


def installed():
    from playwright.sync_api import sync_playwright
    verify()
    cfg = load(Path(STATE)/'inputs.json')
    assert cfg['bindings']['PANEL_HOST']=='panel.piweb.test'
    assert not any(e['chatId'] for a in ('nikita','dim') for e in catalog(cfg,a))
    assert not list(Path('/etc/pi-web-instance').glob('*-identity.json'))
    with sync_playwright() as pw:
        browser = pw.chromium.launch(args=['--host-resolver-rules=MAP *.piweb.test 127.0.0.1, MAP piweb.test 127.0.0.1','--no-proxy-server'])
        ctx = browser.new_context(ignore_https_errors=True, viewport={'width':1500,'height':1000})
        local = {'panel.piweb.test','piweb.test','editor.piweb.test','pi.piweb.test'}
        ctx.route('**/*',lambda route: route.continue_() if urlsplit(route.request.url).hostname in local else route.abort())
        page = ctx.new_page(); errors=[]
        page.on('pageerror',lambda err:errors.append(err.name))
        host='https://panel.piweb.test'
        assert page.goto(host+'/api/conversation-profiles').status==401
        # Open the private entry link only inside the disposable VM. Never log the URL.
        try: page.goto((Path(STATE)/'access.txt').read_text().strip())
        except Exception: raise RuntimeError('Test panel entry failed') from None
        def request(url,body=None):
            return page.evaluate('''async ([url,body])=>{
                const r=await fetch(url,body?{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)}:{});
                return [r.status,r.ok?await r.json():null];
            }''',[url,body])
        assert request('/api/owner-request-inspection')[0]==403
        for key in ('nikita','dim'):
            prefix='/api/telegram/accounts/'+key
            assert request(prefix+'/inspection')[0]==403
            status,data=request(prefix+'/profiles');assert status==200
            profiles=data['profiles'];assert [e['id'] for e in profiles]==[e['id'] for e in catalog(cfg,key)]+['web']
            for action in ('projectTaskGate','reset','restore'):
                assert request(prefix+'/profiles/piwep',{'action':action,'value':True,'revision':data['revision']})[0]==403,action
            page.goto(host+'/profiles?account='+key+'&chat=piwep')
            frame=page.frame_locator('iframe:not([inert])')
            frame.locator('[data-profile="piwep"]:visible').wait_for(timeout=20000)
            frame.locator('#nika-global nav a').first.wait_for()
            assert frame.locator('[data-profile-tab]').count()==len(profiles)
            for e in profiles:
                pid=e['id']; tab=frame.locator(f'[data-profile-tab="{pid}"]')
                assert tab.inner_text()==e['label']
                frame.locator('#nika-global nav').get_by_text(e['label'],exact=True).click(timeout=5000)
                section=frame.locator(f'[data-profile="{pid}"]');section.wait_for()
                assert section.locator('select[name=model] option').count()==12
                assert section.locator('[name=nikitaOn]').is_checked()==e['settings']['nikitaOn']
                controls=section.locator('.instruction-show')
                assert controls.count()==6
                right=controls.evaluate_all('(xs)=>xs.map(x=>Math.round(x.getBoundingClientRect().right))')
                assert len(set(right))==1,(pid,right)
                own=section.locator('[aria-controls$="-nikita"]');group=section.locator('[data-nikita-instructions]')
                assert own.inner_text()=='Show' and not group.is_visible()
                own.click();assert own.inner_text()=='Hide' and group.is_visible()
                for name in ('nikitaRules','nikitaCharacter'):
                    field=group.locator('[name='+name+']');assert field.is_visible() and field.input_value()==''
                own.click();assert not group.is_visible()
                if pid=='web':continue
                for action in ('restore','reset'):
                    button=section.locator('[data-action='+action+']');assert button.is_visible() and button.is_disabled()
                if key=='nikita' and e['kind']!='private_default':
                    notes=section.locator('[name=publicNotes]');assert notes.is_disabled() and notes.locator('..').is_visible()
                if key=='nikita' and pid in ('piwep','curvelab'):
                    root=section.locator('[data-profile-root]');assert root.is_visible() and root.is_disabled()
                if pid=='owner_dm':
                    for selector in ('[data-arm]','[data-clear]'):assert section.locator(selector).is_disabled()
            assert request(prefix+'/profiles')[1]['revision']==data['revision']
        page.goto('https://piweb.test/nikita/')
        status,rows=request('/nikita/data/index.json');assert status==200 and len(rows)==24
        docs=PAYLOAD/'var/lib/nikita-publications'
        assert {r['id'] for r in rows}=={r['id'] for r in load(docs/'index.json')}
        for row in rows:
            original=load(docs/(row['id']+'.json'));expected={k:original[k] for k in ('id','title','created','body')}
            assert request('/nikita/data/'+row['id']+'.json')==[200,expected]
        assert page.goto('https://editor.piweb.test/').status==401
        assert not errors,errors
        browser.close()
    print('HTTPS panel, both catalogs, controls, Show/Hide geometry, access gates, public Notes and editor authentication: OK.')


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--installed-test',action='store_true',help='Only on the isolated self-signed piweb.test VM')
    if parser.parse_args().installed_test:installed()
    else:
        import subprocess,sys
        subprocess.run([sys.executable,'-B',str(Path(__file__).with_name('test_installer.py')),'--http'],check=True)
