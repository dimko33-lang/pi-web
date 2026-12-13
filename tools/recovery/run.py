"""Installed-test VM only. Synthetic peers, loopback provider, disposable directories."""
import argparse
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess as sp
import sys
import tempfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from check import fixture
from install_config import APP, TG, STATE, VERSION
from prepare import bindings, stage, verify


def run():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--installed-test', required=True, action='store_true')
    parser.parse_args()
    state = Path(STATE)
    if (os.getuid() != 0 or (state/'domain').read_text().strip() != 'piweb.test'
            or (state/'version').read_text().strip() != VERSION
            or any(json.loads((state/'inputs.json').read_bytes())['bindings'].get(k) for k in ('OWNER_ID','PROJECT_PEER','LAB_PEER'))):
        raise SystemExit('Requires a fresh piweb.test VM without account bindings')
    if not os.getenv('PI_TEST_NETNS'):
        os.execvpe('unshare', ['unshare','--net','--',sys.executable,'-B',__file__,'--installed-test'],
                   {'PATH':'/opt/node22/bin:/usr/local/bin:/usr/bin:/usr/sbin:/bin','PI_TEST_NETNS':'1'})
    if [name for _,name in socket.if_nameindex()] != ['lo'] or os.stat('/proc/self/ns/net').st_ino == os.stat('/proc/1/ns/net').st_ino:
        raise SystemExit('Requires isolated networking')
    sp.run(['ip','link','set','lo','up'],check=True)
    manifest, schema = verify()
    with tempfile.TemporaryDirectory(dir='/tmp',prefix='pi-recovery-') as name, tempfile.TemporaryDirectory(dir='/tmp',prefix='curve-runner-test.') as runner:
        tmp = Path(name)
        tree = tmp/'source'
        stage(manifest, bindings(schema,fixture(schema)),tree)
        shared = tree/'usr/local/lib/pi-tools'
        editor = tree/'srv/nikita-projects/curvelab/release-c'
        panel = tree/APP[1:]
        engine = tree/TG[1:]
        env = dict(PATH='/opt/node22/bin:/usr/local/bin:/usr/bin:/bin',HOME=str(tmp/'home'),LANG='C.UTF-8',
                   PLAYWRIGHT_BROWSERS_PATH='/opt/pi-browsers',PYTHONPATH=str(tree/'usr/local/lib/pi-telegram'),PYTHONDONTWRITEBYTECODE='1',PI_SKIP_VERSION_CHECK='1')
        def test(*args, cwd=tmp, timeout=160):
            sp.run(args, cwd=cwd,check=True,env=env,timeout=timeout)
        for f in HERE.glob('test_*'):
            if f.is_file():shutil.copyfile(f,tmp/f.name)
        for f in engine.glob('*.py'):
            if f.name!='config.py':shutil.copyfile(f,tmp/f.name)
        for f in (engine/'agent_tools.ts',shared/'task_memory.py',shared/'host.ts',shared/'browser.ts',shared/'registry.ts',shared/'policy.json'):
            shutil.copyfile(f,tmp/f.name)
        (tmp/'node_modules').symlink_to('/opt/pi-web-runtime/node_modules')
        (tmp/'home').mkdir()
        python=TG+'/venv/bin/python'
        test(python,'-B','test_memory.py')
        test(python,'-B','test_real.py')
        for f in ('test_exam.py','exam.mjs'):
            shutil.copyfile(HERE/f,editor/f)
        shutil.copyfile(shared/'task_memory.py',editor/'task_memory.py')
        (editor/'node_modules').symlink_to('/opt/curvelab-editor/node_modules')
        test(python,'-B','test_exam.py',cwd=editor)
        (panel/'node_modules').symlink_to(APP+'/node_modules')
        (panel/'data').mkdir()
        shutil.copyfile(HERE/'test_web.mjs',panel/'test_web.mjs')
        test('node','--import','tsx','test_web.mjs',cwd=panel)
        test('node','test_panel.mjs',str(panel))
        for f in (HERE/'test_runner.py',engine/'agent_runtime.py',tree/'usr/local/lib/curvelab-runner.py',shared/'task_memory.py'):
            shutil.copyfile(f,Path(runner)/f.name)
        test(python,'-B','test_runner.py',cwd=runner)


if __name__=='__main__':run()
