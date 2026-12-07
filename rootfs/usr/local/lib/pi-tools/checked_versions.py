"""Checked selection of a whole immutable generation. No network, packaging or command execution.

The caller is the existing trusted runner / detached checker. It provisions this private store,
not the agent. Chat data, settings, grants and credentials must never live in a generation.
"""
from contextlib import contextmanager
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import tempfile

ID = re.compile(r'[0-9a-f]{64}')
NAME = re.compile(r'[a-z][a-z0-9_-]{0,79}')


def canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=True, separators=(',', ':'), allow_nan=False).encode()


def digest(value):
    return hashlib.sha256(canonical(value)).hexdigest()


def profile_scope(account, account_id, profile_id, peer):
    # Inputs are from the verified transport binding, never model arguments or a display label.
    if (not isinstance(account, str) or not NAME.fullmatch(account) or not isinstance(profile_id, str)
            or not NAME.fullmatch(profile_id) or type(account_id) is not int or not 0 < account_id < 2**53
            or type(peer) is not int or not 0 < abs(peer) < 2**53):
        raise ValueError('A concrete account, profile and peer binding is required')
    return 'profile-' + digest(['telegram', account, account_id, profile_id, peer])


def web_scope():
    # Both owner account views point to the same actual owner Web profile.
    return 'profile-' + digest(['web', 'owner'])


def is_profile(scope):
    return isinstance(scope, str) and re.fullmatch(r'profile-[0-9a-f]{64}', scope) is not None


def require_id(value):
    if not isinstance(value, str) or not ID.fullmatch(value):
        raise ValueError('Invalid generation identity')
    return value


def sync_directory(directory):
    fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try: os.fsync(fd)
    finally: os.close(fd)


def put(path, value):
    fd, temp = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd, 'wb') as stream:
            stream.write(canonical(value)); stream.flush(); os.fsync(stream.fileno())
        os.replace(temp, path); sync_directory(path.parent)
    finally: Path(temp).unlink(missing_ok=True)


def protected(st, uid):
    if st.st_uid != uid or not stat.S_ISLNK(st.st_mode) and st.st_mode & 0o6022:
        raise ValueError('Unprotected release member')


def tree_hash(root, uid):
    # Hash actual payload, not a lockfile or a list of versions. External links are not a closed environment.
    if not root.is_dir() or root.is_symlink(): raise ValueError('Missing closed bundle tree')
    protected(root.lstat(),uid)
    records = []
    def visit(folder):
        for child in sorted(folder.iterdir(), key=lambda f: os.fsencode(f.name)):
            name = child.relative_to(root).as_posix(); st = child.lstat(); protected(st,uid); mode = stat.S_IMODE(st.st_mode)
            if stat.S_ISDIR(st.st_mode):
                records.append([name, 'directory', mode]); visit(child)
            elif stat.S_ISLNK(st.st_mode):
                link = os.readlink(child)
                if os.path.isabs(link) or not child.resolve(strict=True).is_relative_to(root):
                    raise ValueError('Link escapes managed bundle tree')
                records.append([name, 'link', link])
            elif stat.S_ISREG(st.st_mode) and st.st_nlink == 1:
                h = hashlib.sha256()
                with child.open('rb') as stream:
                    for block in iter(lambda: stream.read(1 << 20), b''): h.update(block)
                records.append([name, 'file', mode, h.hexdigest()])
            else: raise ValueError('Unsealed artifact member')
    visit(root)
    if not records: raise ValueError('Empty release component')
    return digest(records)


def bundle_identity(directory, scope, *, writer_uid=0):
    # Each generation pins its own substrate; the old environment must remain usable after an image change.
    if not (is_profile(scope) or scope == 'core'): raise ValueError('Unknown version scope')
    if directory.is_symlink() or set(p.name for p in directory.iterdir()) != {'code','environment','platform.sha256'}:
        raise ValueError('Expected code, runtime environment and exact platform identity')
    platform=require_id(attested_file(directory/'platform.sha256',writer_uid,64).decode('ascii'))
    protected(directory.lstat(),writer_uid)
    manifest = {'format':1, 'scope':scope, 'platform':platform,
                'code':tree_hash(directory/'code',writer_uid), 'environment':tree_hash(directory/'environment',writer_uid)}
    return digest(manifest), manifest


