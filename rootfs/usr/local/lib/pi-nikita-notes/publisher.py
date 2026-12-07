"""Private diary state and a path-scoped Git publisher. No shell or checkout."""
import base64
import fcntl
import hashlib
import json
import os
import re
import sqlite3
import subprocess
import tempfile
from pathlib import Path

BRANCH = 'refs/heads/notes/nikita'
PREFIX = 'notes/nikita/'
STATE = Path('/var/lib/nikita-notes')
CONFIG = Path('/etc/pi-web-instance/nikita-notes')
NAME = r'[a-z0-9][a-z0-9-]{0,62}'
ASSET = NAME + r'\.(?:jpg|ogg)'
QUOTE = re.compile(r'\{\{quote:([a-f0-9]{32})\}\}')
MAX_BODY = 60000
MAX_MEDIA = 3 * 1024 * 1024
SHAPES = {'list':(), 'read':('slug',), 'save':('slug','revision','markdown'),
          'illustrate':('slug','revision','name','prompt'), 'speak':('slug','revision','name','prompt'),
          'publish':('slug','revision','assets')}

class NotesError(ValueError):
    pass

def need(ok, message):
    if not ok:
        raise NotesError(message)

def target(path):
    """The operator chooses one GitHub repository and one diary namespace."""
    data = json.loads(path.read_bytes())
    need(type(data) is dict and set(data)=={'repository','branch','prefix'}, 'Invalid diary target.')
    repo, branch, prefix = (data[key] for key in ('repository','branch','prefix'))
    valid = lambda pattern, value: type(value) is str and re.fullmatch(pattern, value) is not None
    need(valid(r'[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9][A-Za-z0-9_.-]{0,99}', repo) and not repo.endswith('.git')
         and valid('notes/'+NAME, branch) and valid('notes/'+NAME+'/', prefix), 'Invalid diary target.')
    return repo, 'refs/heads/'+branch, prefix

def target_id(repository, branch, prefix):
    return hashlib.sha256(json.dumps([repository,branch,prefix],separators=(',',':')).encode()).hexdigest()

def valid_path(path, prefix=PREFIX):
    if path in (prefix+'.gitkeep', prefix+'README.md'):
        return True
    return re.fullmatch(re.escape(prefix) + NAME + r'/(?:README\.md|' + ASSET + ')', path) is not None

