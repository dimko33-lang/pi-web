"""Fixed-target release operations. Repository code runs only in the project container."""
import os,re,secrets,shutil,subprocess,tempfile,time
from pathlib import Path
BASE=Path('/srv/nikita-projects/curvelab'); WORK=BASE/'work'; ROUTES=Path('/etc/curvelab-route'); IMAGE='curvelab-project-runtime:stage'; D='/usr/bin/docker'
def call(args,check=True):return subprocess.run(args,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=28,check=check)
def names(slot):return 'cl-site-'+slot,'cl-ingress-'+slot
def url(slot):return 'http://127.0.0.1:5080' if slot=='original' else 'http://unix:'+str(ROUTES/slot/'http.sock')+':'
def directive(slot):
    return 'return 404;' if slot == 'empty' else 'proxy_pass '+url(slot)+';'

def toggle(slot):
    file=ROUTES/'upstream.conf';old=file.read_bytes();tmp=ROUTES/'next';tmp.write_text(directive(slot)+'\n');tmp.chmod(0o644);os.replace(tmp,file)
    try:call(['/usr/sbin/nginx','-t']);call(['/usr/bin/systemctl','reload','nginx'])
    except Exception:file.write_bytes(old);raise

def clean_stderr(data, limit=1200):
    text=data.decode(errors='replace') if isinstance(data,bytes) else str(data or '')
    text=re.sub(r'\x1b\[[0-?]*[ -/]*[@-~]', '', text)
    text=''.join(c for c in text if c in '\n\t' or (c.isprintable() and c != '\ufffd'))
    text=re.sub(r'(?im)^.*(?:password|authorization|cookie|secret|token|api[-_]?key|credential|bearer).*$','[redacted]',text)
    text=re.sub(r'(?i)https?://[^\s"\'<>]+','[url]',text)
    text=re.sub(r'(?<![\w/])/(?:etc|root|home|srv|run|var)(?:/[^\s"\'<>:]+)+','[host path]',text)
    text=re.sub(r'\b[A-Za-z0-9_=-]{32,}\b','[redacted]',text)
    return text.strip()[-limit:]


def diagnostic(stderr):
    lines=clean_stderr(stderr).splitlines()
    useful=[line for line in lines if re.search(r'not found|cannot find|error|invalid|E[A-Z]{4,}|failed', line, re.I)]
    return (useful or lines or ['none'])[0][:112]


def health(slot,expected,*,socket_path=None,site=None,relay=None):
    if slot == 'empty': return
    unix=[] if slot=='original' else ['--unix-socket',str(socket_path or ROUTES/slot/'http.sock')]
    target='http://127.0.0.1:5080/' if not unix else 'http://localhost/'
    status='no response'; stderr=b''
    for _ in range(30):
        r=call(['/usr/bin/curl','--max-time','1','-sS','-o','/dev/null','-w','%{http_code}',*unix,target],False)
        if r.returncode==0 and r.stdout==str(expected).encode():return
        status=r.stdout.decode() if re.fullmatch(rb'[1-5][0-9]{2}',r.stdout) else 'no response'
        stderr=r.stderr
        time.sleep(.2)
    if site:
        for name in (site,relay):
            logs=call([D,'logs','--tail','12',name],False)
            if logs.returncode==0 and logs.stderr.strip():
                stderr=logs.stderr
                break
    raise ValueError(f'Candidate unhealthy; live route unchanged. Probe {target} ({"Unix socket; " if unix else ""}HTTP {status}, expected {expected}); stderr: {diagnostic(stderr)}')


def copy_work(target):
    if not (WORK/'package.json').is_file():raise ValueError('No package.json in CurveLab working copy')
    call(['/usr/bin/rsync','-rlpog','--safe-links','--no-specials','--no-devices',
          '--exclude=/.git','--exclude=/data','--exclude=/live-data','--exclude=/.snapshots',
          '--exclude=.env*','--exclude=*.session*','--',str(WORK)+'/',str(target)+'/'])
    target.chmod(0o755)
    modules=target/'node_modules'
    if not modules.exists() and not modules.is_symlink():
        modules.symlink_to('/opt/editor-runtime/node_modules',target_is_directory=True)
    for key in ('data','.snapshots'):
        (target/key).mkdir()


