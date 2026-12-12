"""Private Backup scope and dependency inventory. This module does not export data."""
import collections
import glob
import importlib.metadata
import json
import os
import re
import shlex
import stat
import subprocess
from pathlib import Path, PurePosixPath


class Incomplete(RuntimeError):
    pass


def need(ok, problem):
    if not ok:
        raise Incomplete(problem)


def output(*argv):
    return subprocess.check_output(argv, stderr=subprocess.DEVNULL, text=True, timeout=30)


def relative(s):
    p = PurePosixPath(s)
    need(not p.is_absolute() and p.parts and '..' not in p.parts and '\n' not in s,
         'invalid relative path')
    return p.as_posix()


def absolute(s):
    need(s.startswith('/') and s != '/', 'expected a specific absolute path')
    return relative(s[1:])


def below(path, root):
    return path == root or path.startswith(root + '/')


def component_units(config, list_files):
    patterns = [re.compile(s) for s in config['unitPatterns']]
    names = {line.split()[0]: line.split()[1] for line in list_files.splitlines() if len(line.split()) >= 2}
    for unit in config.get('namedUnits', []):
        need(unit in names, 'missing registered unit ' + unit)
    return {u: s for u, s in sorted(names.items())
            if u in config.get('namedUnits', []) or any(p.fullmatch(u) for p in patterns)}


def unit_fragments(unit, text):
    """systemctl cat supplies the effective ordered fragment list, including drop-ins."""
    fragments = []
    section = ''
    directives = collections.defaultdict(list)
    list_fields = {'EnvironmentFile', 'LoadCredential', 'LoadCredentialEncrypted', 'SetCredentialEncrypted',
                   'StateDirectory', 'ConfigurationDirectory', 'ExecStart', 'ExecStartPre', 'ExecStartPost', 'ExecStop', 'ExecStopPost'}
    relevant = list_fields | {'WorkingDirectory', 'User', 'Group', 'DynamicUser', 'Service'}
    for raw in re.sub(r'\\\n[ \t]*', ' ', text).splitlines():
        row = raw.strip()
        if re.fullmatch(r'# /(?:etc|run|usr|lib)/[^\s]+', row):
            fragments.append(absolute(row[2:]))
            section = ''
        elif row.startswith('[') and row.endswith(']'):
            section = row[1:-1]
        elif section in ('Service', 'Socket') and row and row[0] not in '#;':
            field, sep, value = row.partition('=')
            field, value = field.strip(), value.strip()
            if sep and field in relevant:
                if not value or field not in list_fields:
                    directives[field] = []
                if value:
                    directives[field].append(value)
    need(fragments, 'no fragments for ' + unit)
    return fragments, directives


def words(value):
    try:
        return shlex.split(value, comments=False, posix=True)
    except ValueError:
        raise Incomplete('cannot parse unit path directive') from None


def expand(token, unit):
    instance = unit.split('@', 1)[-1].rsplit('.', 1)[0] if '@' in unit else ''
    values = {'%S': '/var/lib', '%E': '/etc', '%C': '/var/cache', '%t': '/run', '%n': unit,
              '%i': instance, '%N': unit.rsplit('.', 1)[0]}
    def replace(m):
        key = m[0]
        need(key in values and values[key], 'unresolved systemd specifier in ' + unit)
        return values[key]
    return re.sub(r'%.|%$', replace, token)


