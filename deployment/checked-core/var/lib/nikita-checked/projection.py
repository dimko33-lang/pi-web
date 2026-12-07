"""Fixed unit projections for the existing detached updater. Bind selected bytes per unit; never overwrite the host interpreter or worker-owned files."""
from pathlib import Path
import stat
from layout import E,P,T,U,IPC,SINGLES,DIRS,TG_READER,HOST_TAILS
SEALED='/run/nikita-checked-engine'
# The panel review reader belongs to the existing independent verifier, not the bundle it approves.
REVIEW_READER=Path('/var/lib/nikita-checked/candidate')/P.relative_to('/')/'server/core-review.ts'

def mounts(unit,loaded,gen):
 def src(p):return loaded/p.relative_to('/')
 system=[p for p in SINGLES if not src(p).is_symlink()]+[DIRS['native-libs'],*HOST_TAILS]
 if unit=='tg-agent.service':
  fixed=system+[DIRS[k] for k in ('venv','python-lib','node','pi','decoder','math','notes')]+[T,IPC,TG_READER,Path('/usr/local/lib/nikita-salon-history.py'),Path('/usr/local/lib/nikita-salon-piwep.py')]
  fixed += [E/p.name for p in (gen/'code'/E.relative_to('/')).iterdir() if p.is_file() and p.name!='profile_turn.py']  # New import lives in SEALED; no placeholder in the live state directory.
  return [(src(E),SEALED)]+[(src(p),str(p)) for p in fixed]
 if unit=='pi-nikita.service':fixed=system+[DIRS['node'],DIRS['pi'],DIRS['panel-node'],T,P/'public',P/'server',P/'package.json',P/'package-lock.json']
 elif unit=='curvelab-runner@.service':fixed=system+[DIRS['python-lib'],T,Path('/usr/local/lib/curvelab-runner.py'),Path('/usr/local/lib/pi-project-storage.py')]
 else:raise ValueError('Unexpected unit')
 paths=[(src(p),str(p)) for p in fixed]
 if unit=='pi-nikita.service':
  st=REVIEW_READER.lstat()
  if not stat.S_ISREG(st.st_mode) or st.st_uid or st.st_nlink!=1 or st.st_mode&0o022:
   raise ValueError('Unprotected panel review reader')
  paths.append((REVIEW_READER,str(P/'server/core-review.ts')))
 return paths

def unit_text(unit,loaded,gen,credential):
 lines=['[Service]']
 for src,dst in mounts(unit,loaded,gen):
  if not src.exists() or any(c in str(src)+dst for c in '\n\r %:\\'):raise ValueError('Invalid checked mount')
  lines.append('BindReadOnlyPaths='+str(src)+':'+dst)
 if unit=='tg-agent.service':
  lines += ['ExecStart=','ExecStart='+str(E/'venv/bin/python')+' -P -s -B '+str(E/'agent_server.py'),
   'Environment=PYTHONDONTWRITEBYTECODE=1 PYTHONNOUSERSITE=1 PYTHONSAFEPATH=1 PYTHONPATH='+SEALED+':'+str(IPC)+':/run/credentials/tg-agent.service',
   'LoadCredential=config.py:'+str(credential),
   'BindReadOnlyPaths=/var/lib/nikita-checked/bridge_probe.py:/run/nikita-checked-bridge.py',
   'ExecStartPost=/usr/bin/python3 -IBS /run/nikita-checked-bridge.py']
 # The two reviewed unit additions are projected with the corresponding generation, never installed independently.
 extra=gen/'code'/(U/(unit+'.d')/('profile-account.conf' if unit=='tg-agent.service' else 'profile-versions.conf')).relative_to('/')
 if extra.is_file():lines+=['',extra.read_text().rstrip()]
 return '\n'.join(lines)+'\n'
