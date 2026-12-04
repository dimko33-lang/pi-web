"""Fixed independent site adapter for nikita-restart.service. No paths/commands are accepted from the panel."""
import contextlib,hashlib,http.client,json,os,pwd,re,shutil,socket,stat,struct,subprocess,sys,tempfile,time
from pathlib import Path
from layout import HERE,E,P,T,U,STORE,DIRS,entries,read_tar,version_store,materialize,audit_payload,sha,v
from projection import unit_text,mounts
import boot_select as boot
CONTROL=Path('/var/lib/nikita-checked');REVIEW=Path('/run/pi-core-review');DECISIONS=Path('/run/pi-core-decisions');CRED=CONTROL/'private/config.py';UNITS=('curvelab-runner@.service','pi-nikita.service','tg-agent.service');MANAGED='98-nikita-checked.conf'

def command(*args,timeout=45):return subprocess.check_output(args,text=True,timeout=timeout,stdin=subprocess.DEVNULL).strip()
def prop(unit,key):return command('/usr/bin/systemctl','show',unit,'-p',key,'--value')
def pair():return json.loads((HERE/'pair.json').read_bytes())
def launch_id():return v.digest({n:sha(HERE/n) for n in ('site_update.py','projection.py','layout.py','portal.py','checked_restart_entry.py','updater.conf','boot_select.py','bridge_probe.py','boot-guard.conf','nikita-checked-boot.service','nikita-restart.path','candidate/usr/local/lib/pi-tools/checked_versions.py')})
def root_directory(p):
 for parent in (p,*p.parents):
  s=parent.lstat();assert stat.S_ISDIR(s.st_mode) and s.st_uid==0 and not s.st_mode&0o022,parent

def atomic(path,content,mode=0o644):
 root_directory(path.parent);fd,name=tempfile.mkstemp(dir=path.parent)
 try:
  with os.fdopen(fd,'wb') as f:f.write(content);os.fchmod(f.fileno(),mode);f.flush();os.fsync(f.fileno())
  os.replace(name,path);v.sync_directory(path.parent)
 finally:Path(name).unlink(missing_ok=True)

def quiet():
 for u in ('tg-agent.service','pi-nikita.service','nikita-web.service'):
  if prop(u,'ActiveState')!='active':return False
  pid=prop(u,'MainPID');cg=prop(u,'ControlGroup');assert cg.startswith('/') and '..' not in cg
  for process in set((Path('/sys/fs/cgroup')/cg.lstrip('/')/'cgroup.procs').read_text().split())-{pid}:
   if u!='pi-nikita.service':return False
   try:
    left,right=(Path('/proc')/process/'stat').read_text().rsplit(')',1)
    if not left.endswith('(esbuild') or right.split()[1]!=pid:return False
   except FileNotFoundError:return False
 if command('/usr/bin/systemctl','list-units','--plain','--no-legend','--state=running','curvelab-runner@*.service'):return False
 if any(Path('/var/lib/pi-browser-admin/jobs').iterdir()):return False
 recent=command('/usr/bin/journalctl','-u','tg-agent','--since','35 seconds ago','-o','cat','--no-pager')
 return not re.search(r'Telegram model selection|Reply delivered source_id=|Name-address candidate|Pi turn user=|SetTyping chat=',recent)

def physical(key):return CONTROL/'payload'/v.require_id(key)
def drop(u):return U/(u+'.d')/MANAGED

def confs(key):
 gen=version_store().root/'generations'/key
 return {u:unit_text(u,physical(key),gen,CRED).encode() for u in UNITS}

def bootstrap_cache(key):
 # Prepare once, in a protected installation staging area, never in the transaction or a worker.
 path=CONTROL/'projections'/key;path.mkdir(parents=True,exist_ok=False);cfg=confs(key)
 for u,b in cfg.items():atomic(path/u,b)
 atomic(path/'sha256.json',json.dumps({u:hashlib.sha256(b).hexdigest() for u,b in cfg.items()}).encode())

def check_loaded_config(key):
 cfg=confs(key);assert boot.data(boot.EARLY/boot.READY)==('NIKITA_CHECKED_GENERATION='+key+'\n').encode()
 for u,b in cfg.items():
  p=boot.EARLY/(u+'.d')/boot.CONF;assert boot.data(p)==b
  unit=u.replace('@.service','@nikita-checked-probe.service');files=prop(unit,'DropInPaths').split();assert str(p) in files and str(drop(u)) in files,(unit,files,str(p),str(drop(u)))
  assert prop(unit,'NeedDaemonReload')=='no'

