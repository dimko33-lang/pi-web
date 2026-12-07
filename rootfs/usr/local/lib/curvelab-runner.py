"""Socket-activated runner with two fixed project boundaries. No arbitrary mounts or network."""
import fcntl,json,os,re,secrets,socket,subprocess,sys,threading,runpy
from pathlib import Path
D='/usr/bin/docker';IMAGE='curvelab-project-runtime:stage'
PROJECTS={'curvelab':'/srv/nikita-projects/curvelab', 'nikita':'/srv/nikita-projects/nikita'}
def run(req):
    if isinstance(req,dict) and set(req)=={'profile_ticket'}:
        import pwd
        sys.path.insert(0,'/usr/local/lib/pi-tools')  # Fixed root-owned modules; the unit uses python -I.
        from checked_versions import Versions,is_profile
        plan=runpy.run_path('/usr/local/lib/pi-project-storage.py')['claim'](req['profile_ticket'],action='claim_profile_turn',limit=62000)
        if set(plan)!={'scope','epoch','request'}:raise ValueError('No current profile turn')
        if plan['request'].get('action')=='owner_settings':
            return send_owner_settings(plan['request'])
        if not is_profile(plan['scope']):raise ValueError('No current profile skill scope')
        if not os.path.ismount(PROJECTS['nikita']):raise ValueError('Project storage unavailable')
        store=Versions(Path(PROJECTS['nikita'])/'versions',plan['scope'],lambda k:subprocess.run([D,'image','inspect','sha256:'+k],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=5).returncode==0)
        return profile_operation(store,Path('/run/nikita-owner-json'),pwd.getpwnam('pi-browser').pw_uid,plan['epoch'],plan['request'])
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
        return runpy.run_path('/usr/local/lib/curvelab-release.py')['release'](script[1:])
    name=project+'-work-'+secrets.token_hex(8)
    args=[D,'run','--name',name,'--network','none','--cap-drop','ALL','--security-opt','no-new-privileges','--read-only','--user','1000:1000','--pids-limit','256' if project=='curvelab' else '128','--memory','640m','--cpus','1.5','--log-driver','none','--tmpfs','/tmp:rw,nosuid,nodev,size=64m','--mount','type=bind,src='+root+'/work,dst=/project','-e','HOME=/tmp','-w','/project']
    if project=='nikita':
        # Neither the dependency proxy nor the release helper is connected to this project.
        args+=['--pull=never','--mount','type=bind,src='+root+'/test-libs,dst=/test-libs,readonly','-e','PYTHONPATH=/test-libs','-e','GIT_CONFIG_NOSYSTEM=1',IMAGE,'sh','-c',script]
    else:
        args+=['-v','/run/curvelab-deps.sock:/run/deps.sock:ro','-v','/usr/local/lib/curvelab-relay.cjs:/relay.cjs:ro','-e','HTTPS_PROXY=http://127.0.0.1:18880','-e','HTTP_PROXY=http://127.0.0.1:18880','-e','NO_PROXY=localhost,127.0.0.1',IMAGE,'sh','-c','node /relay.cjs & sleep 0.1; exec sh -c "$1"','project',script]
    return execute(name,args,project=='curvelab',300)


def send_owner_settings(request):
    # Only a live broker claim can reach here. The existing panel writer reads exact bytes from a
    # short-lived root attestation, never caller-provided authority/actor claims on the editor socket.
    import pwd,socket,struct,tempfile,time
    uid=pwd.getpwnam('pi-browser').pw_uid;gid=pwd.getpwnam('pi-browser').pw_gid
    with tempfile.TemporaryDirectory(prefix='pi-room-owner-',dir='/run') as tmp:
        p=Path(tmp);os.chown(p,0,gid);p.chmod(0o710)
        f=p/'request.json';f.write_text(json.dumps({**request,'until':int(time.time())+6},ensure_ascii=False));os.chown(f,0,gid);f.chmod(0o440)
        with socket.socket(socket.AF_UNIX) as sock:
            sock.settimeout(6);sock.connect('/run/nikita-owner-json/curvelab-profiles.sock')
            pid,peer_uid,_=struct.unpack('3i',sock.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,12))
            main=subprocess.check_output(['/usr/bin/systemctl','show','pi-nikita.service','-p','MainPID','--value'],timeout=2)
            if pid<=1 or peer_uid!=uid or main.strip()!=str(pid).encode():raise ValueError('Owner settings writer unavailable')
            sock.sendall(json.dumps({'ownerReceipt':p.name}).encode());sock.shutdown(socket.SHUT_WR)
            line=sock.makefile('rb').readline(524288)
            if not line.endswith(b'\n'):raise ValueError('Incomplete owner settings response')
            return json.loads(line)


