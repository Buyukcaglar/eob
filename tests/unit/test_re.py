# SPDX-License-Identifier: GPL-3.0-or-later
"""Phase 1 analysis tools (docs/94-phase1.md): program model, library matching, recursive-descent disassembly.

Checks per target program: the FBOV model is consistent (every overlay fixup names a segment-table entry, every stub
entry decodes), the Borland startup code and library modules are found, the disassembly has no conflicts inside
trusted code, every code byte is classified (X1: no unknown bytes), every relocated segment word in code lies in
an instruction operand, a table or data (X5), every indirect call and jump has its target set (X2), every offset
candidate gets a class (X6, offsets.py) and the words padded builds proved keep theirs (docs/96-phase2.md WP7), and
code the harness block trace saw executed (tools/re/runcov.py) is
decoded at the entries that needed a rule or a hint. The library check needs the original compilers in
tools/external/ as well.

Needs the user's installations (tests/local.cfg, key `references`); skipped when they are not configured.
Run: python -I -m unittest discover -s tests/unit
"""
import hashlib, os, sys, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path[:0] = [os.path.join(ROOT, 'tools', 're'), os.path.join(ROOT, 'tests')]
import localcfg  # noqa: E402
from image import Program  # noqa: E402
import cfg  # noqa: E402
import libmatch  # noqa: E402
import offsets  # noqa: E402

# label, file, size, SHA-1 (tests/golden/versions.tsv), minimum library code segments matched (floors from
# 2026-11-03)
TARGETS = [
    ('EOB1 EOB.EXE', 'EOB.EXE', 264480, 'f2bb352fbb1556d03aced278a026886817e4c2df', 78),
    ('EOB1 INTRO.EXE', 'INTRO.EXE', 88032, 'ae2c50493473d6320785bbdf1242eab91cf91244', 78),
    ('EOB1 START.EXE', 'START.EXE', 8652, '897c34e6d4f199e6cc1d58f32fe16dacd1430b3c', 34),
    ('EOB1 CGA.OVL', 'CGA.OVL', 13271, '20902a3fb33501244577838bd7e68869bebdfec7', 0),
    ('EOB1 EGA.OVL', 'EGA.OVL', 10594, '8f8138c1b45b540e680f182b998f013374ed3450', 0),
    ('EOB1 MCGA.OVL', 'MCGA.OVL', 11832, '44b1617ba3247506e56cbd9d8a8bc33a7e9efaf4', 0),
    ('EOB1 TGA.OVL', 'TGA.OVL', 11440, '076571fdba46d489b0710bb053f814d8bae27248', 0),
    ('EOB2 START.EXE', 'START.EXE', 333328, '197c98df140070b3e5aa0123768167f90f46809f', 83),
    ('EOB2 SETUP.EXE', 'SETUP.EXE', 16866, '563099b75328006fc1135336263e316f90609981', 52),
    ('EOB2 MGA.OVL', 'MGA.OVL', 9994, '52a03c755df301accfd6f2f39ed7b802d6c24f85', 0),
    ('EOB2 XGA.OVL', 'XGA.OVL', 12587, '2f81ac1c0ef7c0befb059fcfeb9c12cf6f299b63', 0),
    ('EOB3 CHGEN.EXE', 'CHGEN.EXE', 152512, 'a09e666415f5f9ca92d4d505d5104f86ce5667c6', 87),
]