class GitNotes:
    def __init__(self, path, *, remote, branch=BRANCH, prefix=PREFIX):
        self.path, self.remote, self.branch, self.prefix = path, remote, branch, prefix
        self.env = {'PATH':'/usr/bin:/bin', 'HOME':'/nonexistent', 'GIT_CONFIG_NOSYSTEM':'1',
                    'GIT_CONFIG_GLOBAL':'/dev/null', 'GIT_TERMINAL_PROMPT':'0', 'LANG':'C.UTF-8',
                    'GIT_AUTHOR_NAME':'Pi Web Notes', 'GIT_AUTHOR_EMAIL':'pi-web-notes@users.noreply.github.com',
                    'GIT_COMMITTER_NAME':'Pi Web Notes', 'GIT_COMMITTER_EMAIL':'pi-web-notes@users.noreply.github.com'}

    def git(self, *args, data=None, index=None):
        env = self.env if index is None else {**self.env,'GIT_INDEX_FILE':str(index)}
        cp = subprocess.run(['/usr/bin/git','--git-dir',str(self.path),'-c','core.hooksPath=/dev/null',*args],
                            input=data,capture_output=True,env=env,timeout=22)
        if cp.returncode:
            raise NotesError('Git operation was not verified. Check the branch; no automatic retry.')
        return cp.stdout

    def head(self):
        raw = self.git('ls-remote','--refs',self.remote,self.branch).decode().splitlines()
        need(len(raw)==1, 'Dedicated diary branch is not configured.')
        match = re.fullmatch(r'([a-f0-9]{40})\t'+re.escape(self.branch), raw[0])
        need(match is not None, 'Unexpected published ref.')
        return match[1]

    def tree(self, ref):
        tree = {}
        for row in self.git('ls-tree','-rz','--full-tree',ref).split(b'\0'):
            if not row:
                continue
            info, path = row.decode().split('\t',1)
            mode, kind, oid = info.split()
            need(mode=='100644' and kind=='blob' and valid_path(path,self.prefix), 'Unexpected path or object on the diary branch.')
            tree[path] = oid
        return tree

    def publish(self, slug, files):
        prefix = self.prefix
        path = prefix if slug=='index' else prefix+slug+'/'
        need(set(files) and all(valid_path(k,prefix) and k.startswith(path) for k in files), 'Publication exceeds the diary area.')
        if slug=='index':
            need(set(files)=={prefix+'README.md'}, 'Index cannot include entry files.')
        old = self.head()
        self.git('fetch','--no-tags','--no-recurse-submodules',self.remote,self.branch)
        need(self.git('rev-parse','FETCH_HEAD').decode().strip()==old, 'Branch moved while preparing publication.')
        prior = self.tree(old)
        owned = {k for k in prior if k.startswith(path)} if slug!='index' else {k for k in prior if k==prefix+'README.md'}
        new = {name:self.git('hash-object','-w','--stdin',data=body).decode().strip() for name,body in files.items()}
        if {k:prior[k] for k in owned}==new:
            return old, False
        with tempfile.TemporaryDirectory(dir=self.path.parent) as tmp:
            index = Path(tmp)/'index'
            self.git('read-tree',old,index=index)
            for k in owned - new.keys():
                self.git('update-index','--force-remove','--',k,index=index)
            for name,oid in new.items():
                self.git('update-index','--add','--cacheinfo','100644',oid,name,index=index)
            tree = self.git('write-tree',index=index).decode().strip()
            expected = {**{k:v for k,v in prior.items() if k not in owned}, **new}
            need(self.tree(tree)==expected, 'Publication diff exceeds the selected diary entry.')
        commit = self.git('commit-tree',tree,'-p',old,data=('Notes: '+slug+'\n').encode()).decode().strip()
        try:
            self.git('push','--porcelain','--no-follow-tags',self.remote,commit+':'+self.branch)
        except (NotesError, subprocess.TimeoutExpired):
            # Never repeat a send; only a separate read can confirm an uncertain push.
            if self.head()!=commit:
                raise NotesError('The push was not verified. Check the branch before trying again.') from None
        need(self.head()==commit, 'New commit could not be verified on GitHub.')
        return commit, True