class Scope:
    def __init__(self, base, config):
        self.base = Path(base).resolve()
        self.cfg = config
        self.paths = collections.defaultdict(set)
        self.links = {}
        self.units = {}
        self.credentials = {}
        self.executables = set()
        self.omitted = {}
        self.optional = config.get('unprovisioned', {})
        self.reproducible = set(config.get('systemExecutables', []))
        self.permitted = [relative(p) for p in config['pathBoundaries']]
        self.dynamic_paths = [re.compile(s) for s in config.get('dynamicPaths', [])]
        for group, paths in config['projects'].items():
            for path in paths:
                self.add(path, group)
        for path in config.get('optionalRoots', []):
            if os.path.lexists(self.path(path)):
                self.add(path, 'installed optional component')
            else:
                self.omitted[path] = 'optional component not installed'

    def path(self, rel):
        return self.base / relative(rel)

    def add(self, path, reason):
        path = relative(path)
        need(os.path.lexists(self.path(path)), 'missing ' + path + ' (' + reason + ')')
        self.paths[path].add(reason)
        if self.path(path).is_symlink():
            value = os.readlink(self.path(path))
            need(path not in self.links or self.links[path] == value, 'managed symlink changed during discovery: ' + path)
            self.links[path] = value
        return path

    def allowed(self, path):
        return (path not in ('opt', 'usr/local/lib') and any(below(path, root) for root in self.permitted)
                or any(p.fullmatch(path) for p in self.dynamic_paths)) or any(
            below(path, root) and self.path(root).is_dir() and not self.path(root).is_symlink()
            for root in self.paths)

    def target(self, rel):
        # Interpret absolute symlinks in the scope's root, including in an offline fixture.
        todo = PurePosixPath(relative(rel)).parts
        done = []
        links = 0
        while todo:
            part, *remaining = todo
            todo = tuple(remaining)
            if part == '..':
                need(done, 'symlink leaves recovery root')
                done.pop()
                continue
            if part == '.':
                continue
            candidate = self.base.joinpath(*done, part)
            if not candidate.is_symlink():
                done.append(part)
                continue
            links += 1
            need(links <= 32, 'symlink loop')
            link = PurePosixPath(os.readlink(candidate))
            if link.is_absolute():
                done.clear()
                todo = link.parts[1:] + todo
            else:
                todo = link.parts + todo
        return relative('/'.join(done))

    def capture(self, rel, role, owner, required=True, directory=False):
        rel = relative(rel)
        if not os.path.lexists(self.path(rel)):
            unit_info = self.units.get(owner, {})
            socket = self.selected.get(owner.removesuffix('@.service') + '.socket') if owner.endswith('@.service') else self.selected.get(owner.removesuffix('.service') + '.socket')
            provisioned = unit_info.get('active') or unit_info.get('status') == 'enabled' or socket == 'enabled'
            if not required or owner in self.optional.get(rel, []) and not provisioned:
                self.omitted[rel] = 'optional or not provisioned for ' + owner
                return False
            raise Incomplete('missing ' + role + ' for ' + owner + ': ' + rel)
        resolved = self.target(rel)
        need(self.allowed(rel) and self.allowed(resolved), 'outside private project scope: ' + rel + ' (' + owner + ')')
        check = Path.is_dir if directory else Path.is_file
        need(check(self.path(resolved)), 'invalid ' + role + ' for ' + owner + ': ' + rel)
        # Save intermediate symlink entries too; rsync -R must never accidentally replace them by directories.
        for p in reversed(PurePosixPath(rel).parents):
            if str(p) != '.' and self.path(str(p)).is_symlink():
                self.add(str(p), role + ' link for ' + owner)
                break
        else:
            self.add(rel, role + ' for ' + owner)
        self.add(resolved, role + ' for ' + owner)
        return True

    def register_units(self, files, read_unit, active=None):
        selected = self.selected = component_units(self.cfg, files)
        active = active or {}
        for unit, status in selected.items():
            if status in ('masked', 'masked-runtime'):
                m = 'etc/systemd/system/' + unit
                need(self.path(m).is_symlink() and os.readlink(self.path(m)) == '/dev/null', 'unexpected mask: ' + unit)
                self.add(m, 'systemd mask')
                self.units[unit] = {'status': status, 'active': False, 'fragments': [m]}
                continue
            need(status not in ('transient', 'generated', 'linked-runtime', 'enabled-runtime'),
                 'project unit lacks persistent definition: ' + unit)
            fragments, directives = unit_fragments(unit, read_unit(unit))
            for f in fragments:
                need(f.startswith(('etc/systemd/system/', 'usr/local/lib/systemd/system/', 'usr/lib/systemd/system/', 'lib/systemd/system/')),
                     'nonpersistent systemd fragment: ' + unit)
                self.add(f, 'systemd fragment for ' + unit)
            self.units[unit] = {'status': status, 'active': bool(active.get(unit)), 'fragments': fragments,
                                'user': (directives['User'] or [None])[-1], 'group': (directives['Group'] or [None])[-1],
                                'dynamic': directives['DynamicUser'][-1:] in (['yes'], ['true'], ['1'])}
            self._unit_inputs(unit, directives)

    def _unit_inputs(self, unit, d):
        for field, root in (('StateDirectory', 'var/lib'), ('ConfigurationDirectory', 'etc')):
            for value in d[field]:
                for token in words(value):
                    for part in token.split(':', 1)[:1]:
                        name = relative(expand(part, unit))
                        # Systemd directory names declare a scoped child, never a whole system tree.
                        need(not any(i.startswith('.') for i in PurePosixPath(name).parts), 'unsafe systemd directory in ' + unit)
                        p = root + '/' + name
                        self.capture(p, field, unit, directory=True)
        for value in d['WorkingDirectory'] + d['EnvironmentFile']:
            for token in words(value):
                required = not token.startswith('-')
                path = expand(token.lstrip('-'), unit)
                if path == '/' and value in d['WorkingDirectory']:
                    continue
                if any(c in path for c in '*?['):
                    need(value in d['EnvironmentFile'] and self.allowed(absolute(str(PurePosixPath(path).parent))),
                         'unsupported environment glob in ' + unit)
                    matches = glob.glob(str(self.base / absolute(path)))
                    need(matches or not required, 'environment glob matched nothing in ' + unit)
                    for match in matches:
                        self.capture(str(Path(match).relative_to(self.base)), 'EnvironmentFile', unit)
                    continue
                self.capture(absolute(path), 'service directory/configuration', unit, required,
                             directory=value in d['WorkingDirectory'])
        for k in ('ExecStart', 'ExecStartPre', 'ExecStartPost', 'ExecStop', 'ExecStopPost'):
            for value in d[k]:
                args = words(value)
                if not args:
                    continue
                exe = args[0].lstrip('-+!:@|')
                if not exe.startswith('/'):
                    continue  # Systemd resolves plain system command names; project-local executables must be absolute.
                path = absolute(expand(exe, unit))
                if path.startswith(('usr/bin/', 'usr/sbin/', 'bin/', 'sbin/')):
                    self.executables.add(path)
                    continue
                if path in self.reproducible:
                    continue
                need(self.allowed(path), 'undeclared executable for ' + unit + ': ' + path)
                parent = str(PurePosixPath(path).parent.parent)
                if parent != '.' and self.path(parent + '/pyvenv.cfg').is_file():
                    self.add(parent, 'project Python executable environment for ' + unit)
                else:
                    self.capture(path, 'project executable', unit)
        need(not d['SetCredentialEncrypted'], 'use portable file-backed LoadCredentialEncrypted for ' + unit)
        credential_inputs = {}
        for kind in ('LoadCredential', 'LoadCredentialEncrypted'):
            for row in d[kind]:
                fields = words(row)
                need(len(fields) == 1, 'unsupported credential directive in ' + unit)
                ident, sep, path = fields[0].partition(':')
                need(re.fullmatch(r'[A-Za-z0-9_.-]+', ident) and ident not in ('.', '..'), 'invalid credential ID in ' + unit)
                if not sep or not path:
                    dirs = ('etc/credstore.encrypted', 'usr/lib/credstore.encrypted') if kind.endswith('Encrypted') else ('etc/credstore', 'usr/lib/credstore')
                    path = next(('/' + x + '/' + ident for x in dirs if self.path(x + '/' + ident).is_file()), '')
                    need(path, 'credential needs a persistent file source in ' + unit + ': ' + ident)
                rel = absolute(expand(path, unit))
                if self.capture(rel, kind, unit):
                    real = self.target(rel)
                    previous = credential_inputs.setdefault(ident, (kind, real))
                    need(previous == (kind, real), 'ambiguous credential source for ' + unit + ': ' + ident)
                    if kind.endswith('Encrypted'):
                        owners = self.credentials.setdefault(real, {'id': ident, 'units': []})
                        need(owners['id'] == ident, 'credential file used under multiple names: ' + rel)
                        owners['units'].append(unit)

    def check_expected(self, stage):
        for p in self.cfg.get('requiredStateFiles', []):
            path = stage / relative(p)
            need(path.is_file() and not path.is_symlink() and path.stat().st_size > 0, 'missing required staged file: ' + p)
            if path.suffix == '.json':
                try:
                    json.loads(path.read_bytes())
                except (ValueError, UnicodeError):
                    raise Incomplete('invalid JSON in mandatory staged file: ' + p) from None


