"""Socket-activated runner with two fixed project boundaries. No arbitrary mounts or network."""
import fcntl,json,os,secrets,subprocess,sys,threading,runpy,select,time
from pathlib import Path
D='/usr/bin/docker';IMAGE='curvelab-project-runtime:stage'
PROJECTS={'curvelab':'/srv/nikita-projects/curvelab', 'nikita':'/srv/nikita-projects/nikita'}
def run(req):
    if isinstance(req,dict) and set(req)=={'approved_project_storage'}:
        return runpy.run_path('/usr/local/lib/pi-project-storage.py')['run'](req['approved_project_storage'])
    if isinstance(req,dict) and set(req)=={'curvelab_preview'}:
        root=PROJECTS['curvelab']
        with open('/run/curvelab-runner.lock','a') as lock:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            if not os.path.ismount(root):raise RuntimeError('Project storage unavailable')
            capture=runpy.run_path('/usr/local/lib/pi-curvelab/preview.py')['preview']
            return capture(req['curvelab_preview'],root,'curvelab-preview-'+secrets.token_hex(8),D,IMAGE,
                           runpy.run_path('/usr/local/lib/curvelab-release.py')['diagnostic'])
    # Only the checkpoint-aware broker keeps its socket open until reply.
    # Never reinterpret legacy half-closes as cancellation.
    supervised=isinstance(req,dict) and set(req) in ({'curve_job'},{'nikita_job'})
    if supervised:
        # Distinct fixed verbs, not a requester-controlled project or mount.
        req=({'project':'nikita','command':req['nikita_job']} if 'nikita_job' in req
             else {'project':'curvelab','command':req['curve_job']})
    # The distinct Room verb fails closed on legacy CurveLab-only runners.
    if isinstance(req,dict) and set(req)=={'nikita_command'}:
        req={'project':'nikita','command':req['nikita_command']}
    if not isinstance(req,dict) or set(req)-{'project','command'}:
        raise ValueError('Invalid runner request')
    project=req.get('project','curvelab')
    if not isinstance(project,str) or project not in PROJECTS:
        raise ValueError('Unknown project')
    script=req.get('command')
    if not isinstance(script,str) or not 0<len(script.encode())<=30000:
        raise ValueError('Invalid project command')
    root=PROJECTS[project]
    lock=open('/run/'+project+'-runner.lock','a');fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    if not os.path.ismount(root):raise RuntimeError('Project storage unavailable')
    if project=='curvelab' and script in ('@publish','@withdraw','@rollback','@check'):
        if supervised:raise ValueError('Not a cancellable command')
        return runpy.run_path('/usr/local/lib/curvelab-release.py')['release'](script[1:])
    name=project+'-work-'+secrets.token_hex(8);log=bytearray();stderr=bytearray()
    args=[D,'run','--name',name,'--network','none','--cap-drop','ALL','--security-opt','no-new-privileges','--read-only','--user','1000:1000','--pids-limit','256' if project=='curvelab' else '128','--memory','640m','--cpus','1.5','--log-driver','none','--tmpfs','/tmp:rw,nosuid,nodev,size=64m','--mount','type=bind,src='+root+'/work,dst=/project','-e','HOME=/tmp','-w','/project']
    if project=='nikita':
        # Neither the dependency proxy nor the release helper is connected to this project.
        args+=['--pull=never','--mount','type=bind,src='+root+'/test-libs,dst=/test-libs,readonly','-e','PYTHONPATH=/test-libs','-e','GIT_CONFIG_NOSYSTEM=1',IMAGE,'sh','-c',script]
    else:
        args+=['-v','/run/curvelab-deps.sock:/run/deps.sock:ro','-v','/usr/local/lib/curvelab-relay.cjs:/relay.cjs:ro','-e','HTTPS_PROXY=http://127.0.0.1:18880','-e','HTTP_PROXY=http://127.0.0.1:18880','-e','NO_PROXY=localhost,127.0.0.1',IMAGE,'sh','-c','node /relay.cjs & sleep 0.1; exec sh -c "$1"','project',script]
    cancelled=False
    if supervised:
        # Reserve the exact container before starting it. No create-vs-rm race
        # on early EOF, and a cancelled creation cannot launch a command.
        try:
            pull=[] if project=='nikita' else ['--pull=never']
            subprocess.run([D,'create',*pull,*args[2:]],stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL,check=True,timeout=8)
        except subprocess.SubprocessError:
            subprocess.run([D,'rm','-f',name],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=5)
            raise RuntimeError('Project container unavailable') from None
        args=[D,'start','-a',name]
    try:
        if supervised and select.select([0],[],[],0)[0]:
            return {'exit':124,'cancelled':True,'output':'','stderr':''}
        proc=subprocess.Popen(args,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE if project=='curvelab' else subprocess.STDOUT)
        def drain(pipe,buffer,size):
            while block:=pipe.read(8192):
                buffer.extend(block);del buffer[:-size]
        threads=[threading.Thread(target=drain,args=(proc.stdout,log,24000),daemon=True)]
        if proc.stderr:threads.append(threading.Thread(target=drain,args=(proc.stderr,stderr,8000),daemon=True))
        for thread in threads:thread.start()
        if supervised:
            end=time.monotonic()+292
            while proc.poll() is None:
                if time.monotonic()>=end or select.select([0],[],[],0.2)[0]:
                    cancelled=True;break
            code=124 if cancelled else proc.returncode
        else:
            try:code=proc.wait(timeout=300)
            except subprocess.TimeoutExpired:code=124
    finally:
        removed=subprocess.run([D,'rm','-f',name],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=10)
        if supervised:
            if cancelled:proc.wait(timeout=3)
            if removed.returncode:raise RuntimeError('Container cleanup unconfirmed')
    for thread in threads:thread.join(2)
    result={'exit':code,'output':log.decode(errors='replace')}
    if supervised and cancelled:result['cancelled']=True
    if project=='curvelab':result['stderr']=runpy.run_path('/usr/local/lib/curvelab-release.py')['clean_stderr'](stderr.decode(errors='replace'))
    return result
try:out=run(json.loads(sys.stdin.buffer.readline(65536)))
except Exception as exc:out={'error':str(exc)[:250] or type(exc).__name__}
print(json.dumps(out),flush=True)