# Entries executed in the harness traces (eob1/eob2-newparty) that the plain recursive descent missed, with the rule
# or hint that finds them now: address, expected byte class.
RUNTIME = {
    'EOB1 EOB.EXE': [('0000:7923', 'insn'),     # C0 _INIT_ table (IGROUP), near
                     ('1e8b:08c9', 'insn'),     # C0 _INIT_ table, far: overlay manager initialisation
                     ('0000:4f94', 'table'),    # sound driver command table, DS = CS form
                     ('0000:4271', 'insn'),     # first entry of that table
                     ('0000:4e7d', 'insn'),     # per-channel routine stored in [di+29h] (near_slots)
                     ('1a72:017a', 'insn'),     # mouse event handler, INT 33h AX=000Ch
                     ('1e8b:08c7', 'insn')],    # overlay manager hook default (hints.tsv)
    'EOB1 START.EXE': [('0000:1a33', 'insn'),   # C0 _INIT_ table (IGROUP), small model
                       ('0000:056a', 'insn'),   # video probe table in DGROUP (hints.tsv)
                       ('0000:153c', 'insn')],  # loader copied to the top of memory (hints.tsv)
    'EOB2 START.EXE': [('0000:8723', 'insn'),   # C0 _INIT_ table (DGROUP in BC++ 2.0)
                       ('1b7a:04c7', 'insn'),   # overlay read routine in the stub header es:[18h] (near_slots)
                       ('1b7a:1257', 'insn')],  # overlay manager hook default (hints.tsv)
}