def system_units():
    types = 'service,socket,timer,path,mount,slice'
    listing = output('systemctl', 'list-unit-files', '--type=' + types, '--no-pager', '--no-legend')
    active = {line.split()[0]: True for line in output('systemctl', 'list-units', '--type=' + types,
              '--state=active', '--plain', '--no-pager', '--no-legend').splitlines() if line.split()}
    return listing, lambda name: output('systemctl', '--no-pager', 'cat', '--', name), active


def dist_inventory(venv):
    paths = sorted(str(p) for p in venv.glob('lib/python*/site-packages'))
    entries = {}
    nonindex = False
    for d in importlib.metadata.distributions(path=paths):
        name, version = d.metadata.get('Name'), d.version
        need(name and version and re.fullmatch(r'[A-Za-z0-9_.-]+', name)
             and re.fullmatch(r'[A-Za-z0-9_.+!-]+', version), 'invalid Python distribution metadata')
        key = re.sub(r'[-_.]+', '-', name).lower()
        need(key not in entries, 'duplicate Python package in ' + str(venv.name))
        entries[key] = version
        nonindex |= bool(d.read_text('direct_url.json'))
    return dict(sorted(entries.items())), nonindex


def regular_tree_bytes(p):
    if p.is_symlink():
        return 0
    if not p.is_dir():
        try:
            s = p.lstat()
            return s.st_size if stat.S_ISREG(s.st_mode) else 0
        except FileNotFoundError:
            return 0
    result = 0
    seen = set()
    for path, _, names in os.walk(p, followlinks=False):
        for n in names:
            try:
                s = (Path(path) / n).lstat()
            except FileNotFoundError:
                continue
            if stat.S_ISREG(s.st_mode) and (s.st_dev, s.st_ino) not in seen:
                seen.add((s.st_dev, s.st_ino))
                result += s.st_size
    return result