def check_candidate():
    # The check never reads the release env file, mounts live data, or uses a release slot.
    label='cl-check-'+secrets.token_hex(8)
    site,relay=label+'-site',label+'-relay'
    with tempfile.TemporaryDirectory(prefix='.check-',dir=BASE) as root:
        root=Path(root); source=root/'project'; path=root/'ingress'
        source.mkdir(); path.mkdir(mode=0o755); os.chown(path,1000,1000)
        common=['--cap-drop=ALL','--security-opt=no-new-privileges','--read-only','--user=1000:1000',
                '--pids-limit=128','--log-opt=max-size=1m','--log-opt=max-file=1','--tmpfs=/tmp:mode=1777,size=64m']
        try:
            copy_work(source)
            call([D,'run','-d','--pull=never','--name',site,'--network=none','--memory=640m','--cpus=1.5',*common,
                  '-v',str(source)+':/project:ro',
                  '--tmpfs=/project/data:uid=1000,gid=1000,mode=0700,size=16m',
                  '--tmpfs=/project/.snapshots:uid=1000,gid=1000,mode=0700,size=16m',
                  '-e','EDITOR_PASSWORD='+secrets.token_hex(24),'-e','EDITOR_PUBLIC_VIEW=1',
                  '-e','PORT=5080','-e','EDITOR_BASE_PATH=/','-e','HOME=/tmp','-w','/project',IMAGE,
                  'timeout','-k','2s','90s','npm','start'])
            call([D,'run','-d','--pull=never','--name',relay,'--network=container:'+site,'--memory=128m','--cpus=0.5',*common,
                  '-v',str(path)+':/ingress','-v','/usr/local/lib/curvelab-http-relay.cjs:/relay.cjs:ro',
                  IMAGE,'timeout','-k','2s','90s','node','/relay.cjs'])
            health('check',200,socket_path=path/'http.sock',site=site,relay=relay)
            return {'candidate':'healthy','published':False,'probe':'http://localhost/ (private Unix socket)','http_status':200}
        except (subprocess.CalledProcessError,subprocess.TimeoutExpired) as error:
            raise ValueError('Candidate start failed; live route unchanged. Probe http://localhost/ (Unix socket; HTTP not reached); stderr: '+diagnostic(error.stderr or type(error).__name__)) from None
        finally:
            for name in (relay,site):call([D,'rm','-f',name],False)

def release(action):
    if not os.path.ismount(BASE):raise ValueError('Project volume not mounted')
    if action=='check':return check_candidate()
    route=(ROUTES/'upstream.conf').read_text().strip();current=next((s for s in ['empty','original','a','b','c'] if route==directive(s)),None)
    if current is None:raise ValueError('Unexpected routing configuration')
    prev=ROUTES/'previous';previous=prev.read_text().strip() if prev.exists() else ('empty' if current == 'empty' else 'original')
    if action=='rollback':
        if previous not in ('empty','original','a','b','c') or previous==current:raise ValueError('No previous release')
        health(previous,410 if (ROUTES/('withdrawn-'+previous)).exists() else 200);toggle(previous);prev.write_text(current);return {'live':previous,'rolled_back':True}
    slot=next(s for s in ('a','b','c') if s not in (current,previous));site,relay=names(slot);release_dir=BASE/('release-'+slot)
    for name in (relay,site):call([D,'rm','-f',name],False)
    if release_dir.exists():shutil.rmtree(release_dir)
    release_dir.mkdir(mode=0o755)
    if action!='withdraw':copy_work(release_dir)
    shared=BASE/'live-data';shared.mkdir(exist_ok=True)
    for key in ('data','.snapshots'):
        p=shared/key;p.mkdir(exist_ok=True);os.chown(p,1000,1000)
    common=['--restart','unless-stopped','--cap-drop','ALL','--security-opt','no-new-privileges','--read-only','--user','1000:1000','--pids-limit','128','--log-opt','max-size=2m','--log-opt','max-file=2','--tmpfs','/tmp:size=64m']
    args=[D,'run','-d','--name',site,'--network','none','--memory','640m','--cpus','1.5',*common]
    if action=='withdraw':args += [IMAGE,'node','-e',"require('node:http').createServer((q,r)=>{r.writeHead(410);r.end('Project offline')}).listen(5080,'127.0.0.1')"]
    else:args+=['--env-file','/etc/curvelab-editor.env','-e','HOME=/tmp','-w','/project','-v',str(release_dir)+':/project:ro','-v',str(shared/'data')+':/project/data','-v',str(shared/'.snapshots')+':/project/.snapshots',IMAGE,'npm','start']
    try:
        call(args);path=ROUTES/slot;path.mkdir(exist_ok=True);os.chown(path,1000,1000);path.chmod(0o755)
        call([D,'run','-d','--name',relay,'--network','container:'+site,'--memory','128m','--cpus','0.5',*common,'-v',str(path)+':/ingress','-v','/usr/local/lib/curvelab-http-relay.cjs:/relay.cjs:ro',IMAGE,'node','/relay.cjs']);health(slot,410 if action=='withdraw' else 200,site=site,relay=relay)
        toggle(slot)
    except Exception:
        for name in (relay,site):call([D,'rm','-f',name],False)
        raise
    marker=ROUTES/('withdrawn-'+slot)
    if action=='withdraw':marker.touch()
    else:marker.unlink(missing_ok=True)
    prev.write_text(current);return {'live':slot,'url':'https://@@EDITOR_HOST@@/','withdrawn':action=='withdraw'}
