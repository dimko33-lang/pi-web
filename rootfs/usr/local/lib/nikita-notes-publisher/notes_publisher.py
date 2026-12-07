#!/usr/bin/env python3
"""Run the fixed-namespace Git publisher; production uses a root-only systemd socket."""
import argparse
import base64
import json
import os
import re
import shlex
import socket
import stat
import struct
import subprocess
import sys
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parent.parent/'pi-nikita-notes'))
from publisher import GitNotes, MAX_BODY, MAX_MEDIA, NAME, NotesError, need, target, target_id, valid_path

MAX_REQUEST = 25 * 1024 * 1024
LOCAL_SOCKET = '/var/lib/nikita-notes/publisher.sock'


def ssh_transport(git, key, known_hosts):
    for path in (key, known_hosts):
        info = path.lstat()
        mode = stat.S_IMODE(info.st_mode)
        owned = info.st_uid==os.geteuid() and mode&0o077==0
        # LoadCredential supplies root-owned, read-only files with an ACL for the service UID.
        systemd = (str(path.parent)==os.environ.get('CREDENTIALS_DIRECTORY')=='/run/credentials/nikita-notes-publisher.service'
                   and path.name in ('git-key','github.known_hosts') and info.st_uid==info.st_gid==0
                   and mode==0o440 and os.access(path,os.R_OK))
        need(path.is_absolute() and path.resolve()==path and stat.S_ISREG(info.st_mode) and (owned or systemd),
             'Use a private key and pinned known-hosts file on the trusted publisher.')
    git.env.update(GIT_SSH_VARIANT='ssh', GIT_SSH_COMMAND=shlex.join([
        '/usr/bin/ssh', '-F', '/dev/null', '-o', 'BatchMode=yes', '-o', 'IdentitiesOnly=yes', '-o', 'IdentityAgent=none',
        '-o', 'ConnectTimeout=12', '-o', 'StrictHostKeyChecking=yes', '-o', 'GlobalKnownHostsFile=/dev/null',
        '-o', 'UserKnownHostsFile='+str(known_hosts), '-i', str(key)]))

def publication(git, request):
    need(type(request) is dict and set(request)=={'slug','files'}, 'Invalid publication envelope.')
    slug, files = request['slug'], request['files']
    need(type(slug) is str and re.fullmatch(NAME,slug), 'Invalid entry slug.')
    entry = git.prefix if slug=='index' else f'{git.prefix}{slug}/'
    page = entry+'README.md'
    need(type(files) is dict and 1<=len(files)<=7 and page in files, 'Invalid entry files.')
    need(slug!='index' or set(files)=={page}, 'Index cannot include entry files.')
    decoded = {}
    for path, data in files.items():
        need(valid_path(path,git.prefix) and path.startswith(entry) and type(data) is str, 'Unexpected publication path.')
        limit = MAX_BODY if path==page else MAX_MEDIA
        need(len(data)<=4*((limit+2)//3), 'Publication file is too large.')
        body = base64.b64decode(data,validate=True)
        need(0<len(body)<=limit, 'Invalid publication file size.')
        if path==page:
            text = body.decode('utf-8')
            need(bool(text.strip()) and '\x00' not in text and '{{quote:' not in text, 'Invalid Markdown or unresolved quote slot.')
        elif path.endswith('.jpg'):
            need(body.startswith(b'\xff\xd8\xff') and body.endswith(b'\xff\xd9'), 'Invalid JPEG attachment.')
        else:
            need(body.startswith(b'OggS') and b'OpusHead' in body[:128], 'Invalid Opus attachment.')
        decoded[path] = body
    digest, changed = git.publish(slug,decoded)
    return {'commit':digest,'changed':changed}

def serve(git, listener, *, binding):
    while True:
        conn, _ = listener.accept()
        with conn:
            if struct.unpack('3i',conn.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,12))[1] != 0:
                continue
            conn.settimeout(120)
            try:
                with conn.makefile('rb') as stream:
                    raw = stream.readline(MAX_REQUEST+1)
                need(raw.endswith(b'\n') and len(raw)<=MAX_REQUEST, 'Invalid publication request size.')
                request = json.loads(raw)
                need(type(request) is dict and request.pop('target',None)==binding, 'Diary target changed. Restart the publisher.')
                result = publication(git,request)
            except (NotesError, ValueError, OSError, subprocess.SubprocessError):
                result = {'error':'Publication was not verified. Check the branch; no automatic retry.'}
            try:
                conn.sendall(json.dumps(result).encode()+b'\n')
            except OSError:
                pass

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('state',type=Path,help='Existing private directory on the trusted publisher host')
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--check',action='store_true',help='Only verify the diary ref; no socket or write')
    mode.add_argument('--systemd',action='store_true',help='Accept only on the inherited production Unix socket')
    parser.add_argument('--ssh-key',type=Path,required=True,help='Repository-only deploy key on this trusted host')
    parser.add_argument('--known-hosts',type=Path,required=True,help='Pinned GitHub SSH host key file')
    parser.add_argument('--target',type=Path,required=True,help='Operator-provisioned publication target')
    args = parser.parse_args()
    os.umask(0o077)
    state = args.state.absolute()
    info = state.lstat()
    need(state.resolve()==state and stat.S_ISDIR(info.st_mode) and info.st_uid==os.geteuid() and stat.S_IMODE(info.st_mode)==0o700, 'Use an owned, private non-symlink state directory.')
    repo = state/'objects.git'
    need(not repo.is_symlink(), 'Unexpected Git state path.')
    if not repo.is_dir():
        subprocess.run(['/usr/bin/git','init','--bare','-q','--template=','--object-format=sha1',str(repo)],check=True,
                       env={'PATH':'/usr/bin:/bin','HOME':'/nonexistent','GIT_CONFIG_NOSYSTEM':'1','GIT_CONFIG_GLOBAL':'/dev/null'})
    repository, branch, prefix = target(args.target)
    git = GitNotes(repo, remote=f'git@github.com:{repository}.git', branch=branch, prefix=prefix)
    ssh_transport(git,args.ssh_key,args.known_hosts)
    head = git.head()
    git.git('fetch','--no-tags','--no-recurse-submodules',git.remote,git.branch)
    need(git.git('rev-parse','FETCH_HEAD').decode().strip()==head, 'Diary ref changed during startup.')
    git.tree(head)
    if args.check:
        print('Verified dedicated diary branch:',head)
        return
    need(os.environ.get('LISTEN_PID')==str(os.getpid()) and os.environ.get('LISTEN_FDS')=='1',
         'Expected one systemd listener.')
    os.set_inheritable(3,False)
    with socket.socket(fileno=3) as listener:
        need(listener.family==socket.AF_UNIX and listener.getsockname()==LOCAL_SOCKET and
             listener.getsockopt(socket.SOL_SOCKET,socket.SO_ACCEPTCONN), 'Unexpected publisher listener.')
        print('Notes publisher ready: verified diary branch; serving the local Unix socket.',flush=True)
        serve(git,listener,binding=target_id(repository,branch,prefix))

if __name__=='__main__':
    main()
