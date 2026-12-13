"""Exercise only a disposable mount with dummy dependencies. No production socket or lock."""
import asyncio, ast, json, os, secrets, socket, subprocess, time
from pathlib import Path
import task_memory as m

p=Path.cwd();assert p.name.startswith('curve-runner-test.') and p.parent==Path('/tmp')
work=p/'work';work.mkdir();os.chown(work,1000,1000)
(work/'README.md').write_text('sample\nline-two\n');(work/'README.md').chmod(0o644)
(p/'deps').touch();(p/'relay.cjs').touch();(p/'relay.cjs').chmod(0o644)
name='lifeline-'+secrets.token_hex(5)+'-'
code=(p/'curvelab-runner.py').read_text().replace('/srv/nikita-projects/curvelab',str(p)).replace('/run/curvelab-deps.sock',str(p/'deps')).replace('/usr/local/lib/curvelab-relay.cjs',str(p/'relay.cjs')).replace("open('/run/'+project+", "open('"+str(p)+"/'+project+").replace('os.path.ismount(root)','root=='+repr(str(p))).replace("project+'-work-'",repr(name))
assert '/srv/nikita-projects/curvelab' not in code and "open('/run/'+project+" not in code
(p/'test-libs').mkdir()
code=code.replace('/srv/nikita-projects/nikita',str(p))
assert '/srv/nikita-projects/' not in code
(p/'test-run.py').write_text(code)
module=ast.parse((p/'agent_runtime.py').read_text())
method=next(item for cls in module.body if isinstance(cls,ast.ClassDef) and cls.name=='Runtime' for item in cls.body if getattr(item,'name','')=='project_request')
exec(compile(ast.Module(body=[method],type_ignores=[]),'agent_runtime.py','exec'))
async def request(cmd,when=None,legacy=False,room=False):
    listen=socket.socket(socket.AF_UNIX);addr=str(p/'test.sock');listen.bind(addr);listen.listen();listen.setblocking(False)
    event=asyncio.Event();task=asyncio.create_task(project_request(None,{'command' if legacy else 'nikita_job' if room else 'curve_job':cmd},address=addr,cancel=None if legacy else event))
    sock,_=await asyncio.get_running_loop().sock_accept(listen);sock.setblocking(True)
    proc=await asyncio.create_subprocess_exec('/usr/bin/python3','-I','test-run.py',stdin=sock,stdout=sock)
    sock.close();listen.close();Path(addr).unlink()
    if when=='running':
        for i in range(90):
            if (work/'active').exists():break
            await asyncio.sleep(.05)
        assert (work/'active').exists(), 'test command did not start'
    if when:event.set()
    try:
        return await asyncio.wait_for(task,18)
    finally:
        await asyncio.wait_for(proc.wait(),10)
        assert not subprocess.check_output(['docker','ps','-aq','--filter','name='+name]).strip(), 'leftover container'
async def test():
    assert (await request('printf legacy',legacy=True))['output']=='legacy'
    normal=await request('printf normal; echo test-error >&2; exit 17');print('normal',normal,flush=True)
    assert normal['exit']==17 and normal['output']=='normal' and 'test-error' in normal['stderr']
    for room in (False,True):
        read=await request(m.read_command('README.md 2:2'),room=room);assert read['output'].endswith('2: line-two\n') and m.signature(read),read
    assert (await request('test ! -e /run/deps.sock && test ! -f /relay.cjs && echo room',room=True))['output']=='room\n'
    result=await request('touch active; sleep 6; touch late','running',room=True)
    assert result['cancelled'] and not (work/'late').exists();(work/'active').unlink()
    print('PASS Room supervised cleanup, no CurveLab dependency relay',flush=True)
    print('PASS legacy, supervised exit/status/stderr, restricted source reader',flush=True)
    result=await request('touch late','early');assert result['cancelled'] and not (work/'late').exists()
    print('PASS cancel while creating container, no work started',flush=True)
    result=await request('touch active; sleep 6; touch late','running');assert result['cancelled'] and not (work/'late').exists()
    print('PASS cancellation via actual broker -> real container gone before confirmation',flush=True)
    try:await request('@check')
    except ValueError as exc:assert 'Not a cancellable command' in str(exc)
    else:raise AssertionError('Expected rejection before release path')
    print('PASS no release verbs through supervised runner',flush=True)
try:asyncio.run(test())
finally:
    for c in subprocess.check_output(['docker','ps','-a','--format','{{.Names}}','--filter','name='+name]).decode().splitlines():
        if c.startswith(name):subprocess.run(['docker','rm','-f',c])