# Words whose X6 class a padded build proved (docs/96-phase2.md WP7): address of the word, expected class.
OFFSETS = {
    'EOB1 EOB.EXE': [('o20f6:0d3b', 'constant'),    # key 8001h of a search switch at an odd address (cs:0d33)
                     ('0ef3:0d8b', 'offset'),       # 'imul dx / add ax, 0F580h / mov [bp-4], ax / mov [bp-2], ds'
                     ('08e6:08bd', 'offset'),       # 'imul dx / add ax, 0F582h / push ax' after 'push ds': a name
                     ('0bd2:0722', 'offset'),       # 'push ds / mov ax, 37E1h / jmp short L / ... L: push ax'
                     ('0a72:044c', 'offset'),       # '[bx+175Ah]', as the same module's executed reads of it
                     ('o2116:0039', 'offset'),      # 'imul dx / add ax, 0B894h / ... / mov [bx+0EF6Ah], ax' + DS
                     ('2318:0004', 'unsure'),       # 26FFh: a 'string start' next to a word of the same value
                     ('17a6:0822', 'constant'),     # 'add di, 1FFEh / call / sub di, 1FB2h': CGA interlace, a string
                     ('08e6:15ef', 'offset'),       # 'shl ax, 1 / pop dx / add dx, ax / add dx, 329Bh' + DS
                     ('17a6:06f4', 'constant'),     # 'stosb / ... / add di, 1FFEh': the CGA screen's next line
                     ('0ef3:2215', 'offset')],      # 'imul dx / add ax, 0F5D5h / jmp short L / ... L: far store'
    'EOB1 CGA.OVL': [('0000:078b', 'constant'),     # 'add di, 1FB0h / jmp short top': the next scan line
                     ('0000:30d3', 'offset')],      # 'mov dx, 1F9h / je L / ... L: xchg bx, dx / xlat': a path
    'EOB1 INTRO.EXE': [('0000:039c', 'offset'),     # sound table pointers, stored to a pointer variable
                       ('0000:020c', 'offset'),     # note table pointers, the same; the table ends at 0218h
                       ('0000:0218', 'unsure'),     # ... where its entries point: text, not a pointer
                       ('0000:0407', 'offset'),     # 'mov ax, 416h': the table base added to its own entries
                       ('0000:03fe', 'constant'),   # 'mov cx, 12Ch': the count of that loop
                       ('0000:432f', 'constant'),   # 'mov si, 20h' through DS = 0: the timer vector
                       ('0892:006d', 'offset'),     # setvect(3Fh, MK_FP(seg16, 0)): a handler at seg:0000
                       ('0923:02b5', 'offset')],    # 'mov ax, cs:[8084h]': DGROUP:28C4 through seg05's own frame
    'EOB1 MCGA.OVL': [('0000:0e24', 'offset'),      # 'mov ah, cs:[bp+20Ch]': BP indexes the colour map
                      ('0000:28c3', 'offset'),      # 'mov bx, 30Ch': its xlat comes 35 instructions later
                      ('0000:2af5', 'offset')],     # the same, behind 'xchg bx, dx' pairs
    'EOB1 EGA.OVL': [('0000:179e', 'offset'),       # 'mov cx, 0C1h / xor cx, si': its own state block compared
                     ('0000:24a3', 'offset')],      # 'mov bx, 18Fh / ... / xlat cs:[bx]'
    'EOB1 TGA.OVL': [('0000:1d09', 'offset')],      # 'mov bx, 30Ah / ... / je N / mov ah, al / xlat cs:[bx]'
    'EOB2 START.EXE': [('0000:024c', 'offset'),     # sound table pointers, as in EOB1's INTRO.EXE
                       ('1b7a:0370', 'offset'),     # OVRMAN's __OvrHeapPtr through _OVRGROUP_ (hints.tsv)
                       ('21b0:07ab', 'offset'),     # 'push ds / mov ax, si / add ax, 0F1ECh / push ax': word wrap
                       ('o2aba:0039', 'offset'),    # 'add ax, 0A360h / ... / mov [bx+m+2], ds / mov [bx+m], ax'
                       ('1a68:06d2', 'constant'),   # 'stosb / ... / add di, 1FFEh': the CGA screen's next line
                       ('08ae:00cb', 'constant'),   # 'mov dx, [d_e4ce] / add dx, 1770h': 6000 bytes into a far block
                       ('o2aba:0139', 'offset'),    # 'mov al, [bx+92h]': EoB2DscDimData1 below 100h (hints.tsv)
                       ('0997:1964', 'offset'),     # 'pop dx / add dx, ax / add dx, 30E6h': a proximity table row
                       ('o2b03:0741', 'constant')], # 'mov dx, [bp+6] / add dx, ax / add dx, 0DDh': a field
    'EOB2 SETUP.EXE': [('0000:024e', 'offset'),     # int86(10h, &regs, &regs): int86 passes them on to int86x
                       ('0000:0c83', 'offset'),     # 'mov ax, 0C24h / push ax / call / inc sp / inc sp': a buffer
                       ('0000:1040', 'offset')],    # the string ' ' of a routine that keeps it in SI past a call
    'EOB2 XGA.OVL': [('0000:23ed', 'offset'),       # 'push cs / pop dx / mov ax, 312Bh / ... / retf': DX:AX
                     ('0000:236a', 'constant'),     # 'neg bx / add bx, 100h / ... / mov cs:[bx+2F2Bh], al'
                     ('0000:1699', 'constant'),     # 'mov bx, 100h / L: mov al, cs:[bx+322Ah]': an index
                     ('0000:0bbc', 'offset')],      # 'mov si, 322Bh / push ds / push si'
    'EOB2 MGA.OVL': [('0000:11c6', 'offset'),       # 'mov ah, cs:[bp+260Ah]': a buffer in the uninitialised tail
                     ('0000:1e96', 'offset'),       # 'push cs / pop dx / mov ax, 250Ah': DX:AX, as XGA.OVL
                     ('0000:1f39', 'offset'),       # glyph masks: 24 pointers at an odd address, each to a list
                     ('0000:1f69', 'offset')],      # ... of 8 pointers ('mov bp, cs:[bp+T] / mov bp, cs:[bp]')
    'EOB3 CHGEN.EXE': [('0000:21b7', 'constant'),   # setvect(24h, ...) by 'push cs / call near' (CS: no argument)
                       ('0b8a:016f', 'offset'),     # 'shl ax, cl / add ax, 7CCh / ... / les bx, [bp-4]': a record
                       ('o1593:096c', 'offset'),    # 'mov word ptr [bp-4], 3DEh / ... / push [bp-2] / push [bp-4]'
                       ('0416:4253', 'constant')],  # 'mov bx, 0FFh / L: mov al, [bx+16A6h] / ... / dec bx / jge L'
}


