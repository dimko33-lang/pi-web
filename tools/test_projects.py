#!/usr/bin/env python3
"""Offline project-boundary tests. Linux integration is exercised separately on an empty VM."""
import json, runpy, shutil, tempfile
from pathlib import Path
from unittest.mock import patch
from content_boundary import check_public_path
from prepare import REPO, verify

def main():
    m,_=verify();src=REPO/'rootfs';pfiles=set(m['files']);reg=json.loads((src/'etc/nikita-home-save/projects.json').read_bytes())['projects'];roots={p for group in reg.values() for p in group}
    for path in ('srv/nikita-projects/workspace/work/index.js','srv/nikita-projects/workspace/release-a/server.js','var/www/pi-web-public/private.html','var/lib/nikita-publications/example.json','srv/pi-workspaces/browser/rootfs/opt/pi-web/projects/private/page.html','opt/projects/private/release.zip','var/lib/nikita-live-archive/messages/user1.json','var/lib/pi-telegram-accounts/dim/state/account.session','var/lib/pi-telegram-accounts/dim/panel/data/conversation-profiles.json','srv/pi-workspaces/nikita/rootfs/opt/pi-web/data/conversation-profiles.json'):
        try:check_public_path(path)
        except ValueError:pass
        else:raise AssertionError('Private path accepted: '+path)
        if not path.startswith(('opt/projects/','var/lib/nikita-live-archive/')):
            assert any(path.startswith(root+'/') for root in roots),('private Save root missing',path)
    assert all(p.startswith('srv/nikita-projects/curvelab/release-c/') for p in pfiles if p.startswith('srv/nikita-projects/') and not p.startswith('srv/nikita-projects/curvelab/runner-build/'))
    assert {'usr/local/lib/curvelab-runner.py','opt/curvelab-editor/server/main.ts','srv/nikita-projects/curvelab/release-c/server/main.ts'} <= pfiles
    for path in ('usr/local/lib/pi-curvelab/preview.py', 'usr/local/lib/pi-curvelab/preview.mjs',
                 'usr/local/lib/pi-project-storage.py', 'etc/tmpfiles.d/pi-curvelab-web.conf',
                 'etc/tmpfiles.d/nikita-owner-json.conf', 'usr/local/lib/curvelab-release.py'):
        assert path in pfiles and any(path==r or path.startswith(r+'/') for r in roots), path
    assert 'etc/pi-web-instance/room-grants.json' not in pfiles
    assert (src/'etc/curvelab-route/upstream.conf').read_text().strip()=='proxy_pass http://unix:/etc/curvelab-route/c/http.sock:;'
    image=(src/'srv/nikita-projects/curvelab/runner-build/Dockerfile').read_text()
    assert [x for x in image.splitlines() if x.strip().split(' ')[0].upper() in ('COPY','ADD')]==['COPY package.json package-lock.json ./']
    assert '--only-shell chromium' in image
    app=runpy.run_path(str(src/'usr/local/lib/curvelab-release.py'));fn=app['release'];g=fn.__globals__
    with tempfile.TemporaryDirectory() as tmp:
        base=Path(tmp)/'volume';routes=Path(tmp)/'routes';work=base/'work';work.mkdir(parents=True);routes.mkdir();initial=(src/'etc/curvelab-route/upstream.conf').read_text().replace('/etc/curvelab-route',str(routes));(routes/'upstream.conf').write_text(initial);calls=[]
        def fake(args,check=True):
            calls.append(list(args))
            if args[0]=='/usr/bin/rsync':
                assert {'--safe-links','--exclude=/.git','--exclude=/data','--exclude=.env*','--exclude=*.session*'} <= set(args)
                shutil.copytree(work,Path(args[-1]),dirs_exist_ok=True)
            elif args[0]==g['D'] and 'run' in args:
                assert ('--cap-drop=ALL' in args or '--cap-drop' in args and 'ALL' in args)
                assert ('1000:1000' in args or '--user=1000:1000' in args) and '--read-only' in args
                assert not any('docker.sock' in str(x) for x in args)
                if '--env-file' in args:
                    env=Path(args[args.index('--env-file')+1])
                    if '--network=none' in args:
                        assert env.parent.parent == base and 'EDITOR_PUBLIC_VIEW=0' in env.read_text()
                    else:assert str(env)=='/etc/curvelab-editor.env'
        health_calls=[]
        def healthy(slot,status,**options):health_calls.append((slot,status,options))
        with patch.dict(g,{'BASE':base,'WORK':work,'ROUTES':routes,'call':fake,'health':healthy}),patch('os.path.ismount',return_value=True),patch('os.chown'):
            try:fn('publish')
            except ValueError:pass
            else:raise AssertionError('Published empty app')
            assert initial==(routes/'upstream.conf').read_text();(work/'package.json').write_text('{"name":"test-only"}')
            (work/'marker').write_text('first');fn('check');assert initial==(routes/'upstream.conf').read_text()
            first=fn('publish')['live'];assert (base/('release-'+first)/'marker').read_text()=='first';(work/'marker').write_text('next');second=fn('publish')['live'];assert second!=first and (base/('release-'+second)/'marker').read_text()=='next'
            assert fn('rollback')['live']==first and fn('withdraw')['withdrawn'];assert fn('rollback')['live']==first
            before=(routes/'upstream.conf').read_bytes()
            with patch.dict(g,{'health':lambda *args,**kwargs:(_ for _ in ()).throw(ValueError('fixture unhealthy'))}):
                try:fn('publish')
                except ValueError:pass
                else:raise AssertionError('Published unhealthy candidate')
            assert before==(routes/'upstream.conf').read_bytes() and calls and health_calls
    from email.message import Message
    from unittest.mock import Mock
    hdr=Message();hdr['Content-Type']='text/html';hdr['Location']='/'
    hdr['Set-Cookie']='curvelab_editor_session=1.'+'a'*64+'; HttpOnly'
    anon=(401,hdr,b''); login=(303,hdr,b''); editor=(200,hdr,b'<button id="btnMenu"></button><svg id="canvas"></svg>')
    for responses, ok in [([anon,login,editor],True), ([editor]*30,False), ([anon,anon],False),
                           ([anon,login,(200,hdr,b'not the editor')],False), ([(503,hdr,b'')]*30,False)]:
        with patch.dict(g,{'editor_get':Mock(side_effect=responses)}), patch('time.sleep'):
            try:assert app['health']('check',200,password='test-only') is None
            except ValueError as exc:assert not ok and 'test-only' not in str(exc)
            else:assert ok
    print('Workshop inventory, private editor authentication, project snapshots and release transitions passed (mocked Docker/nginx).')
if __name__=='__main__':main()
