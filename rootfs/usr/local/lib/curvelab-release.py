"""Fixed-target release operations. Repository code runs only in the project container."""
import http.client,os,re,secrets,shutil,socket,subprocess,tempfile,time
from urllib.parse import quote
from pathlib import Path
BASE=Path('/srv/nikita-projects/curvelab'); WORK=BASE/'work'; ROUTES=Path('/etc/curvelab-route'); IMAGE='curvelab-project-runtime:stage'; D='/usr/bin/docker'
def call(args,check=True):return subprocess.run(args,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=28,check=check)
def names(slot):return 'cl-site-'+slot,'cl-ingress-'+slot
def url(slot):return 'http://127.0.0.1:5080' if slot=='original' else 'http://unix:'+str(ROUTES/slot/'http.sock')+':'
def toggle(slot):
    file=ROUTES/'upstream.conf';old=file.read_bytes();tmp=ROUTES/'next';tmp.write_text('proxy_pass '+url(slot)+';\n');tmp.chmod(0o644);os.replace(tmp,file)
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


def current_slot():
    route = (ROUTES/'upstream.conf').read_text().strip()
    for slot in ('original','a','b','c'):
        if route == 'proxy_pass '+url(slot)+';':
            return slot
    raise ValueError('Unexpected routing configuration')


def editor_get(endpoint, path='/', session=None):
    # Only the local ingress, never a caller URL or a redirected destination. No argv or logs.
    conn = http.client.HTTPConnection('127.0.0.1', 5080, timeout=2)
    try:
        if endpoint:
            conn.sock = socket.socket(socket.AF_UNIX)
            conn.sock.settimeout(2)
            conn.sock.connect(str(endpoint))
        headers = {'Cookie':'curvelab_editor_session='+session} if session else {}
        conn.request('GET', path, headers=headers)
        with conn.getresponse() as response:
            return response.status, response.headers, response.read(2*1024*1024)
    finally:
        conn.close()


EDITOR_ENV = Path('/etc/curvelab-editor.env')


def public_view():
    # Match the editor's opt-in default. Never copy production credentials to a check.
    with EDITOR_ENV.open() as config:
        flags = [line.partition('=')[2].strip() for line in config if line.startswith('EDITOR_PUBLIC_VIEW=')]
    if not flags:
        return False
    if len(flags) != 1 or flags[0] not in ('0','1'):
        raise ValueError('Invalid EDITOR_PUBLIC_VIEW configuration')
    return flags[0] == '1'


def editor_page(headers, html, *, owner):
    return (headers.get_content_type() == 'text/html' and b'id="canvas"' in html
            and b'id="btnMenu"' in html and (b'<!-- editor-owner:start -->' in html) == owner)


def health(slot, expected, *, socket_path=None, password=None, for_preview=False, public=None):
    """Check anonymous visibility separately from authenticated editor readiness."""
    endpoint = None if slot == 'original' else (socket_path or ROUTES/slot/'http.sock')
    if expected == 410:
        anonymous = 410
    elif expected == 200:
        if public is None:
            public = public_view()
        anonymous = 200 if public else 401
    else:
        raise ValueError('Unexpected release state')
    failure = 'no response'
    for _ in range(30):
        try:
            status, headers, html = editor_get(endpoint)
            failure = f'anonymous HTTP {status}, expected {anonymous}'
            if status == anonymous:
                if status == 410:
                    return
                if status == 200 and not editor_page(headers, html, owner=False):
                    raise ValueError('CurveLab: invalid public editor page')
                break
        except (OSError, http.client.HTTPException):
            pass
        time.sleep(.2)
    else:
        raise ValueError('CurveLab not ready: '+failure)
    try:
        if password is None:
            if slot == 'check':
                raise ValueError('missing isolated credentials')
            password = next(line.partition('=')[2] for line in EDITOR_ENV.read_text().splitlines()
                            if line.startswith('EDITOR_PASSWORD='))
        if not password:
            raise ValueError('missing editor credentials')
        code, headers, _ = editor_get(endpoint, '/?key='+quote(password, safe=''))
        token = re.match(r'curvelab_editor_session=(\d+\.[0-9a-f]{64});', headers.get('Set-Cookie',''))
        if code != 303 or headers.get('Location') != '/' or not token:
            raise ValueError('login rejected')
        session = token.group(1)
        code, headers, html = editor_get(endpoint, session=session)
        if code != 200 or not editor_page(headers, html, owner=True):
            raise ValueError('invalid editor page')
        if for_preview:
            return session
    except Exception:
        # Never pass an HTTP exception, URL, response body or candidate logs to the caller.
        raise ValueError(f'CurveLab anonymous HTTP {anonymous}; authenticated editor verification failed') from None


def copy_work(target):
    if not (WORK/'package.json').is_file():raise ValueError('No package.json in CurveLab working copy')
    call(['/usr/bin/rsync','-rlpog','--safe-links','--no-specials','--no-devices',
          '--exclude=/.git','--exclude=/data','--exclude=/live-data','--exclude=.snapshots/',
          '--exclude=/.lens-before/','--exclude=/.ui-before/','--exclude=/.tidal-before.*/','--exclude=/.night-optics.*/',
          '--exclude=.env*','--exclude=*.session*','--',str(WORK)+'/',str(target)+'/'])
    target.chmod(0o755)
    modules=target/'node_modules'
    if not modules.exists() and not modules.is_symlink():
        modules.symlink_to('/opt/editor-runtime/node_modules',target_is_directory=True)
    (target/'data').mkdir()


