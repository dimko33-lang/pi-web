"""Provision Room's default-off profile on its existing project volume."""
import ast
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from install_config import TG, catalog, seeds


def prepare_room(cfg, mount):
    # The installer never enrolls Telegram or infers a peer from a saved profile.
    bound = cfg['bindings']
    if not all(bound[k] for k in ('OWNER_ID', 'ACCOUNT_ID', 'PROJECT_PEER')):
        return
    sys.path.insert(0, '/usr/local/lib/pi-tools')
    import checked_versions as versions
    import profile_skills as skills

    mount = Path(mount)
    if os.geteuid() or mount.is_symlink() or not os.path.ismount(mount):
        raise ValueError('Protected Room workspace mount required')
    versions.protected(mount.lstat(), 0)

    # Check the seed files actually consumed by the panel against the explicit bindings.
    instance = Path('/etc/pi-web-instance')
    prepared = seeds(cfg)
    for name in ('telegram-accounts.json', 'nikita-identity.json', 'profile-catalog.env'):
        path = instance / name
        if versions.attested_file(path, 0, 65_536) != prepared[str(path)][0].encode():
            raise ValueError('Room bindings do not match the installed panel')
    account, = (a for a in json.loads(prepared[str(instance/'telegram-accounts.json')][0]) if a.get('original') is True)
    identity = json.loads(prepared[str(instance/'nikita-identity.json')][0])['account_id']
    room, = (e for e in catalog(cfg) if e['id'] == 'piwep')
    peer = room['chatId']
    # Compare the rendered transport binding without importing the worker or its config.
    tree = ast.parse((Path(TG)/'conversation_profiles.py').read_bytes())
    constants = {node.targets[0].id: node.value for node in tree.body
                 if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name)}
    if (account['user'] != 'pi-nikita' or identity != int(bound['ACCOUNT_ID'])
            or room['kind'] != 'group' or peer != -int(bound['PROJECT_PEER'])
            or any(p != peer for p in room.get('chatIds', ()))
            or ast.literal_eval(constants['PROFILE_ID']) != room['id']
            or ast.literal_eval(constants['CHAT_ID']) != peer):
        raise ValueError('Room panel and transport bindings disagree')
    scope = versions.profile_scope(account['key'], identity, room['id'], peer)
    root = mount/'versions'
    image = subprocess.check_output(['/usr/bin/docker', 'image', 'inspect', '--format', '{{.Id}}',
                                     'curvelab-project-runtime:stage'], text=True, timeout=10).strip()
    platform = versions.require_id(image.removeprefix('sha256:'))
    if image != 'sha256:'+platform:
        raise ValueError('Expected an immutable Room image ID')
    available = lambda key: key == platform
    if os.path.lexists(root):
        # An installer retry must not overwrite a prior binding, skill or grant.
        store = versions.Versions(root, scope, available)
        store.verified(store.state()['active'])
        skills.accepted_index(store)
        return
    if os.path.lexists(Path(account['inspection'])/('develop.'+scope)):
        raise ValueError('Unexpected Develop grant before initial provisioning')

    with tempfile.TemporaryDirectory(prefix='.enrollment-', dir=mount) as tmp:
        new = Path(tmp)/'versions'
        for path, mode in ((new, 0o711), (new/'skills', 0o711), (new/'skills/.published', 0o700),
                           (new/scope, 0o711), (new/scope/'generations', 0o700), (new/scope/'data', 0o700)):
            path.mkdir(mode=mode)
        os.chown(new/scope/'data', 1000, 1000)
        store = versions.Versions(new, scope, available)
        initial = skills.materialize(store, platform, '', {})
        versions.put(store.statefile, {'active': initial, 'previous': None, 'pending': None})
        versions.sync_directory(new/'skills')
        versions.sync_directory(new)
        if os.path.lexists(root):
            raise ValueError('Room profile store appeared during provisioning')
        new.rename(root)
        versions.sync_directory(mount)
    print('Room profile prepared; Develop remains off.', flush=True)
