#!/usr/bin/env python3
"""Offline diary acceptance against two temporary bare Git repositories."""
import base64
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

LIB=Path(__file__).resolve().parents[1]/'rootfs/usr/local/lib'
sys.path[:0]=[str(LIB/'pi-nikita-notes'),str(LIB/'nikita-notes-publisher')]
from publisher import Diary, GitNotes, NotesError, target
from notes_publisher import publication

JPEG = b'\xff\xd8\xfffixture\xff\xd9'
OGG = b'OggSfixtureOpusHead'
BRANCH = 'refs/heads/notes/lab'
PREFIX = 'notes/test-diary/'

def git_init(path):
    subprocess.run(['/usr/bin/git','init','-q','--bare','--template=',str(path)],check=True)

def commit(git, tree, parent=None):
    return git.git('commit-tree',tree,*(['-p',parent] if parent else []),data=b'Fixture\n').decode().strip()

class Notes(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        folder = Path(tmp.name)
        self.remote, self.local = folder/'upstream.git', folder/'sealed.git'
        git_init(self.remote); git_init(self.local)
        self.g = GitNotes(self.local,remote=str(self.remote),branch=BRANCH,prefix=PREFIX)
        blob = self.g.git('hash-object','-w','--stdin',data=b'').decode().strip()
        media = self.g.git('mktree',data=f'100644 blob {blob}\t.gitkeep\n'.encode()).decode().strip()
        notes = self.g.git('mktree',data=f'040000 tree {media}\ttest-diary\n'.encode()).decode().strip()
        tree = self.g.git('mktree',data=f'040000 tree {notes}\tnotes\n'.encode()).decode().strip()
        self.seed = commit(self.g,tree)
        self.main_tree = self.g.git('mktree',data=f'100644 blob {blob}\tmain-code.txt\n'.encode()).decode().strip()
        self.main = commit(self.g,self.main_tree)
        self.g.git('push',str(self.remote),self.seed+':'+BRANCH,self.main+':refs/heads/main')
        drafts = folder/'drafts'; drafts.mkdir(mode=0o700)
        self.grants = {}; self.invocations = []
        def media(action,prompt):
            self.invocations.append((action,prompt))
            return JPEG if action=='illustrate' else OGG
        self.diary = Diary(drafts,self.g,media,lambda:self.grants,repository='example/lab')

    def go(self, action, **kwargs):
        return self.diary.execute({'action':action,**kwargs})

    def test_persistence_consent_media_scope_and_repeat(self):
        slug='entry-one'; caption='A synthetic draft.\n\n![Fixture](sketch.jpg)\n\n[Voice](voice.ogg)'
        self.assertEqual(self.go('save',slug=slug,revision=0,markdown=caption)['revision'],1)
        self.assertEqual(self.go('illustrate',slug=slug,revision=1,name='sketch',prompt='A fixture')['revision'],2)
        self.assertEqual(self.go('speak',slug=slug,revision=2,name='voice',prompt='Fixture voice')['revision'],3)
        self.go('illustrate',slug=slug,revision=3,name='unused',prompt='Private candidate')
        self.go('save',slug='index',revision=0,markdown='[Entry](entry-one/README.md)')
        self.go('save',slug='still-private',revision=0,markdown='PRIVATE-SENTINEL')
        self.assertEqual(self.g.head(),self.seed)
        self.assertEqual(self.go('read',slug=slug)['assets'],['sketch.jpg','unused.jpg','voice.ogg'])
        self.assertEqual(os.stat(self.diary.path/'drafts.sqlite3').st_mode&0o777,0o600)
        with self.assertRaisesRegex(NotesError,'revision'):
            self.go('publish',slug=slug,revision=3,assets=['sketch.jpg'])
        r=self.go('publish',slug=slug,revision=4,assets=['sketch.jpg','voice.ogg']); h=r['commit']
        self.assertTrue(r['new_commit']); self.assertEqual(self.g.head(),h)
        self.assertEqual(r['url'],f'https://github.com/example/lab/blob/{h}/{PREFIX}{slug}/README.md')
        self.assertTrue(self.g.git('rev-list','--parents','-n1',h).decode().endswith(self.seed+'\n'))
        self.assertEqual(set(self.g.tree(h)),{PREFIX+'.gitkeep',*(PREFIX+slug+'/'+x for x in ('README.md','sketch.jpg','voice.ogg'))})
        self.assertFalse(self.go('publish',slug=slug,revision=4,assets=['voice.ogg','sketch.jpg'])['new_commit'])
        self.assertEqual(self.go('publish',slug='index',revision=1,assets=[])['path'],PREFIX+'README.md')
        main = self.g.git('ls-remote',str(self.remote),'refs/heads/main').decode().split()[0]
        self.assertEqual(main,self.main)
        self.assertNotIn(b'PRIVATE-SENTINEL',self.g.git('log','-p',self.g.head()))
        self.assertEqual(self.go('read',slug=slug)['published'],h)

    def test_deny_unapproved_and_scope_escape(self):
        slug='entry'; mark='a'*32
        for bad in ('../main','a/b','a\\b','https://invalid','a\x00b'):
            with self.assertRaises(NotesError): self.go('save',slug=bad,revision=0,markdown='Fixture')
        for extra in ({'branch':'main'},{'repo':'/tmp/unrelated'},{'command':'x'}):
            with self.assertRaises(NotesError): self.go('list',**extra)
        self.go('save',slug=slug,revision=0,markdown='A fixture. {{quote:'+mark+'}}')
        with self.assertRaisesRegex(NotesError,'consent'): self.go('publish',slug=slug,revision=1,assets=[])
        self.assertEqual(self.g.head(),self.seed)
        self.grants[mark]='Verified synthetic excerpt.'
        result=self.go('publish',slug=slug,revision=1,assets=[])
        self.assertIn(b'Verified synthetic excerpt.',self.g.git('show',result['commit']+':'+PREFIX+slug+'/README.md'))
        with self.assertRaises(NotesError): self.go('publish',slug=slug,revision=1,assets=['unrelated.jpg'])
        with self.assertRaises(NotesError): self.g.publish(slug,{'outside.txt':b'Bad'})
        with self.assertRaises(NotesError): self.g.publish(slug,{PREFIX+'elsewhere/README.md':b'Bad'})
        self.g.git('push','--force',str(self.remote),self.main+':'+BRANCH)
        with self.assertRaisesRegex(NotesError,'Unexpected path'):
            self.go('publish',slug=slug,revision=1,assets=[])

    def test_target_cannot_select_main_or_an_arbitrary_path(self):
        path = self.diary.path/'target.json'
        cfg = {'repository':'example/lab','branch':'notes/lab','prefix':PREFIX}
        import json
        path.write_text(json.dumps(cfg))
        self.assertEqual(target(path),('example/lab',BRANCH,PREFIX))
        for bad in ({'branch':'main'},{'prefix':'../notes/'},{'repository':'example/lab;echo'}):
            path.write_text(json.dumps({**cfg,**bad}))
            with self.assertRaises(NotesError): target(path)

    def test_local_publisher_cannot_publish_elsewhere(self):
        encode = lambda x:base64.b64encode(x).decode()
        page = PREFIX+'entry/README.md'
        pages = {page:encode(b'Fixture.'), PREFIX+'entry/voice.ogg':encode(OGG)}
        for request in ({'slug':'entry','files':pages,'branch':'main'},
                        {'slug':'entry','files':{**pages,'README.md':encode(b'Other')}},
                        {'slug':'entry','files':{**pages,PREFIX+'other/README.md':encode(b'Other')}},
                        {'slug':'entry','files':{page:encode(b'{{quote:unresolved}}')}},
                        {'slug':'entry','files':{page:encode(b'Fixture.'),PREFIX+'entry/bad.jpg':encode(b'<script/>')}}):
            with self.assertRaises((NotesError,ValueError)):
                publication(self.g,request)
        self.assertEqual(self.g.head(),self.seed)
        result = publication(self.g,{'slug':'entry','files':pages})
        self.assertTrue(result['changed'])
        self.assertEqual(set(self.g.tree(result['commit'])),{PREFIX+'.gitkeep',*pages})

if __name__=='__main__':
    unittest.main()