def find(root, name, size, sha1):
    for d, _dirs, files in os.walk(root):
        for f in files:
            if f.upper() != name:
                continue
            p = os.path.join(d, f)
            if size is not None and os.path.getsize(p) != size:
                continue
            with open(p, 'rb') as fh:
                data = fh.read()
            if sha1 is None or hashlib.sha1(data).hexdigest() == sha1:
                return p
    return None


class Analysis(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        root = localcfg.path('references')
        if not root or not os.path.isdir(root):
            raise unittest.SkipTest('no installations configured (tests/local.cfg: references)')
        cls.paths = {}
        for label, name, size, sha1, nlib in TARGETS:
            p = find(root, name, size, sha1)
            if p:
                cls.paths[label] = (p, nlib)

    def test_fbov_model(self):
        for name in ('EOB1 EOB.EXE', 'EOB2 START.EXE', 'EOB3 CHGEN.EXE'):
            if name not in self.paths:
                continue
            p = Program(self.paths[name][0])
            self.assertEqual(p.kind, 'fbov', name)
            for ovl in p.overlays.values():
                for at, v in ovl.fixups.items():
                    self.assertIsNotNone(p.segtab_seg(v), '%s %s fixup %x' % (name, ovl.space, at))
                for e in ovl.entries:
                    self.assertLess(e, len(ovl.code), '%s %s entry' % (name, ovl.space))

    def test_disassembly(self):
        if not self.paths:
            self.skipTest('no target found')
        for name, (path, _nlib) in self.paths.items():
            with self.subTest(program=name):
                a = cfg.analyse(Program(path))
                self.assertEqual(a.conflicts, [], name)
                self.assertEqual([a.p.fmt(*g[:2]) for g in a.gaps()], [], name)
                self.assertEqual(['%s %s' % (a.p.fmt(sp, k), t) for sp, k, t in a.unresolved()], [], name)
                o = offsets.Offsets(path, a)
                self.assertTrue(o.rows, name)
                self.assertTrue(all(r[4] in offsets.CLASSES for r in o.rows), name)
                for space, lo, hi in a.code_ranges():
                    c = a.cls[space]
                    bad = [a.p.fmt(space, k) for k in a.p.fixup_sites(space) if lo <= k < hi
                           and c[k] not in (cfg.BODY, cfg.TABLE, cfg.DATA, cfg.LIB)]
                    self.assertEqual(bad, [], '%s segment words outside operands and data' % name)
                for ovl in a.p.overlays.values():
                    for e in ovl.entries:
                        self.assertIn((ovl.space, e), a.funcs, '%s stub entry %s:%04x' % (name, ovl.space, e))
                for addr, cls in RUNTIME.get(name, ()):
                    space, off, _cs = a.parse_addr(addr)
                    self.assertEqual(cfg.CLASS_NAMES[a.cls[space][off]], cls, '%s %s' % (name, addr))
                for addr, cls in OFFSETS.get(name, ()):
                    space, off, _cs = a.parse_addr(addr)
                    got = {r[4] for r in o.rows if r[1] == space and r[2] == off}
                    self.assertEqual(got, {cls}, '%s %s' % (name, addr))

    def test_library(self):
        if not all(os.path.isdir(libmatch.LIBDIRS[c]) for c in ('tcpp100', 'bcpp20', 'bcpp31')):
            self.skipTest('original compilers not installed (tools/external/)')
        for name, (path, nlib) in self.paths.items():
            if not nlib:
                continue
            with self.subTest(program=name):
                p = Program(path)
                kept, _amb = libmatch.find(p)
                self.assertGreaterEqual(len(kept), nlib, name)
                self.assertEqual((kept[0].mod.name.upper(), kept[0].off), ('C0.ASM', 0), name)


if __name__ == '__main__':
    unittest.main()
