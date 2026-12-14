"""Offline builder. Pipe one registered group object on stdin in an empty private staging directory."""
import os,sys,time
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
import room_index as idx,room_features as features

def main():
    os.umask(0o077)
    if len(sys.argv)!=2 or sys.argv[1] not in ('room','lightcone'):
        raise SystemExit('Expected slot: room or lightcone')
    source=idx.catalog.ROOM if sys.argv[1]=='room' else idx.catalog.LIGHTCONE
    if source.peer >= -(10**12) or not source.revision:
        raise ValueError('Provide a bound peer and a trusted SHA-256 before building')
    root=Path.cwd()
    if root in (idx.catalog.ROOT,idx.catalog.DATA):raise ValueError('Stage offline only')
    index=root/source.index.name;seed=root/source.seed.name
    for p in (index,seed):
        idx.check_private(p)
        if p.exists():raise FileExistsError(p)
    start=time.monotonic()
    doc=idx.validated(sys.stdin.buffer.read(),source)
    print(source.key,'validated events',len(doc['messages']),flush=True)
    n=idx.build_index(doc,source,index)
    print('postings',n,'elapsed',round(time.monotonic()-start),flush=True)
    features.build_features(doc,source,index,seed)
    print('complete',source.key,'elapsed',round(time.monotonic()-start),flush=True)

if __name__=='__main__':main()