class Diary:
    def __init__(self, path, publisher, make_media, consents, *, repository=None):
        self.path, self.publisher, self.make_media, self.consents = path, publisher, make_media, consents
        self.repository = repository

    def execute(self, req):
        need(type(req) is dict and type(req.get('action')) is str and req['action'] in SHAPES, 'Unknown diary action.')
        action = req['action']
        need(set(req)=={'action',*SHAPES[action]}, 'Unexpected diary arguments.')
        os.umask(0o077)
        with (self.path/'lock').open('ab') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            with sqlite3.connect(self.path/'drafts.sqlite3', timeout=5) as db:
                db.executescript('''CREATE TABLE IF NOT EXISTS draft(slug TEXT PRIMARY KEY, rev INTEGER NOT NULL, body TEXT NOT NULL, receipt TEXT);
                  CREATE TABLE IF NOT EXISTS asset(slug TEXT NOT NULL, name TEXT NOT NULL, blob BLOB NOT NULL, PRIMARY KEY(slug,name));''')
                return self.turn(db, action, req)

    def turn(self, db, action, req):
        if action=='list':
            return {'drafts':[{'slug':s,'revision':r,'published':p} for s,r,p in db.execute('SELECT slug,rev,receipt FROM draft ORDER BY slug')]}
        slug = req['slug']
        need(type(slug) is str and re.fullmatch(NAME,slug), 'Use a simple lowercase entry slug or index.')
        row = db.execute('SELECT rev,body,receipt FROM draft WHERE slug=?',(slug,)).fetchone()
        revision, markdown, receipt = row or (0,'',None)
        names = [name for name, in db.execute('SELECT name FROM asset WHERE slug=? ORDER BY name',(slug,))]
        if action=='read':
            return {'slug':slug,'revision':revision,'markdown':markdown,'assets':names,'published':receipt}
        need(type(req['revision']) is int and revision==req['revision'], 'Draft changed; read the current revision first.')
        if action=='save':
            text = req['markdown']
            need(type(text) is str and '\x00' not in text and len(text.encode())<=MAX_BODY, 'Invalid or oversized Markdown.')
            if not row:
                need(db.execute('SELECT count(*) FROM draft').fetchone()[0]<250, 'Draft storage limit reached.')
            db.execute('INSERT INTO draft VALUES(?,?,?,?) ON CONFLICT(slug) DO UPDATE SET rev=excluded.rev,body=excluded.body',
                       (slug,revision+1,text,receipt))
            return {'saved':True,'revision':revision+1,'public':False}
        need(row is not None, 'Save the draft first.')
        if action in ('illustrate','speak'):
            name, prompt = req['name'], req['prompt']
            ext = '.jpg' if action=='illustrate' else '.ogg'
            need(slug!='index' and type(name) is str and re.fullmatch(NAME,name), 'Invalid attachment name.')
            name += ext
            need((name in names or len(names)<6) and type(prompt) is str and 0<len(prompt)<=(3900 if ext=='.jpg' else 1400), 'Invalid media brief or attachment limit.')
            used = db.execute('SELECT coalesce(sum(length(blob)),0) FROM asset WHERE slug<>? OR name<>?',(slug,name)).fetchone()[0]
            need(used + MAX_MEDIA <= 128*1024*1024, 'Private media limit reached.')
            raw = self.make_media(action,prompt)
            signature = raw.startswith(b'\xff\xd8\xff') and raw.endswith(b'\xff\xd9') if ext=='.jpg' else raw.startswith(b'OggS') and b'OpusHead' in raw[:128]
            need(0<len(raw)<=MAX_MEDIA and signature, 'The existing media worker returned an unsupported file.')
            db.execute('INSERT OR REPLACE INTO asset VALUES(?,?,?)',(slug,name,raw))
            db.execute('UPDATE draft SET rev=rev+1 WHERE slug=?',(slug,))
            return {'attachment':name,'revision':revision+1,'public':False,
                    **({'jpeg':base64.b64encode(raw).decode()} if ext=='.jpg' and len(raw)<=720000 else {})}
        assets = req['assets']
        need(type(assets) is list and len(assets)<=6 and all(type(n) is str and n in names for n in assets)
             and len(set(assets))==len(assets), 'Choose only existing private attachments explicitly.')
        need(markdown.strip(), 'Cannot publish an empty diary page.')
        # Verbatim material may enter via exact quote slots backed by operator-verified author consent.
        needed = set(QUOTE.findall(markdown))
        need('{{quote:' not in QUOTE.sub('',markdown), 'Malformed consent reference.')
        if needed:
            grants = self.consents()
            need(needed <= grants.keys(), 'At least one quoted excerpt has no verified author consent.')
            markdown = QUOTE.sub(lambda m: grants[m[1]],markdown)
        need(len(markdown.encode())<=MAX_BODY, 'Publication exceeds the Markdown limit.')
        area = self.publisher.prefix
        prefix = area if slug=='index' else area+slug+'/'
        files = {prefix+'README.md':markdown.encode()}
        for name in assets:
            files[prefix+name] = db.execute('SELECT blob FROM asset WHERE slug=? AND name=?',(slug,name)).fetchone()[0]
        commit, changed = self.publisher.publish(slug,files)
        db.execute('UPDATE draft SET receipt=? WHERE slug=?',(commit,slug))
        return {'commit':commit,'new_commit':changed,'path':prefix+'README.md',
                **({'url':f'https://github.com/{self.repository}/blob/{commit}/{prefix}README.md'} if self.repository else {})}
