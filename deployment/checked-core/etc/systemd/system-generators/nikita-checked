#!/usr/bin/python3 -IBS
"""systemd generator: publish only complete cached unit projections. No service, network, candidate imports or durable writes."""
import hashlib,json,os,re,stat,sys,tempfile
from pathlib import Path
CONTROL=Path('/var/lib/nikita-checked');ARM=Path('/run/nikita-checked-switch/intent.json');EARLY=Path('/run/systemd/generator.early');READY='nikita-checked-ready.env';CONF='99-nikita-generation.conf';UNITS=('curvelab-runner@.service','pi-nikita.service','tg-agent.service')
def directory(p):
 for d in (p,*p.parents):
  st=d.lstat()
  if not stat.S_ISDIR(st.st_mode) or st.st_uid!=0 or st.st_mode&0o022:raise ValueError('Untrusted directory')
def data(p,limit=200000):
 directory(p.parent);fd=os.open(p,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
 with os.fdopen(fd,'rb') as f:
  st=os.fstat(fd)
  if not stat.S_ISREG(st.st_mode) or st.st_uid or st.st_nlink!=1 or st.st_mode&0o022 or st.st_size>limit:raise ValueError('Untrusted record')
  b=f.read(limit+1)
  if len(b)>limit:raise ValueError('Oversized record')
  return b
def key(x):
 if not isinstance(x,str) or not re.fullmatch('[0-9a-f]{64}',x):raise ValueError('Invalid generation')
 return x
def choose(base,state,arm,boot):
 if set(base)!={'base','target'} or key(base['base'])==key(base['target']):raise ValueError('Invalid pair')
 if set(state)!={'active','previous','pending'} or key(state['active']) not in base.values():raise ValueError('Invalid selection')
 prev=state['previous'];p=state['pending'];active=state['active']
 if prev is not None:key(prev)
 if p is None:return active
 if set(p)!={'before','after','prior'} or p['before']!=base['base'] or p['after']!=base['target']:raise ValueError('Invalid pending pair')
 if p['prior'] is not None:key(p['prior'])
 if (active,prev) not in ((p['after'],p['before']),(p['before'],p['prior'])):raise ValueError('Invalid pending selection')
 return p['after'] if active==p['after'] and arm=={'boot':boot,'target':active,'before':p['before']} else p['before']
def current():
 try:arm=json.loads(data(ARM))
 except FileNotFoundError:arm=None
 store=CONTROL/'versions/core';spent=store/'spent';directory(spent)
 # Fresh installation has the protected control plane but no attested pair yet.
 # An incomplete pair or a missing selected generation is not a fresh installation.
 pair_file=CONTROL/'pair.json';state_file=store/'selection.json'
 if not os.path.lexists(pair_file) and not os.path.lexists(state_file):
  directory(store/'generations')
  if arm is not None or any(spent.iterdir()) or any((store/'generations').iterdir()):raise ValueError('Missing checked selection')
  return 'unattached'
 pair=json.loads(data(pair_file));state=json.loads(data(state_file));result=choose(pair,state,arm,Path('/proc/sys/kernel/random/boot_id').read_text().strip())
 # A prepared review is not activation authority. Until the verifier consumes the first owner decision, keep original host entry points and mounts, including on reboot.
 if state=={'active':pair['base'],'previous':None,'pending':None} and not any(spent.iterdir()):return 'unattached'
 return result
def render(out,key_,emit):
 # Validate all bytes before the first output. Each consumer requires the shared env file unconditionally.
 if key_=='unattached':
  emit(out/READY,b'NIKITA_CHECKED_GENERATION=unattached\n');return
 cache=CONTROL/'projections'/key(key_);manifest=json.loads(data(cache/'sha256.json'));blobs={u:data(cache/u) for u in UNITS}
 if manifest!={u:hashlib.sha256(b).hexdigest() for u,b in blobs.items()}:raise ValueError('Incomplete projection')
 for u,b in blobs.items():
  d=out/(u+'.d');d.mkdir(mode=0o755,exist_ok=True);directory(d);emit(d/CONF,b)
 emit(out/READY,('NIKITA_CHECKED_GENERATION='+key_+'\n').encode())
def emit(path,b):
 if os.path.lexists(path):raise ValueError('Unexpected previous generator output')
 fd,n=tempfile.mkstemp(prefix='.new-',dir=path.parent)
 try:
  with os.fdopen(fd,'wb') as f:f.write(b);os.fchmod(f.fileno(),0o644)
  os.replace(n,path)
 finally:Path(n).unlink(missing_ok=True)
def main():
 if len(sys.argv)!=4 or Path(sys.argv[2])!=EARLY or os.geteuid()!=0:raise ValueError('System manager generator only')
 directory(EARLY);render(EARLY,current(),emit)
if __name__=='__main__':main()
