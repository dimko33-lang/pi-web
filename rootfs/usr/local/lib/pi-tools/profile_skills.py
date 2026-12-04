"""Shared immutable Pi skills. Per-profile generations contain only pins and local instructions.

Only the trusted runner calls this module. The private catalog and store live outside every
job's writable mounts. Source arrives as bounded text, never by opening a path from a chat.
"""
import json
import os
from pathlib import Path
import re
import tempfile

from checked_versions import (attested_file, bundle_identity, canonical, protected, require_id,
                              sync_directory, tree_hash)

SLUG = re.compile('[a-z0-9]+(?:-[a-z0-9]+)*')


def text(value, maximum):
    if not isinstance(value, str) or len(value.encode()) > maximum or '\x00' in value:
        raise ValueError('Invalid profile skill text')
    return value


def slug(value):
    if not isinstance(value,str) or not 1 <= len(value) <= 64 or not SLUG.fullmatch(value):
        raise ValueError('Invalid skill name')
    return value


def catalog(store):
    path = store.root.parent/'skills'
    protected(path.lstat(),store.writer_uid)
    if path.is_symlink() or not path.is_dir():raise ValueError('No independent skill catalog')
    return path


def public_dir(path):
    path.mkdir();path.chmod(0o755)  # The runner service has UMask=0077; only immutable mounted payload is readable.


def save_member(path, data):
    with path.open('xb') as f:
        f.write(data);os.fchmod(f.fileno(),0o444);f.flush();os.fsync(f.fileno())


def publish(tmp, destination):
    # Same filesystem. Concurrent publication of identical immutable bytes is idempotent.
    if not destination.exists() and sum(1 for _ in destination.parent.iterdir())>=1024:
        raise ValueError('Immutable version storage limit reached')
    try: tmp.rename(destination)
    except OSError:
        if not destination.is_dir():raise
    sync_directory(destination.parent)


def asset(store, name, key):
    p=catalog(store)/require_id(key)
    if p.is_symlink() or tree_hash(p,store.writer_uid)!=key:raise ValueError('Skill content changed')
    doc=attested_file(p/'SKILL.md',store.writer_uid,20000).decode()
    if not doc.startswith('---\nname: '+slug(name)+'\n'):raise ValueError('Wrong skill name for pin')
    return p,doc


def publish_source(store, source, platform, permitted):
    import shutil
    if not isinstance(source,dict) or set(source)-{'dependency'}!={'name','description','instructions','python'}:raise ValueError('Expected one complete skill')
    if not permitted():raise PermissionError('Development grant expired')
    if shutil.disk_usage(store.root).free<64*1024**2:raise ValueError('Project volume space reserve reached')
    name=slug(source['name']);description=text(source['description'],1024);instructions=text(source['instructions'],16000)
    if not description.strip() or not instructions.strip():raise ValueError('Empty skill description or instructions')
    md='---\nname: '+name+'\ndescription: '+json.dumps(description,ensure_ascii=False)+'\n---\n\n'+instructions+'\n'
    program=text(source['python'],24000)
    root=catalog(store)
    with tempfile.TemporaryDirectory(dir=root) as tmp:
        p=Path(tmp)/'object';public_dir(p);public_dir(p/'scripts')
        save_member(p/'SKILL.md',md.encode());save_member(p/'scripts/main.py',program.encode())
        if 'dependency' in source:
            from registry_artifact import downloaded,spec
            dep=source['dependency']
            if not isinstance(dep,dict) or set(dep)-{'sha256'}!={'name','version'}:raise ValueError('Expected an exact PyPI dependency')
            fields=[text(dep[k],128) for k in ('name','version')]
            if 'sha256' in dep:fields.append(require_id(dep['sha256']))
            if any(not s or any(c.isspace() for c in s) for s in fields):raise ValueError('Invalid registry spec')
            command='@deps pypi '+' '.join(fields);spec(command)
            with downloaded(command,'/usr/bin/docker','sha256:'+require_id(platform)) as (wheel,sha):
                if not wheel.name.endswith('-none-any.whl'):raise ValueError('This skill builder requires a portable Python wheel')
                public_dir(p/'environment');save_member(p/'environment/dependency.whl',wheel.read_bytes())
                save_member(p/'environment/lock.json',canonical({'name':fields[0],'version':fields[1],'sha256':sha,'file':wheel.name}));sync_directory(p/'environment')
        sync_directory(p/'scripts');sync_directory(p);key=tree_hash(p,store.writer_uid)
        if not permitted():raise PermissionError('Grant revoked during build')
        publish(p,root/key)
    asset(store,name,key)
    return name,key


def accepted_index(store):
    p=catalog(store)/'.published';protected(p.lstat(),store.writer_uid)
    if not p.is_dir() or p.is_symlink():raise ValueError('Missing tested skill index')
    return p


def mark_tested(store,name,key):
    from checked_versions import put
    _,doc=asset(store,name,key);description=json.loads(doc.split('\n',3)[2][len('description: '):])
    put(accepted_index(store)/key,{'name':name,'pin':key,'description':description})


def listings(store,after=''):
    if after:require_id(after)
    keys=sorted(p.name for p in accepted_index(store).iterdir() if re.fullmatch('[0-9a-f]{64}',p.name) and p.name>after)[:25]
    return {'entries':[json.loads(attested_file(accepted_index(store)/key,store.writer_uid,8192)) for key in keys[:24]],'next':keys[23] if len(keys)>24 else None}


def materialize(store, platform, rule, pins):
    """No copy of shared source or state in a selection. Rollback reselects every pinned asset."""
    require_id(platform);text(rule,4000)
    if not isinstance(pins,dict) or len(pins)>12:raise ValueError('Too many active skills')
    for name,key in pins.items():asset(store,name,key)
    gens=store.root/'generations'
    with tempfile.TemporaryDirectory(dir=gens) as tmp:
        p=Path(tmp)/'generation';public_dir(p);public_dir(p/'code');public_dir(p/'environment')
        save_member(p/'code/profile.json',canonical({'rule':rule,'skills':pins}));save_member(p/'platform.sha256',platform.encode())
        # Exact optional wheel bytes are in each hashed skill object; the interpreter and stdlib are in the image.
        save_member(p/'environment/runtime.json',canonical({'python':'image-stdlib','image':platform}))
        for folder in (p/'code',p/'environment',p):sync_directory(folder)
        k,_=bundle_identity(p,store.scope,writer_uid=store.writer_uid);publish(p,gens/k)
    store.verified(k);return k


def selection(store, version):
    path=store.root/'generations'/require_id(version)/'code/profile.json'
    data=json.loads(attested_file(path,store.writer_uid,12000));text(data['rule'],4000)
    if set(data)!={'rule','skills'} or not isinstance(data['skills'],dict) or len(data['skills'])>12:raise ValueError('Invalid skill selection')
    for name,key in data['skills'].items():asset(store,name,key)
    return data