def check_candidate():
    # Mirror only the visibility flag; password, data and sockets are disposable.
    public = public_view()
    label='cl-check-'+secrets.token_hex(8)
    site,relay=label+'-site',label+'-relay'
    with tempfile.TemporaryDirectory(prefix='.check-',dir=BASE) as root:
        root=Path(root); source=root/'project'; path=root/'ingress'
        source.mkdir(); path.mkdir(mode=0o755); os.chown(path,1000,1000)
        common=['--cap-drop=ALL','--security-opt=no-new-privileges','--read-only','--user=1000:1000',
                '--pids-limit=128','--log-opt=max-size=1m','--log-opt=max-file=1','--tmpfs=/tmp:mode=1777,size=64m']
        try:
            copy_work(source)
            password = secrets.token_hex(24)
            credentials = root/'check.env'
            credentials.write_text(f'EDITOR_PASSWORD={password}\nEDITOR_PUBLIC_VIEW={int(public)}\n')
            call([D,'run','-d','--pull=never','--name',site,'--network=none','--memory=640m','--cpus=1.5',*common,
                  '-v',str(source)+':/project:ro',
                  '--tmpfs=/project/data:uid=1000,gid=1000,mode=0700,size=16m',
                  '--env-file',str(credentials),
                  '-e','PORT=5080','-e','EDITOR_BASE_PATH=/','-e','HOME=/tmp','-w','/project',IMAGE,
                  'timeout','-k','2s','90s','npm','start'])
            call([D,'run','-d','--pull=never','--name',relay,'--network=container:'+site,'--memory=128m','--cpus=0.5',*common,
                  '-v',str(path)+':/ingress','-v','/usr/local/lib/curvelab-http-relay.cjs:/relay.cjs:ro',
                  IMAGE,'timeout','-k','2s','90s','node','/relay.cjs'])
            health('check',200,socket_path=path/'http.sock',password=password,public=public)
            return {'candidate':'healthy','published':False,'probe':'private Unix socket',
                    'anonymous_status':200 if public else 401,'http_status':200,'editor_verified':True}
        except (subprocess.CalledProcessError,subprocess.TimeoutExpired) as error:
            raise ValueError('Candidate start failed; live route unchanged. Probe http://localhost/ (Unix socket; HTTP not reached); stderr: '+diagnostic(error.stderr or type(error).__name__)) from None
        finally:
            for name in (relay,site):call([D,'rm','-f',name],False)

def release(action):
    if not os.path.ismount(BASE):raise ValueError('Project volume not mounted')
    if action=='check':return check_candidate()
    current=current_slot()
    prev=ROUTES/'previous';previous=prev.read_text().strip() if prev.exists() else 'original'
    if action=='rollback':
        if previous not in ('original','a','b','c') or previous==current:raise ValueError('No previous release')
        health(previous,410 if (ROUTES/('withdrawn-'+previous)).exists() else 200);toggle(previous);prev.write_text(current);return {'live':previous,'rolled_back':True}
    slot=next(s for s in ('a','b','c') if s not in (current,previous));site,relay=names(slot);release_dir=BASE/('release-'+slot)
    for name in (relay,site):call([D,'rm','-f',name],False)
    if release_dir.exists():shutil.rmtree(release_dir)
    release_dir.mkdir(mode=0o755)
    if action!='withdraw':copy_work(release_dir)
    shared=BASE/'live-data';shared.mkdir(exist_ok=True)
    data=shared/'data';data.mkdir(exist_ok=True);os.chown(data,1000,1000)
    common=['--restart','unless-stopped','--cap-drop','ALL','--security-opt','no-new-privileges','--read-only','--user','1000:1000','--pids-limit','128','--log-opt','max-size=2m','--log-opt','max-file=2','--tmpfs','/tmp:size=64m']
    args=[D,'run','-d','--name',site,'--network','none','--memory','640m','--cpus','1.5',*common]
    if action=='withdraw':args += [IMAGE,'node','-e',"require('node:http').createServer((q,r)=>{r.writeHead(410);r.end('Project offline')}).listen(5080,'127.0.0.1')"]
    else:args+=['--env-file','/etc/curvelab-editor.env','-e','HOME=/tmp','-w','/project','-v',str(release_dir)+':/project:ro','-v',str(data)+':/project/data',IMAGE,'npm','start']
    try:
        call(args);path=ROUTES/slot;path.mkdir(exist_ok=True);os.chown(path,1000,1000);path.chmod(0o755)
        call([D,'run','-d','--name',relay,'--network','container:'+site,'--memory','128m','--cpus','0.5',*common,'-v',str(path)+':/ingress','-v','/usr/local/lib/curvelab-http-relay.cjs:/relay.cjs:ro',IMAGE,'node','/relay.cjs']);health(slot,410 if action=='withdraw' else 200)
        toggle(slot)
    except Exception:
        for name in (relay,site):call([D,'rm','-f',name],False)
        raise
    marker=ROUTES/('withdrawn-'+slot)
    if action=='withdraw':marker.touch()
    else:marker.unlink(missing_ok=True)
    prev.write_text(current);return {'live':slot,'url':'https://@@EDITOR_HOST@@/','withdrawn':action=='withdraw'}
