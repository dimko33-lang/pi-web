"""Private import path for the Alexandria subprocesses only (Ubuntu 24.04, CPython 3.12)."""
import hashlib
from pathlib import Path
import tarfile
import tempfile

PYTHON_URL = ('https://github.com/astral-sh/python-build-standalone/releases/download/20261211/'
              'cpython-3.12.16%2B20261211-x86_64-unknown-linux-gnu-install_only_stripped.tar.gz')
PYTHON_SHA = 'cd332a11067f6b347839bc5f88a350b0bc00437a1e1db7629d66e03a7d4fba56'
MODULE = '_sqlite3.cpython-312-x86_64-linux-gnu.so'
MODULE_SHA = '8a0e109e318487e1c38f1ab292a8fc7845fad4a78e032221494071b283beb40a'
WHEELS = '''pymorphy3==2.0.6 --hash=sha256:0254317c02ce3ea17e080b7fc9d675e44662b3a5296bae68605b7a41d25b36c3
pymorphy3-dicts-ru==2.4.417150.4580142 --hash=sha256:718bac64c73c10c16073a199402657283d9b64c04188b694f6d3e9b0d85440f4
dawg2-python==0.9.0 --hash=sha256:4fab6fc097bd176cd783cd8421b757348ea5a460789e53b0f6bb64831380bab5
typing-extensions==4.16.0 --hash=sha256:481caa481374e813c1b176ada14e97f1f67a4539ce9cfeb3f350d78d6370c2e8
'''


def sqlite_payload(archive):
    if hashlib.sha256(archive.read_bytes()).hexdigest() != PYTHON_SHA:
        raise ValueError('Alexandria: CPython archive checksum mismatch')
    with tarfile.open(archive, 'r:gz') as t:
        prefix = 'python/lib/python3.12/'
        module = t.extractfile(prefix+'lib-dynload/'+MODULE).read()
        license_text = t.extractfile(prefix+'LICENSE.txt').read()
    if hashlib.sha256(module).hexdigest() != MODULE_SHA:
        raise ValueError('Alexandria: SQLite extension checksum mismatch')
    return module, license_text


def install(run, telegram, state):
    shelf = Path('/opt/nikita-alexandria')
    vendor = shelf/'vendor'
    python = telegram+'/venv/bin/python'
    if vendor.is_symlink():
        raise ValueError('Unexpected Alexandria vendor link')
    if not vendor.exists():
        with tempfile.TemporaryDirectory(dir=shelf) as tmp:
            folder = Path(tmp)
            archive = folder/'python.tar.gz'
            run('curl','-q','--proto','=https','--proto-redir','=https','-fsSL','--retry','3',PYTHON_URL,'-o',archive)
            module, license_text = sqlite_payload(archive)
            lock = state/'alexandria.lock'
            lock.write_text(WHEELS)
            target = folder/'vendor'
            run(python,'-IB','-m','pip','install','--no-input','--no-compile','--no-deps','--only-binary=:all:',
                '--require-hashes','--target',target,'-r',lock)
            (target/MODULE).write_bytes(module)
            (target/'PYTHON-LICENSE.txt').write_bytes(license_text)
            run('chown','-R','root:pi-nikita',target)
            run('chmod','-R','u+rwX,g+rX,g-w,o-rwx',target)
            target.rename(vendor)
    if hashlib.sha256((vendor/MODULE).read_bytes()).hexdigest() != MODULE_SHA:
        raise ValueError('Unexpected Alexandria runtime')
    # Verify the same isolated interpreter, module search order and service UID as the reader.
    run('runuser','-u','pi-nikita','--',python,'-ISB','-c',
        "import sys; sys.path[:0]=['/opt/nikita-alexandria','/opt/nikita-alexandria/vendor']; "
        "import sqlite3,storage,group_catalog; assert sqlite3.sqlite_version_info >= (3,55,0); "
        "sqlite3.connect(':memory:').execute('CREATE VIRTUAL TABLE sample USING fts5(body)'); "
        "assert storage.lemma('книги')")