def attested_file(path, uid, max_bytes):
    parent=path.parent.lstat()
    # The live panel gate directory is deliberately setgid (02750); inheritance is not write access.
    if not stat.S_ISDIR(parent.st_mode) or parent.st_uid!=uid or parent.st_mode & 0o4022:
        raise ValueError('Invalid attestation directory')
    fd=os.open(path,os.O_RDONLY|os.O_NONBLOCK|os.O_NOFOLLOW)
    with os.fdopen(fd,'rb') as f:
        st=os.fstat(fd); protected(st,uid)
        if not stat.S_ISREG(st.st_mode) or st.st_nlink!=1 or st.st_size>max_bytes: raise ValueError('Invalid attestation')
        data=f.read(max_bytes+1)
        if len(data)!=st.st_size: raise ValueError('Attestation changed')
        return data


def consume_core_decision(verified, decisions, spent, base, target, manifest, *, verifier_uid=0, panel_uid, review_id=None):
    # No action, bundle path, service, peer or scope is accepted from the browser.
    data=attested_file(verified/'pending.json',verifier_uid,48000); r=json.loads(data)
    review=hashlib.sha256(data).hexdigest()
    if ((review_id is not None and review!=review_id) or r.get('scope')!='core' or manifest.get('scope')!='core'
            or r.get('base')!=base or r.get('target')!=target
            or digest(manifest)!=target or any(r.get(k)!=v for k,v in manifest.items())
            or any(not isinstance(r.get(k),str) or not ID.fullmatch(r[k]) for k in ('nonce','test','rollback','launcher'))
            or type(r.get('issued')) is not int or r['issued']<=0 or 'expires' in r
            or not isinstance(r.get('diff'),str) or not r['diff'].strip() or len(r['diff'].encode())>36000):
        raise PermissionError('No matching tested core review')
    # A digest-shaped string is not evidence. Require a real, verifier-owned receipt for both probes.
    for field, loaded in (('test',target),('rollback',base)):
        raw=attested_file(verified/'receipts'/(r[field]+'.json'),verifier_uid,4096); ev=json.loads(raw)
        identity={k:ev.get(k) for k in ('format','scope','platform','code','environment')}
        if (hashlib.sha256(raw).hexdigest()!=r[field] or identity['scope']!='core' or identity['format']!=1
                or ev.get('kind')!=field or ev.get('base')!=base or ev.get('target')!=target
                or ev.get('healthy') is not True or ev.get('loaded')!=loaded or digest(identity)!=loaded
                or ev.get('launcher')!=r['launcher']):
            raise PermissionError('Missing functional test or rollback evidence for these exact versions')
    if attested_file(decisions/(review+'.ok'),panel_uid,64)!=review.encode():raise PermissionError('No matching owner decision')
    s=spent.lstat(); protected(s,verifier_uid)
    if not stat.S_ISDIR(s.st_mode): raise ValueError('Invalid spent ledger')
    fd=os.open(spent/review,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
    with os.fdopen(fd,'wb') as f: f.write(target.encode());f.flush();os.fsync(f.fileno())
    sync_directory(spent)
    return True


class Versions:
    """A fixed target, selected by its trusted adapter. A panel approval is not a profile grant."""
    def __init__(self, private_root, scope, platform_available, *, writer_uid=0):
        if not (is_profile(scope) or scope == 'core') or not callable(platform_available): raise ValueError('Unbound scope or runtime verifier')
        self.scope, self.platform_available = scope, platform_available
        self.root = Path(private_root)/scope
        # Provisioning sets ownership outside the writable runtime. No automatic creation/fallback from a request.
        self.writer_uid=writer_uid
        for directory in (Path(private_root), self.root, self.root/'generations'):
            st=directory.lstat()
            if not stat.S_ISDIR(st.st_mode) or st.st_uid!=writer_uid or st.st_mode & 0o022:
                raise ValueError('Target not independently provisioned')
        self.statefile = self.root/'selection.json'

    def verified(self, version):
        folder = self.root/'generations'/require_id(version)
        actual, manifest = bundle_identity(folder, self.scope,writer_uid=self.writer_uid)
        if actual != version or self.platform_available(manifest['platform']) is not True:
            raise ValueError('Code, runtime, platform or scope does not match the sealed version')
        if is_profile(self.scope) and (folder/'code/profile.json').exists():
            from profile_skills import selection
            selection(self,version)  # Verify the entire referenced closure, including the rollback point.
        return manifest

    @contextmanager
    def locked(self):
        with (self.root/'switch.lock').open('a+b') as f:
            fcntl.flock(f, fcntl.LOCK_EX); yield

    def state(self):
        state = json.loads(self.statefile.read_bytes())
        if not isinstance(state,dict) or set(state) != {'active','previous','pending'}:
            raise ValueError('Invalid version selection')
        require_id(state['active'])
        if state['previous'] is not None: require_id(state['previous'])
        p=state['pending']
        if p is not None:
            if not isinstance(p,dict) or set(p)!={'before','prior','after'}: raise ValueError('Invalid transition')
            require_id(p['before']); require_id(p['after'])
            if p['prior'] is not None: require_id(p['prior'])
            if p['before']==p['after'] or (state['active'],state['previous']) not in ((p['after'],p['before']),(p['before'],p['prior'])):
                raise ValueError('Invalid recovery target')
        return state

    def _recover(self, transition, reload_and_probe):
        old=transition['before']; self.verified(old)
        # Keep the same intent until a real probe succeeds, even if recovery itself crashes.
        restored={'active':old,'previous':transition['prior'],'pending':transition}
        put(self.statefile,restored)
        if reload_and_probe(old) is not True: raise RuntimeError('Rollback selected; health unconfirmed')
        put(self.statefile,{**restored,'pending':None})
        return {'active':old,'rolledBack':True,'failed':transition['after']}

    def recover(self, reload_and_probe):
        with self.locked():
            p=self.state()['pending']
            return self._recover(p,reload_and_probe) if p is not None else None

    def local_permitted(self, epoch, gate_dir, panel_uid):
        if not is_profile(self.scope) or not isinstance(epoch,str) or not re.fullmatch('[a-f0-9]{32}',epoch):return False
        try:return attested_file(gate_dir/('develop.'+self.scope),panel_uid,32)==epoch.encode()
        except (OSError, ValueError):return False

    def apply_local(self, base, target, epoch, gate_dir, panel_uid, reload_and_probe):
        # A fresh, current owner-panel grant is sufficient; no per-task approval in the local lane.
        if not self.local_permitted(epoch,gate_dir,panel_uid):raise PermissionError('Profile development grant required')
        def confirmed(version):
            healthy=reload_and_probe(version) is True
            return healthy and (version==base or self.local_permitted(epoch,gate_dir,panel_uid))
        return self._switch(base,target,lambda *_:self.local_permitted(epoch,gate_dir,panel_uid),confirmed)

    def apply_core(self, base, target, verified, decisions, panel_uid, reload_and_probe, *, review_id=None):
        if self.scope!='core': raise PermissionError('Shared core only')
        def authorize(scope, before, after, manifest):
            return consume_core_decision(verified, decisions, self.root/'spent', before, after, manifest,
                                         verifier_uid=self.writer_uid, panel_uid=panel_uid, review_id=review_id)
        return self._switch(base,target,authorize,reload_and_probe)

    def _switch(self, base, target, authorize, reload_and_probe):
        """Both versions must be verified before touching the selection. Never execute bundle code here."""
        with self.locked():
            state=self.state()
            if state['pending'] is not None: raise ValueError('Recover interrupted update first')
            if state['active'] != base or base == target: raise ValueError('Stale or unchanged revision')
            self.verified(base); manifest=self.verified(target)
            if authorize(self.scope, base, target, manifest) is not True: raise PermissionError('Update not authorized')
            transition={'before':base,'prior':state['previous'],'after':target}
            pending={'active':target,'previous':base,'pending':transition}; put(self.statefile,pending)
            try: healthy=reload_and_probe(target) is True
            except Exception: healthy=False
            if not healthy: return self._recover(transition,reload_and_probe)
            put(self.statefile, {**pending,'pending':None})
            return {'active':target,'previous':base,'rolledBack':False}