def execute(name,args,separate_stderr,timeout):
    log=bytearray();stderr=bytearray()
    try:
        proc=subprocess.Popen(args,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE if separate_stderr else subprocess.STDOUT)
        def drain(pipe,buffer,size):
            while block:=pipe.read(8192):
                buffer.extend(block);del buffer[:-size]
        threads=[threading.Thread(target=drain,args=(proc.stdout,log,24000),daemon=True)]
        if proc.stderr:threads.append(threading.Thread(target=drain,args=(proc.stderr,stderr,8000),daemon=True))
        for thread in threads:thread.start()
        try:code=proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:code=124
    finally:
        subprocess.run([D,'rm','-f',name],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=10)
    for thread in threads:thread.join(2)
    result={'exit':code,'output':log.decode(errors='replace')}
    if separate_stderr:result['stderr']=runpy.run_path('/usr/local/lib/curvelab-release.py')['clean_stderr'](stderr.decode(errors='replace'))
    return result


def profile_job(store,version,operation,params):
    """Internal adapter for an already bound profile. Raw IPC may not select a target, image, path or mount."""
    import re,stat
    if not re.fullmatch(r'profile-[0-9a-f]{64}',store.scope) or operation not in ('check','probe','invoke'):
        raise ValueError('Invalid profile operation')
    if operation!='check' and store.state()['active']!=version:raise ValueError('Inactive profile generation')
    # A normal tool cannot dispatch while an activation/recovery is unverified.
    if operation=='invoke' and store.state()['pending'] is not None:raise ValueError('Profile update in progress')
    manifest=store.verified(version);folder=store.root/'generations'/version
    payload=json.dumps(params,allow_nan=False,separators=(',',':'))
    if len(payload.encode())>16384:raise ValueError('Profile tool input too large')
    if (folder/'code/profile.json').exists():
        from profile_skills import asset,selection
        pins=selection(store,version)['skills']
        if operation=='invoke':
            if not isinstance(params,dict) or set(params)!={'skill','input'} or params['skill'] not in pins:raise ValueError('Skill not active')
            names=[params['skill']];payload=json.dumps(params['input'],allow_nan=False)
        else:names=list(pins)
        import time
        deadline=time.monotonic()+48
        for skill in names:
            remaining=int(deadline-time.monotonic())
            if remaining<=0:return {'exit':124,'output':'Profile validation budget exhausted'}
            obj,_=asset(store,skill,pins[skill]);argv=['python3','-IBS']
            if (obj/'environment/dependency.whl').is_file():
                argv+=['-c',"import sys,runpy;sys.path.insert(0,'/skill/environment/dependency.whl');sys.argv=sys.argv[1:];runpy.run_path(sys.argv[0],run_name='__main__')"]
            result=profile_container(store,manifest,operation,
                ['--mount',f'type=bind,src={obj},dst=/skill,readonly','-w','/skill'],
                [*argv,'/skill/scripts/main.py',operation,payload],remaining)
            if result['exit']!=0 or operation=='invoke':return result
        return {'exit':0,'output':''}
    return profile_container(store,manifest,operation,['--mount',f'type=bind,src={folder},dst=/version,readonly',
        '-e','PYTHONPATH=/version/environment','-w','/version/code'],['python3','-BsS','/version/code/profile.py',operation,payload])


def profile_container(store,manifest,operation,mounts,argv,timeout=50):
    import stat
    name='profile-job-'+secrets.token_hex(8)
    args=[D,'run','--name',name,'--pull=never','--network=none','--cap-drop=ALL','--security-opt=no-new-privileges',
          '--read-only','--user=1000:1000','--pids-limit=128','--memory=320m','--cpus=1','--log-driver=none',
          '--tmpfs','/tmp:rw,nosuid,nodev,size=64m','-e','HOME=/tmp',*mounts]
    if operation=='invoke':
        # The parent directory is controlled by the independent stager, not by profile code.
        data=store.root/'data'
        if not stat.S_ISDIR(data.lstat().st_mode):raise ValueError('Missing private profile data')
        args+=['--mount',f'type=bind,src={data},dst=/data']
    args+=['sha256:'+manifest['platform'],*argv]
    return execute(name,args,False,timeout)


