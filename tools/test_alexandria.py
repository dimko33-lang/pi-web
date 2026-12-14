"""Offline synthetic check. --full needs Python 3.12 with pymorphy3, Russian dicts and SQLite >=3.55."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
from content_boundary import check_public_path
from install_config import new_instance
from prepare import bindings, stage, verify


def refused(fn):
    try:
        fn()
    except (ValueError, PermissionError):
        return
    raise AssertionError('Expected rejection')


def full(shelf, temp):
    demo=temp/'demo'; demo.mkdir(mode=0o700)
    def ask(uid):
        return subprocess.run([sys.executable,'-IB',shelf/'worker.py'],cwd=demo,
            input=f'{uid}\n{{"operation":"status"}}\n',text=True,capture_output=True,timeout=60)
    for _ in range(2):
        reply=ask(42)
        if reply.returncode:raise RuntimeError(reply.stderr)
        ready,report=map(json.loads,reply.stdout.splitlines())
        assert ready['ready'] and ready['indexed']==1872 and report['coverage']['known_gap_count']==0
    assert ask(43).returncode!=0
    sys.path.insert(0,str(shelf))
    import room_index as idx, room_features as features, room_research as research
    group=idx.catalog
    group.DATA=temp/'state'; group.DATA.mkdir(mode=0o700)
    raw=json.dumps(dict(type='public_supergroup',id=2012345678,messages=[
        dict(type='message',id=1,date_unixtime='1700000000',text=['Test ',{'type':'bold','text':'one'}],from_id='user42',**{'from':'Alice'}),
        dict(type='message',id=2,date_unixtime='1700000001',text='Test two',from_id='user43',reply_to_message_id=1,**{'from':'Bob'})
    ])).encode()
    slot=group.ROOM._replace(revision=hashlib.sha256(raw).hexdigest())
    refused(lambda:idx.validated(raw+b' ',slot))
    refused(lambda:idx.validated(raw,slot._replace(peer=slot.peer-1)))
    refused(lambda:idx.validated(raw,slot._replace(kind='private_supergroup')))
    doc=idx.validated(raw,slot)
    assert doc['messages'][0]['text']=='Test one'
    assert idx.build_index(doc,slot,slot.index)==2
    features.build_features(doc,slot,slot.index,slot.seed)
    # Only the synthetic fixture has a registry in this child process.
    group.GROUPS={slot.peer:slot}
    scope='a'*64
    def query(op,**kwargs):
        db=idx.sqlite3.connect(':memory:',uri=True)
        try:
            request=dict(operation=op,peer=slot.peer,since=0,**kwargs)
            return research.Catalog(db,request).query(request)
        finally:db.close()
    assert query('archive_status')['archive']['indexed']==2
    assert query('archive_set',scope=scope,action='save',name='example')['index_matches']==2
    assert query('archive_set',scope=scope,action='bookmark',selection='example',bookmark=1)['bookmark']==1
    assert query('archive_set',scope='b'*64,action='list')['sets']==[]
    assert query('archive_set',scope=scope,action='list')['sets'][0]['bookmark']==1
    assert [row[0] for row in query('archive_search',scope=scope,selection='example',earliest=True,resume=True)['hits']]==[2]
    print('Meridian first use/reopen, mismatched owner, export boundaries, two indexes, scoped bookmark and resume: OK')


def main():
    # Match the private SQLite workers, including creation of the studies database.
    os.umask(0o077)
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--full',action='store_true');args=parser.parse_args()
    m,schema=verify()
    for n in ('room.sqlite3','room.sha256','result.json','vendor/unexpected.py','message.txt'):
        refused(lambda:check_public_path('opt/nikita-alexandria/'+n))
    with tempfile.TemporaryDirectory() as d:
        temp=Path(d).resolve()
        for name,override in [('fresh',{}),('bound',{'PROJECT_PEER':str(10**12+2012345678),'LC_PEER':str(10**12+2098765432)})]:
            tree=temp/name
            stage(m,bindings(schema,new_instance('test.invalid',override)['bindings']),tree)
            shelf=tree/'opt/nikita-alexandria'
            registry=runpy.run_path(str(shelf/'group_catalog.py'))
            assert not registry['GROUPS']
            for k in ('ROOM','LIGHTCONE'):
                slot=registry[k];assert not slot.revision
                refused(lambda:registry['source'](slot.peer))
            assert not list(shelf.glob('*.sqlite*'))
        print('No automatic group enrollment, no live database in distribution: OK')
        if args.full: full(shelf,temp)


if __name__=='__main__':main()
