"""Selective validation exercise. The repeatable experiment is owned by this test, never by a journal command."""
import asyncio, json, os, shlex, signal, subprocess, sys, tempfile
from pathlib import Path
import task_memory as m
HERE=Path(__file__).resolve().parent
FILE=Path('project/curvelab.html')
ORIGINAL=HERE/FILE
PROJECT='curvelab_command'

def check(root,*tests):
    env=os.environ.copy()
    return json.loads(subprocess.check_output(['node',str(HERE/'exam.mjs'),str(root/FILE),*tests],env=env,timeout=22))

def subject(root,previous=None):
    async def restore():return True
    async def read(script):
        # Execute the real broker's fixed reader with its test mount substituted. No shell.
        argv=shlex.split(script);assert argv[:3]==['python3','-ISBc',m.READER]
        argv[2]=argv[2].replace("'/project'",repr(str(root)))
        return {'exit':0,'output':subprocess.check_output(argv,text=True)}
    async def dispatch(action,params):
        assert action==PROJECT
        return await read(params['command'])
    job=m.Task(m.Store(root/'checkpoints'),'test-only',500,'test generated audit',live_check=lambda:True,restore=restore,
               previous=previous,project=PROJECT,configuration='offline-A',inspect_source=read)
    async def tool(cmd):return await job.tool(PROJECT,{'command':cmd},dispatch)
    return job,tool

async def before(root):
    job,tool=subject(root);job.begin()
    result=check(root,'angles','wheel');x=result['angles'];w=result['wheel']
    assert len(set(x['costs']))==1 and len(set(x['reference']))>1
    assert w==[[80,1000],[84,1000],[88,1000]]
    for spec in ['3744:3756','2468:2483','3939:3947']:await tool('@read '+str(FILE)+' '+spec)
    await tool('@checkpoint [1,2,3] Historical angle defect. '+json.dumps(x))
    await tool('@read '+str(FILE)+' 8268:8303')
    await tool('@checkpoint [5] Historical hidden-circle defect. '+json.dumps(w))
    print('BEFORE',result,flush=True)
    os.kill(os.getpid(),signal.SIGKILL)

async def after(root):
    row=m.Store(root/'checkpoints').find('test-only',None);assert row['state']=='interrupted'
    job,tool=subject(root,row);job.begin();await job.revalidate()
    assert job.validity[1]=='range changed' and job.validity[4]=='recheck',job.validity
    assert job.validity[5]=='file changed outside range' and job.validity[6]=='inputs unchanged',job.validity
    assert job.data['verification']['recheck']==[1,4]
    assert 'Historical hidden-circle defect' in job.context()
    old=job.recall(4)
    # Explicit, isolated test harness only. A resumed model cannot run shell commands.
    approved={4:'angles',6:'wheel'}
    selected=[approved[i] for i in job.data['verification']['recheck'] if i in approved]
    assert selected==['angles']
    result=check(root,*selected);x=result['angles'];assert x['costs']==x['reference'] and len(set(x['costs']))>1
    await tool('@read '+str(FILE)+' 3744:3756')
    await tool('@checkpoint [7,2,3] Updated angle inputs now agree with numeric reference. '+json.dumps(x))
    job.finish('completed');assert job.recall(4)==old and 'Updated angle' in job.recall(8)['evidence']
    print('AFTER',result);print('PASS SIGKILL, two defects in one file, range change, dependent finding stale, independent test not rerun, both versions retained')

if __name__=='__main__':
    if len(sys.argv)>1:asyncio.run(before(Path(sys.argv[1])))
    source=ORIGINAL.read_bytes()
    with tempfile.TemporaryDirectory() as d:
        root=Path(d).resolve();copy=root/FILE;copy.parent.mkdir();copy.write_bytes(source)
        status=subprocess.run([sys.executable,'-B',__file__,str(root)]);assert status.returncode==-signal.SIGKILL
        old='return { ...obj, angle: ang };';assert copy.read_text().count(old)==1
        copy.write_text(copy.read_text().replace(old,'return { ...obj, angleIn: ang, angleOut: ang };'))
        asyncio.run(after(root))
    assert ORIGINAL.read_bytes()==source
