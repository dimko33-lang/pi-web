"""Publication gate. Compare the exact author preface to current upstream main, not a cached release. Never push."""
import argparse,hashlib,re,subprocess as sp,tarfile
from pathlib import Path
cli=argparse.ArgumentParser();cli.add_argument('worktree',type=Path);cli.add_argument('--commit');cli.add_argument('--archive',type=Path);a=cli.parse_args();git=lambda *v:sp.check_output(['git','-C',str(a.worktree),*v]);remote='https://github.com/dimko33-lang/pi-web.git';ref='refs/heads/main';git('fetch','--quiet','--no-tags',remote,ref);sha=git('rev-parse','FETCH_HEAD').decode().strip();assert sha==git('ls-remote',remote,ref).decode().split()[0],'Upstream changed; retry before publication'
source=git('show',sha+':README.md');separator=b'\n---\n';assert source.count(separator)>=1 and '### Зачем вообще всё это?'.encode() in source.split(separator,1)[0], 'Upstream preface boundary changed; review manually';prefix=source.split(separator,1)[0]+separator
parts=[('worktree',(a.worktree/'README.md').read_bytes())];
if a.commit:parts.append(('candidate commit',git('show',a.commit+':README.md')))
if a.archive:
 with tarfile.open(a.archive) as t:
  ms=[m for m in t if re.fullmatch(r'pi-web-v[0-9]+\.[0-9]+\.[0-9]+(?:-rc\.[0-9]+)?/README\.md',m.name) and m.isfile()];assert len(ms)==1,'Missing or ambiguous package README';parts.append(('release archive',t.extractfile(ms[0]).read()))
for name,data in parts:
 if not data.startswith(prefix):raise SystemExit('Release blocked: '+name+' changes the upstream author preface')
print('PASS exact README preface including separator, upstream='+sha+' sha256='+hashlib.sha256(prefix).hexdigest()+' checked='+','.join(n for n,_ in parts))
