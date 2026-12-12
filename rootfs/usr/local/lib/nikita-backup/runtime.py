"""Recipe inventory and deliberate exclusions; keep data if it has no proven recipe."""
import collections
import json
import os
import re
import stat
from pathlib import Path

from inventory import below, dist_inventory, need, output, regular_tree_bytes, relative


class Runtime:
    def __init__(self, scope, calculate_sizes=True):
        self.scope = scope
        self.cfg = scope.cfg['runtime']
        self.sizes = calculate_sizes
        self.excluded = {}
        self.rules = {}
        self.npm = set()
        self.python = {}
        self.seen = set()
        self.configured_python = {x['target']: x for x in self.cfg['python']}
        for path, reason in scope.cfg['excludePaths'].items():
            self.exclude(path, reason)
        for path, reason in self.cfg.get('externalReproducible', {}).items():
            self.exclude(path, reason)

    def exclude(self, path, reason):
        path = relative(path)
        # rsync filter syntax; this is a literal root-relative path, not a pattern.
        rsync_path = re.sub(r'([*?\[\\])', r'\\\1', path)
        self.rules[path] = '--exclude=/' + rsync_path
        row = {'reason': reason, 'present': os.path.lexists(self.scope.path(path))}
        if self.sizes and row['present']:
            row['logical_bytes'] = regular_tree_bytes(self.scope.path(path))
        self.excluded[path] = row

    def record_python(self, path):
        venv = self.scope.path(path)
        if path in self.python:
            return
        declared = self.configured_python.get(path, {})
        dists, direct = dist_inventory(venv)
        row = {'target': path, 'packages': dists, **declared}
        if 'externalRecipe' in row:
            recipe = relative(row['externalRecipe'])
            need(self.scope.path(recipe).is_file() and self.scope.allowed(recipe), 'missing runtime recipe: ' + recipe)
        if 'lock' in row:
            lock = relative(row['lock'])
            need(self.scope.path(lock).is_file() and self.scope.allowed(lock), 'missing runtime lock: ' + lock)
        version = re.search(r'^version\s*=\s*(\S+)$', (venv / 'pyvenv.cfg').read_text(), re.M)
        need(version, 'missing Python runtime version: ' + path)
        row['python'] = version[1]
        if ('externalRecipe' in row and (not direct or row.get('recipePinsDirect'))) or (dists and not direct):
            row['method'] = 'recipe' if 'externalRecipe' in row else 'pinned-inventory'
            self.exclude(path, 'Python environment; recreate with recorded versions and recipe')
        else:
            row['method'] = 'preserved'
            need(self.scope.allowed(path), 'unreproducible Python environment outside scope: ' + path)
            if self.sizes:
                row['logical_bytes'] = regular_tree_bytes(venv)
        self.python[path] = row

    def walk(self, path):
        if path in self.seen or path in self.rules:
            return
        self.seen.add(path)
        p = self.scope.path(path)
        if p.is_symlink() or not p.is_dir():
            return
        if p.name == 'node_modules':
            parent = str(Path(path).parent)
            # No lock / local mutable links: keep the tree rather than assume npm can recreate it.
            lock = p.parent / 'package-lock.json'
            installed = p / '.package-lock.json'
            if lock.is_file() and not lock.is_symlink() and installed.is_file() and not installed.is_symlink():
                locked = json.loads(lock.read_text()).get('packages', {})
                active = json.loads(installed.read_text()).get('packages', {})
                if active and all(x in locked and not info.get('link') and info.get('integrity')
                                  and all(locked[x].get(k) == info.get(k) for k in ('version', 'integrity', 'resolved'))
                                  for x, info in active.items()):
                    self.npm.add(parent)
                    self.exclude(path, 'installed npm tree matched package-lock.json; restore with npm ci')
            return
        if (p / 'pyvenv.cfg').is_file():
            self.record_python(path)
            return
        if p.name == '.git':
            return  # Git remains fully included; don't treat object paths as installed runtimes.
        for child in sorted(p.iterdir()):
            if child.is_dir() and not child.is_symlink() and child.name not in ('__pycache__', '.DS_Store'):
                self.walk(path + '/' + child.name)

    def plan(self):
        for path in self.configured_python:
            need((self.scope.path(path) / 'pyvenv.cfg').is_file(), 'missing installed Python environment: ' + path)
            self.record_python(path)
        for p in list(self.scope.paths):
            self.walk(p)
        for path in self.cfg['npmRequired']:
            lock = (self.scope.path(path) / 'package-lock.json')
            need(lock.is_file() and not lock.is_symlink(), 'missing npm lock at ' + path)
            installed = self.scope.path(path + '/node_modules')
            if not installed.is_dir():
                self.npm.add(path)
            else:
                need(path in self.npm or not installed.is_symlink(), 'npm layout needs a runtime recipe at ' + path)
        return self

    def describe(self, packages):
        requested = self.cfg['systemPackages']
        apt = {p: packages.get(p, packages.get(p + ':amd64')) for p in requested}
        browsers = []
        for b in self.cfg.get('browsers', []):
            registry = self.scope.path(b['app'] + '/node_modules/playwright-core/browsers.json')
            need(registry.is_file(), 'installed Playwright browser registry missing')
            found = json.loads(registry.read_text())
            revision = next(x['revision'] for x in found['browsers'] if x['name'] == 'chromium')
            browsers.append(dict(b, chromium_revision=revision, cache_present=self.scope.path(b['target']).is_dir()))
        return {'node': self.cfg.get('node'), 'system_packages': apt, 'python': list(self.python.values()),
                'npm_ci': sorted(self.npm), 'browser_recipes': browsers,
                'volume_recipes': self.cfg.get('volumes', []), 'docker': self.cfg.get('docker', []),
                'tools': {k: output(*v).splitlines()[0] for k, v in self.cfg.get('versionCommands', {}).items()}}

    def check_recipes(self, stage):
        for path in self.npm:
            need((stage / path / 'package-lock.json').is_file() and (stage / path / 'package.json').is_file(),
                 'npm recipe excluded from staged archive: ' + path)
        for row in self.python.values():
            for k in ('externalRecipe', 'lock'):
                if k in row:
                    need((stage / row[k]).is_file(), 'Python recipe excluded from staged archive: ' + row[k])
            if row['method'] == 'preserved':
                need((stage / row['target'] / 'pyvenv.cfg').is_file(), 'unreproducible venv missing: ' + row['target'])
        for br in self.cfg.get('browsers', []):
            need((stage / br['app'] / 'package-lock.json').is_file(), 'browser lock is missing')
        for image in self.cfg.get('docker', []):
            if image['method'] == 'recipe':
                for p in image['sources']:
                    need((stage / p).is_file(), 'image build input excluded: ' + p)


