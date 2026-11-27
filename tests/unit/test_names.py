# SPDX-License-Identifier: GPL-3.0-or-later
"""Names and the Ghidra view (docs/94-phase1.md WP8, WP9): the ScummVM source reader, name propagation on EOB1's
EOB.EXE and INTRO.EXE, and the Ghidra layout's address map.

The propagation and layout checks need the user's installations (tests/local.cfg, key `references`) and the pinned
ScummVM sources (tools/toolchain.lock); they are skipped without them. Ghidra itself is not needed.
Run: python -I -m unittest discover -s tests/unit -p test_names.py
"""
import base64, os, sys, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path[:0] = [os.path.join(ROOT, 'tools', 're'), os.path.join(ROOT, 'tools', 're', 'ghidra'),
                os.path.join(ROOT, 'tests')]
import localcfg  # noqa: E402
import scummvm  # noqa: E402


class ScummVMReader(unittest.TestCase):
    def test_c_strings(self):
        self.assertEqual(scummvm.c_strings(r'"ab\rc", "x" "y",  "\x06\x06""%s", 0, "\101"'),
                         [b'ab\rc', b'xy', b'\x06\x06%s', None, b'A'])

    def test_short_names(self):
        self.assertEqual(scummvm._short('EoB1ChargenStartLevelsDOS'), 'EoB1ChargenStartLevels')
        self.assertEqual(scummvm._short('EoB2ItemNamesDOSEnglish'), 'EoB2ItemNames')

    def test_inf_opcodes(self):
        if not scummvm.root():
            self.skipTest('ScummVM sources not installed (tools/external/)')
        e1, e2 = scummvm.inf_opcodes('eob1'), scummvm.inf_opcodes('eob2')
        self.assertEqual(e1[0], 'oeob_setWallType')
        self.assertEqual(e1[7], 'oeob_printMessage_v1')
        self.assertEqual(e2[7], 'oeob_printMessage_v2')


class Propagation(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        root = localcfg.path('references')
        if not root or not os.path.isdir(root) or not scummvm.root():
            raise unittest.SkipTest('no installations or no ScummVM sources')
        import propagate
        cls.P = propagate
        found = propagate.find_targets([root])
        if 'eob1/eob' not in found or 'eob1/intro' not in found:
            raise unittest.SkipTest('EOB1 EOB.EXE / INTRO.EXE not found')
        cls.progs, cls.gs, cls.pstats, cls.conflicts = propagate.run([found[x] for x in ('eob1/eob', 'eob1/intro',
                                                                                         'eob2/start') if x in found])

    def test_inf_handlers(self):
        P = self.progs['eob1/eob']
        inf = {v[1].lstrip('_') for v in P.names.values()     # seg13.c's tags (names.py sync) override ScummVM's
               if v[2] in ('scummvm', 'hand') and v[1].lstrip('_').startswith('oeob_')}
        self.assertEqual(len(inf), 26)
        self.assertEqual(P.names[('DGROUP', 0x5a4d)][1], 'InfOpcodeTable')

    def test_ase_party(self):
        P = self.progs['eob1/eob']
        name, src = P.names[('DGROUP', 0xf580)][1:3]          # a C module's tag (names.py sync) overrides ASE
        self.assertIn((name, src), [('party', 'ase'), ('_party', 'hand')])
        if 'eob2/start' in self.progs:                       # not [bp-4]: stack locals are not DGROUP
            self.assertIn(self.progs['eob2/start'].names[('DGROUP', 0xe608)][1:3],
                          [('party', 'ase'), ('_party', 'hand')])

    def test_kyra_tables(self):
        P = self.progs['eob1/eob']
        name, src = P.names[('DGROUP', 0x117d)][1:3]          # a far pointer table at an odd DGROUP offset;
        self.assertIn((name, src), [('EoB1ChargenStatStrings', 'scummvm'),   # ovl01.c's tag overrides it
                                    ('_EoB1ChargenStatStrings', 'hand')])
        # C modules' tags (names.py sync) replace some, keeping ScummVM's EoB* names: count both (419 after ovl07)
        self.assertGreaterEqual(sum(1 for v in P.names.values() if v[2] == 'scummvm'
                                    or (v[2] == 'hand' and v[1].lstrip('_').startswith('EoB'))), 410)

    def test_matches(self):
        n, _ins = self.pstats[('eob1/eob', 'eob1/intro')]
        self.assertGreaterEqual(n, 150)
        self.assertEqual(self.conflicts, [])
        for g in self.gs:
            self.assertEqual(len({label for label, _k in g}), len(g), 'one function per program in a group')


class GhidraLayout(unittest.TestCase):
    def test_address_map(self):
        root = localcfg.path('references')
        if not root or not os.path.isdir(root):
            self.skipTest('no installations configured')
        import propagate
        import layout
        import view
        found = propagate.find_targets([root])
        if 'eob1/start' not in found:
            self.skipTest('EOB1 START.EXE not found')
        L = layout.Layout(found['eob1/start'])
        d = L.describe()
        img = base64.b64decode(d['blocks'][0]['bytes'])
        self.assertEqual(len(img), len(L.p.image))
        for at, seg in L.p.relocs.items():                   # segment words relocated by BASE
            self.assertEqual(int.from_bytes(img[at:at + 2], 'little'), (seg + layout.BASE) & 0xFFFF)
        for f in d['functions']:                             # every entry maps back to its database address
            self.assertEqual(view.to_db(f['seg'] * 16 + f['off'], 'func', d, L.p), f['db'])
        self.assertEqual(view.to_db((layout.BASE + L.p.dgroup) * 16 + 0x10, 'data', d, L.p), 'DGROUP:0010')


if __name__ == '__main__':
    unittest.main()