def verify_boot():
 # No service restarts or journal commit in this dependency: consumers must not wait for their own health probe.
 s=version_store();state=s.state();key=state['pending']['before'] if state['pending'] else state['active']
 if boot.current()=='unattached':
  assert not state['pending'] and state['previous'] is None and key==pair()['base'] and not any((s.root/'spent').iterdir())
  assert boot.data(boot.EARLY/boot.READY)==b'NIKITA_CHECKED_GENERATION=unattached\n'
  for u in UNITS:assert not (boot.EARLY/(u+'.d')/boot.CONF).exists()
  return {'admitted':'unattached'}
 s.verified(key);audit_payload(key,physical(key));check_loaded_config(key);return {'admitted':key}

def select_inputs(state,key):
 # This boot's explicitly armed trial is transient. At cold manager start, a pending transaction means BEFORE.
 intent=boot.ARM;intent.parent.mkdir(mode=0o700,exist_ok=True);root_directory(intent.parent);p=state['pending']
 if p and key==p['after'] and state['active']==key:
  atomic(intent,json.dumps({'boot':Path('/proc/sys/kernel/random/boot_id').read_text().strip(),'target':key,'before':p['before']}).encode(),0o600)
 elif (p and key==p['before']) or (not p and key==state['active']):intent.unlink(missing_ok=True)
 else:raise ValueError('Projection outside selected transition')

def project(key):
 s=version_store();s.verified(key);audit_payload(key,physical(key));select_inputs(s.state(),key)
 command('/usr/bin/systemctl','daemon-reload');check_loaded_config(key);command('/usr/bin/systemctl','restart','pi-nikita.service','tg-agent.service',timeout=120)
 return live_probe(key)

def live_probe(key):
 root=physical(key);gen=version_store().root/'generations'/key
 deadline=time.monotonic()+50;last='startup'
 while time.monotonic()<deadline:
  try:
   for u in ('pi-nikita.service','tg-agent.service'):
    last=u+': loaded mounts';pid=int(prop(u,'MainPID'));assert pid>1;proc=Path('/proc')/str(pid);assert (proc/'exe').samefile(root/('usr/bin/python3.12' if u=='tg-agent.service' else 'opt/node22/bin/node'))
    ro={line.split()[4] for line in (proc/'mountinfo').read_text().splitlines() if 'ro' in line.split()[5].split(',')};assert all((proc/'root'/dst.lstrip('/')).samefile(src) and dst in ro for src,dst in mounts(u,root,gen))
   last='Telegram startup records';tgpid=int(prop('tg-agent.service','MainPID'));log=command('/usr/bin/journalctl','-u','tg-agent.service','_PID='+str(tgpid),'--no-pager','-o','cat');assert 'Runtime=pi-private-sessions' in log and 'LightCone polling ready' in log
   # A 0600 socket intentionally denies this capability-limited UID 0. PID 1 runs the fixed protocol probe as the socket owner, and only admits a successful post-start job.
   last='bridge post-start result';post=prop('tg-agent.service','ExecStartPost');assert re.search(r'argv\[\]=/usr/bin/python3 -IBS /run/nikita-checked-bridge\.py ; ignore_errors=no ;[^}]*code=exited ; status=0',post),post
   proc=Path('/proc')/str(tgpid);assert (proc/'root/run/nikita-checked-bridge.py').samefile(HERE/'bridge_probe.py');s=(E/'agent-bridge.sock').lstat();assert stat.S_ISSOCK(s.st_mode) and s.st_uid==pwd.getpwnam('pi-nikita').pw_uid and stat.S_IMODE(s.st_mode)==0o600
   assert prop('tg-agent.service','ActiveState')=='active' and int(prop('tg-agent.service','MainPID'))==tgpid
   last='panel HTTP probe';conn=http.client.HTTPConnection('127.0.0.1',5670,timeout=2);conn.request('GET','/api/telegram/accounts');assert conn.getresponse().status==401;conn.close();return True
  except (OSError,ValueError,AssertionError,subprocess.SubprocessError):time.sleep(1)
 print('Checked health not confirmed:',last,file=sys.stderr,flush=True);return False