def system_packages():
    out = output('dpkg-query', '-W', '-f=${db:Status-Abbrev}\t${binary:Package}\t${Version}\n')
    return {name: v for state, name, v in (row.split('\t') for row in out.splitlines()) if state.startswith('ii')}


def package_closure(packages, targets):
    # Record installed dependencies in addition to the curated entry points. This doesn't reinstall the whole OS.
    available = dict(packages)
    for key in packages:
        if ':' in key:
            available.setdefault(key.split(':', 1)[0], packages[key])
    resolved = set()
    pending = set(targets)
    while pending:
        take = sorted(pending)[:100]
        pending.difference_update(take)
        resolved.update(take)
        try:
            deps = output('dpkg-query', '-W', '-f=${Pre-Depends}, ${Depends}\n', *take)
        except Exception as e:
            raise RuntimeError('cannot inventory installed package dependencies') from e
        for line in deps.splitlines():
            for group in line.split(','):
                for choice in group.split('|'):
                    name = re.match(r'^\s*([a-z0-9+.-]+)(?::([^\s(]+))?', choice)
                    if name:
                        pkg = name[1] + (':' + name[2] if name[2] and name[2] != 'any' else '')
                        if pkg in available:
                            if pkg not in resolved:
                                pending.add(pkg)
                            break
    return {p: available[p] for p in sorted(resolved)}