def profile_operation(store,gate_dir,panel_uid,epoch,request):
    """Transport supplies the bound store and grant. Only action-specific fields come from a turn."""
    from profile_skills import accepted_index,asset,listings,mark_tested,materialize,publish_source,selection
    created=None
    if not isinstance(request,dict):raise ValueError('Invalid request')
    action=request.get('action')
    if store.state()['pending'] is not None:
        # A killed socket unit must not strand the profile. Recovery needs neither the failed version nor Develop.
        store.recover(lambda k:profile_job(store,k,'probe',{})['exit']==0)
    if action=='catalog' and set(request) in ({'action'},{'action','after'}):return listings(store,request.get('after',''))
    if action in ('describe','read','invoke'):
        with store.locked():
            state=store.state();base=state['active']
            if state['pending'] is not None:raise ValueError('Profile update in progress')
            if action=='invoke' and set(request)=={'action','input'}:return profile_job(store,base,'invoke',request['input'])
            if action=='invoke':raise ValueError('Invalid skill invocation')
            store.verified(base);selected=selection(store,base)
            if action=='describe' and set(request)=={'action'}:
                import json as codec
                descriptions={s:codec.loads(asset(store,s,k)[1].split('\n',3)[2][len('description: '):]) for s,k in selected['skills'].items()}
                return {'active':base,**selected,'descriptions':descriptions}
            if action=='read' and set(request)=={'action','skill'} and request['skill'] in selected['skills']:
                return {'instructions':asset(store,request['skill'],selected['skills'][request['skill']])[1]}
            raise ValueError('Unsupported skill or target selector')
    if not store.local_permitted(epoch,gate_dir,panel_uid):raise PermissionError('Profile development is disabled')
    state=store.state();base=state['active']
    if action in ('rule','create','attach'):
        with store.locked():
            if request.get('base')!=base or state!=store.state() or state['pending'] is not None:raise ValueError('Stale or incomplete profile change')
            if not store.local_permitted(epoch,gate_dir,panel_uid):raise PermissionError('Grant expired')
            m=store.verified(base);selected=selection(store,base);pins=selected['skills'];rule=selected['rule']
        # Acquisition and candidate checks do not lock execution of the installed version.
        allowed=lambda:store.local_permitted(epoch,gate_dir,panel_uid)
        if action=='rule' and set(request)=={'action','base','rule'}:rule=request['rule']
        elif action=='create' and set(request)=={'action','base','source'}:
            accepted_index(store);name,key=publish_source(store,request['source'],m['platform'],allowed);pins[name]=key;created=(name,key)
        elif action=='attach' and set(request)=={'action','base','skill','pin'}:
            asset(store,request['skill'],request['pin'])
            if not (accepted_index(store)/request['pin']).is_file():raise ValueError('Skill has not passed checks')
            pins[request['skill']]=request['pin']
        else:raise ValueError('Invalid change fields')
        if not allowed():raise PermissionError('Grant expired')
        target=materialize(store,m['platform'],rule,pins)
        request={'action':'apply','base':base,'candidate':target};action='apply'
    if action=='apply' and set(request)=={'action','base','candidate'}:target=request['candidate']
    elif action=='rollback' and set(request)=={'action','base'}:target=state['previous']
    else:raise ValueError('Unsupported profile action or target selector')
    if request['base']!=base or not target or state['pending'] is not None:raise ValueError('Stale or incomplete profile change')
    checked=profile_job(store,target,'check',{})
    if checked['exit']!=0:raise ValueError('Candidate checks failed; not applied')
    # The same tested immutable bytes are verified again under the selection lock.
    result=store.apply_local(base,target,epoch,gate_dir,panel_uid,lambda k:profile_job(store,k,'probe',{})['exit']==0)
    if created and not result['rolledBack']:mark_tested(store,*created)
    return result


def run_connection():
    import array, socket, stat
    if not stat.S_ISSOCK(os.fstat(0).st_mode):
        return run(json.loads(sys.stdin.buffer.readline(65536)))
    rights=array.array('i')
    blocking=os.get_blocking(0)
    try:
        with socket.socket(fileno=os.dup(0)) as conn:
            conn.settimeout(3)
            data, controls, flags, _=conn.recvmsg(65536,socket.CMSG_SPACE(3*rights.itemsize),socket.MSG_CMSG_CLOEXEC)
            for level, kind, payload in controls:
                if level==socket.SOL_SOCKET and kind==socket.SCM_RIGHTS:
                    rights.frombytes(payload)
            if flags & socket.MSG_CTRUNC:
                raise ValueError('Truncated runner descriptors')
            while data and b'\n' not in data and len(data)<65536:
                block=conn.recv(65536-len(data))
                if not block: break
                data+=block
            if not data.endswith(b'\n') or data.count(b'\n')!=1:
                raise ValueError('Invalid runner frame')
            request=json.loads(data)
            if isinstance(request,dict) and set(request)=={'pi_turn'}:
                if len(rights)!=3 or not all(stat.S_ISFIFO(os.fstat(fd).st_mode) for fd in rights):
                    raise ValueError('Pi requires three existing pipes')
                store=runpy.run_path('/usr/local/lib/pi-project-storage.py')
                plan=store['claim'](request['pi_turn'],action='claim_pi_turn',limit=262144)
                launcher=runpy.run_path('/usr/local/lib/pi-tools/pi-turn-runner.py')
                return {'exit':launcher['launch'](plan,rights,conn)}
            if rights:
                raise ValueError('Unexpected runner descriptors')
            return run(request)
    finally:
        # The duplicate's timeout changes the shared open file description.
        # Restore blocking output for large existing preview and project results.
        os.set_blocking(0,blocking)
        for fd in rights: os.close(fd)


if __name__=='__main__':
    try:out=run_connection()
    except Exception as exc:out={'error':str(exc)[:250] or type(exc).__name__}
    print(json.dumps(out),flush=True)