def baseline():
 from portal import files
 s=version_store();a=pair()['base'];gen=s.root/'generations'/a;portal=files()
 for p in (gen/'code').rglob('*'):
  if p.is_file():
   actual=Path('/')/p.relative_to(gen/'code');assert not actual.is_symlink() and actual.is_file() and sha(actual)==sha(p),actual
 for row in json.loads((HERE/'source-draft.json').read_bytes())['changes']:
  p=Path(row['path']);assert row['before'] is not None or p in portal or not os.path.lexists(p),p
 # The runtime must still be the one inventoried. Check bytes too, not just packages/mtime or running PIDs.
 expected={str(p.relative_to(gen/'code')) for p in (gen/'code').rglob('*') if p.is_file()};actual={str(p).lstrip('/') for p in set(entries())|set(portal)};assert expected==actual, 'Live source member list changed'
 for arc in sorted((gen/'environment').glob('*.tar*')):
  names=set()
  with read_tar(arc) as t:
   for m in t:
    f=Path('/')/m.name;names.add(f);st=f.lstat()
    if m.issym():assert stat.S_ISLNK(st.st_mode) and os.readlink(f)==m.linkname,f
    elif m.isdir():assert stat.S_ISDIR(st.st_mode),f
    else:
     assert stat.S_ISREG(st.st_mode) and bool(st.st_mode&0o111)==bool(m.mode&0o111),f
     with os.fdopen(os.open(f,os.O_NOFOLLOW|os.O_RDONLY),'rb') as src,t.extractfile(m) as want:assert hashlib.file_digest(src,'sha256').digest()==hashlib.file_digest(want,'sha256').digest(),f
  name=arc.name.split('.')[0]
  if name in DIRS:
   root=DIRS[name];assert names=={root,*root.rglob('*')},'Live dependency member list changed: '+name
 assert all(boot.data(drop(u))==boot.data(HERE/'boot-guard.conf') for u in UNITS),'Boot interlock missing or changed'
 assert boot.data(Path('/etc/systemd/system-generators/nikita-checked'))==boot.data(HERE/'boot_select.py')
 assert boot.data(U/'nikita-checked-boot.service')==boot.data(HERE/'nikita-checked-boot.service')
 assert boot.data(drop('nikita-restart.service'))==boot.data(HERE/'updater.conf')
 assert boot.data(U/'nikita-restart.path')==boot.data(HERE/'nikita-restart.path')
 for u in ('nikita-restart.service','nikita-restart.path'):assert command('/usr/bin/systemctl','is-enabled',u)=='enabled'
 assert prop('nikita-restart.path','ActiveState')=='active'
 assert prop('nikita-checked-boot.service','ActiveState')=='active'
 for unit in (*UNITS,'nikita-restart.service'):
  u=unit.replace('@.service','@nikita-checked-probe.service');assert 'nikita-checked-boot.service' in prop(u,'After').split() and 'nikita-checked-boot.service' in prop(u,'Requires').split()
 for key in pair().values():
  cfg=confs(key);cache=CONTROL/'projections'/key;assert all(boot.data(cache/u)==b for u,b in cfg.items()) and json.loads(boot.data(cache/'sha256.json'))=={u:hashlib.sha256(b).hexdigest() for u,b in cfg.items()}
 # The private config copy is not evidence and is never returned to the UI. Fail on any intervening private change.
 assert sha(E/'config.py')==sha(CRED),'Private runtime config changed'

def dispatch(s,review,decisions,panel_uid,load,check_base):
 state=s.state()
 if state['pending']:return s.recover(load)
 r=json.loads(v.attested_file(review/'pending.json',s.writer_uid,48000));rid=v.digest(r)
 # Check authority evidence before any expensive deployment work, consume it atomically in apply_core.
 if not (decisions/(rid+'.ok')).exists():raise PermissionError('No owner approval')
 if r.get('launcher')!=launch_id() or {'base':r.get('base'),'target':r.get('target')}!=pair():raise ValueError('Reviewed launcher or versions changed')
 check_base();return s.apply_core(r['base'],r['target'],review,decisions,panel_uid,load)

def main():
 if os.geteuid()!=0 or HERE!=CONTROL:raise PermissionError('Protected deployment path required')
 root_directory(CONTROL);s=version_store();panel=pwd.getpwnam('pi-browser').pw_uid
 if not s.state()['pending']:
  try:pending=json.loads(v.attested_file(REVIEW/'pending.json',s.writer_uid,48000))
  except FileNotFoundError:return {'status':'No pending review'}
  if not (DECISIONS/(v.digest(pending)+'.ok')).exists():return {'status':'Awaiting owner approval'}
 def ready():
  if not quiet():raise RuntimeError('Busy: no change')
  baseline()
  for key in pair().values():audit_payload(key,physical(key))
  if not quiet():raise RuntimeError('Busy: no change')
 def load(key):
  # After a cold boot the guarded consumers may already be healthy on BEFORE. Confirm rather than restart them.
  st=s.state();p=st['pending']
  if p and key==p['before']:
   try:
    check_loaded_config(key)
    if live_probe(key):return True
   except (OSError,ValueError,AssertionError,subprocess.SubprocessError):pass
  return project(key)
 result=dispatch(s,REVIEW,DECISIONS,panel,load,ready);v.put(s.root/'result.json',result);return result
