# SPDX-License-Identifier: GPL-3.0-or-later
"""Exit criterion E4: gamedir.py identifies every supported installation and refuses unknown or modified files.

Needs the user's installations (tests/local.cfg, key `references`); skipped when they are not configured.
Run: python -I -m unittest discover -s tests/unit
"""
import os, shutil, sys, tempfile, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path[:0] = [os.path.join(ROOT, 'tools'), os.path.join(ROOT, 'tests')]
import gamedir, localcfg  # noqa: E402

PROGRAMS = {'START.EXE', 'EOB.EXE', 'INTERP.EXE', 'CHGEN.EXE'}


def installations(root):
    for d, _dirs, files in os.walk(root):
        if PROGRAMS & {f.upper() for f in files}:
            yield d


class GameDir(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root = localcfg.path('references')
        if not cls.root or not os.path.isdir(cls.root):
            raise unittest.SkipTest('no installations configured (tests/local.cfg: references)')
        cls.variants = gamedir.load_versions()
        cls.found = {}
        for d in installations(cls.root):
            rep = gamedir.identify(d, cls.variants)
            cls.found[d] = rep

    def test_every_variant_found(self):
        ids = {r['variant'] for r in self.found.values() if r['variant']}
        self.assertEqual(ids, set(self.variants), 'variants not found in the configured installations')

    def test_identified_dirs_are_clean(self):
        for d, rep in self.found.items():
            if rep['variant']:
                self.assertEqual((rep['missing'], rep['modified'], rep['unknown']), ([], [], []), d)

    def _copy(self, vid):
        src = next(d for d, r in self.found.items() if r['variant'] == vid)
        tmp = tempfile.mkdtemp(prefix='eob-gamedir-')
        self.addCleanup(shutil.rmtree, tmp)
        for f in os.listdir(src):
            if os.path.isfile(os.path.join(src, f)):
                shutil.copy(os.path.join(src, f), tmp)
        return tmp

    def test_modified_file_refused(self):
        tmp = self._copy('eob1-1.7-cd')
        p = os.path.join(tmp, 'START.EXE')
        data = bytearray(gamedir.readfile(p))
        data[0x200] ^= 1
        with open(p, 'wb') as f:
            f.write(data)
        rep = gamedir.identify(tmp, self.variants)
        self.assertIsNone(rep['variant'])
        self.assertIn('START.EXE', rep['modified'])

    def test_unknown_file_refused(self):
        tmp = self._copy('eob1-1.7-cd')
        with open(os.path.join(tmp, 'HACK.OVL'), 'wb') as f:
            f.write(bytes(16))
        rep = gamedir.identify(tmp, self.variants)
        self.assertIsNone(rep['variant'])
        self.assertIn('HACK.OVL', rep['unknown'])
        self.assertEqual(gamedir.identify(tmp, self.variants, allow_extra=True)['variant'], 'eob1-1.7-cd')

    def test_missing_file_refused(self):
        tmp = self._copy('eob2-1.1-gog-en')
        os.remove(os.path.join(tmp, 'MGA.OVL'))
        rep = gamedir.identify(tmp, self.variants)
        self.assertIsNone(rep['variant'])
        self.assertIn('MGA.OVL', rep['missing'])

    def test_saves_may_differ(self):
        tmp = self._copy('eob1-1.7-cd')
        for name, body in (('EOBDATA.SAV', b'x'), ('LEVELS.TMP', b'yy')):
            with open(os.path.join(tmp, name), 'wb') as f:
                f.write(body)
        rep = gamedir.identify(tmp, self.variants)
        self.assertEqual(rep['variant'], 'eob1-1.7-cd')
        self.assertEqual(rep['mutable_diff'], ['EOBDATA.SAV', 'LEVELS.TMP'])

    def test_pristine_from_gog_eyepak(self):
        src = next(d for d, r in self.found.items() if r['variant'] == 'eob1-1.7-gog')
        out = tempfile.mkdtemp(prefix='eob-mat-')
        self.addCleanup(shutil.rmtree, out)
        self.assertEqual(gamedir.materialize(src, out, 'eob1-1.7-cd', self.variants), 'eob1-1.7-cd')
        self.assertEqual(gamedir.identify(out, self.variants)['variant'], 'eob1-1.7-cd')


if __name__ == '__main__':
    unittest.main()
