#!/usr/bin/env python3
"""Exercise the exact shipped selector and decision consumer with synthetic generations."""
import io
import os
from pathlib import Path
import stat
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch

CONTROL = Path(__file__).resolve().parents[1]/'deployment/checked-core/var/lib/nikita-checked'
sys.path[:0] = [str(CONTROL), str(CONTROL/'candidate/usr/local/lib/pi-tools')]
import boot_select as boot
import checked_versions as v
import layout


class CheckedCore(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.store=self.root/'versions/core'
        self.gens=self.store/'generations'; self.gens.mkdir(parents=True,mode=0o700)
        (self.store/'spent').mkdir(mode=0o700)
        self.review=self.root/'review'; (self.review/'receipts').mkdir(parents=True,mode=0o700)
        self.decisions=self.root/'decisions'; self.decisions.mkdir(mode=0o700)
        self.platform='a'*64
        self.s=v.Versions(self.store.parent,'core',lambda key:key==self.platform,writer_uid=os.geteuid())

    def seal(self, text, archive=None):
        p=self.gens/'.pending'; p.mkdir(mode=0o700)
        (p/'code').mkdir(); (p/'code/member').write_text(text)
        (p/'environment').mkdir(); (p/'environment/runtime').write_text('Synthetic lock')
        if archive is not None: (p/'environment/runtime.tar').write_bytes(archive)
        (p/'platform.sha256').write_text(self.platform)
        key, manifest=v.bundle_identity(p,'core',writer_uid=os.geteuid())
        p.rename(self.gens/key)
        return key, manifest

    def test_only_empty_store_is_unattached_without_a_pair(self):
        # The real on-host Unix owner and mode checks are performed by the systemd test.
        with patch.object(boot,'CONTROL',self.root), patch.object(boot,'ARM',self.root/'arm'), \
             patch.object(boot,'directory'), patch.object(boot,'data',Path.read_bytes):
            self.assertEqual(boot.current(),'unattached')
            (self.store/'spent/stale').touch()
            with self.assertRaises(ValueError): boot.current()
            (self.store/'spent/stale').unlink()
            (self.root/'pair.json').write_text('{}')
            with self.assertRaises(FileNotFoundError): boot.current()

    def test_cold_pending_uses_before_and_commit_survives(self):
        a, b = '1'*64, '2'*64
        pair={'base':a,'target':b}
        p={'before':a,'after':b,'prior':None}
        state={'active':b,'previous':a,'pending':p}
        self.assertEqual(boot.choose(pair,state,None,'fresh'), a)
        self.assertEqual(boot.choose(pair,state,{'boot':'old','target':b,'before':a},'fresh'), a)
        self.assertEqual(boot.choose(pair,state,{'boot':'fresh','target':b,'before':a},'fresh'), b)
        self.assertEqual(boot.choose(pair,{**state,'pending':None},None,'fresh'), b)

    def test_materializes_traversable_readonly_mount_sources_with_private_umask(self):
        buffer=io.BytesIO()
        with tarfile.open(fileobj=buffer,mode='w') as archive:
            directory=tarfile.TarInfo('opt/bin'); directory.type=tarfile.DIRTYPE
            archive.addfile(directory)
            executable=tarfile.TarInfo('opt/bin/example'); executable.mode=0o755; executable.size=3
            archive.addfile(executable,io.BytesIO(b'bin'))
        key,_=self.seal('Example source',buffer.getvalue())
        dest=self.root/'projection'
        mask=os.umask(0o077)
        try:
            with patch.object(layout,'version_store',return_value=self.s):layout.materialize(key,dest)
        finally:os.umask(mask)
        for p in (dest,dest/'opt',dest/'opt/bin',dest/'opt/bin/example'):
            self.assertEqual(stat.S_IMODE(p.stat().st_mode),0o755,p)
        self.assertEqual(stat.S_IMODE((dest/'member').stat().st_mode),0o644)

    def test_exact_durable_review_and_rollback(self):
        uid=os.geteuid(); a, base=self.seal('Base'); b, target=self.seal('Target')
        start={'active':a,'previous':None,'pending':None}; v.put(self.s.statefile,start)
        ids={'base':a,'target':b,'launcher':'b'*64}
        review={**target,**ids,'nonce':'c'*64,'issued':1,'diff':'Synthetic test change.'}
        for kind,loaded,manifest in [('test',b,target),('rollback',a,base)]:
            evidence={**manifest,**ids,'kind':kind,'loaded':loaded,'healthy':True}
            review[kind]=v.digest(evidence)
            v.put(self.review/'receipts'/(review[kind]+'.json'),evidence)
        v.put(self.review/'pending.json',review)
        digest=v.digest(review)
        attempts=[]
        def reload(key):
            attempts.append(key)
            return key==a
        def apply(key=digest):return self.s.apply_core(a,b,self.review,self.decisions,uid,reload,review_id=key)
        with self.assertRaises(FileNotFoundError): apply()
        self.assertEqual(self.s.state(),start)
        v.put(self.decisions/'wrong.json',{'approved':True})
        self.assertFalse(attempts)
        (self.decisions/(digest+'.ok')).write_text(digest)
        with self.assertRaises(PermissionError): apply('d'*64)
        self.assertEqual(self.s.state(),start)
        result=apply(); self.assertEqual(result,{'active':a,'rolledBack':True,'failed':b})
        self.assertEqual(attempts,[b,a]); self.assertEqual(self.s.state(),start)
        self.assertEqual((self.store/'spent'/digest).read_text(),b)
        with self.assertRaises(FileExistsError): apply()
        self.assertEqual(attempts,[b,a])


if __name__=='__main__': unittest.main()
