# SPDX-License-Identifier: GPL-3.0-or-later
"""Phase 2 build tools (docs/96-phase2.md WP1-WP4): linker, encoding macros, emitter helpers.

The linker and the macros are tested on small synthetic modules assembled with UASM (tools/external/uasm-2.57r),
without game data; the rebuild of the smallest target, EOB1 START.EXE, runs when the user's installation is
configured (tests/local.cfg) and is skipped otherwise. Run: python -I -m unittest discover -s tests/unit
"""
import json, os, shutil, struct, sys, tempfile, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path[:0] = [os.path.join(ROOT, 'tools', 'build'), os.path.join(ROOT, 'tools', 're'), os.path.join(ROOT, 'tests')]
import emit  # noqa: E402
import link  # noqa: E402
import omf  # noqa: E402

MAIN = """
.8086
OPTION OFFSET:GROUP
_TEXT SEGMENT BYTE PUBLIC 'CODE'
_TEXT ENDS
_DATA SEGMENT PARA PUBLIC 'DATA'
_DATA ENDS
_BSS SEGMENT WORD PUBLIC 'BSS'
_BSS ENDS
_STACK SEGMENT PARA STACK 'STACK'
_STACK ENDS
DGROUP GROUP _DATA, _BSS
ASSUME NOTHING
EXTRN helper:NEAR, counter:BYTE
PUBLIC message
_TEXT SEGMENT
start:
    mov dx, DGROUP
    mov ds, dx
    mov ax, offset message
    call near ptr helper
    mov ax, word ptr ds:[counter]
    mov ax, 4C00h
    int 21h
_TEXT ENDS
_DATA SEGMENT
message label byte
    db 'hello', 0
    dw offset message
    dd start
_DATA ENDS
_STACK SEGMENT
    db 32 dup(?)
_STACK ENDS
END start
"""

HELPER = """
.8086
OPTION OFFSET:GROUP
_TEXT SEGMENT BYTE PUBLIC 'CODE'
_TEXT ENDS
_DATA SEGMENT WORD PUBLIC 'DATA'
_DATA ENDS
_BSS SEGMENT WORD PUBLIC 'BSS'
_BSS ENDS
DGROUP GROUP _DATA, _BSS
ASSUME NOTHING
EXTRN message:BYTE
PUBLIC helper, counter
_TEXT SEGMENT
helper:
    mov bx, offset message
    mov ax, seg message
    ret
_TEXT ENDS
_DATA SEGMENT
    dw 1234h
_DATA ENDS
_BSS SEGMENT
counter label byte
    db 4 dup(?)
_BSS ENDS
END
"""

RESIDENT = """
.8086
_TEXT SEGMENT BYTE PUBLIC 'CODE'
_TEXT ENDS
_DATA SEGMENT PARA PUBLIC 'DATA'
_DATA ENDS
_STACK SEGMENT PARA STACK 'STACK'
_STACK ENDS
DGROUP GROUP _DATA
ASSUME NOTHING
EXTRN ovfunc:FAR
PUBLIC resfunc, msg
_TEXT SEGMENT
start:
    mov ax, DGROUP
    call far ptr ovfunc
    mov ax, 4C00h
    int 21h
resfunc:
    retf
_TEXT ENDS
_DATA SEGMENT
msg db 'hi', 0
_DATA ENDS
_STACK SEGMENT
    db 16 dup(?)
_STACK ENDS
END start
"""

OVERLAY = """
.8086
OVL_TEXT SEGMENT BYTE PUBLIC 'CODE'
OVL_TEXT ENDS
ASSUME NOTHING
EXTRN resfunc:FAR, msg:BYTE
PUBLIC ovfunc, ovlocal
OVL_TEXT SEGMENT
ovfunc:
    mov ax, seg msg
    call far ptr resfunc
    mov bx, seg ovlocal
    retf
ovlocal:
    retf
OVL_TEXT ENDS
END
"""


def have_uasm():
    return os.path.exists(emit.UASM)


@unittest.skipUnless(have_uasm(), 'UASM not installed (tools/external/uasm-2.57r)')
class Synthetic(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix='eobtest-')

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def asm(self, name, text):
        src = os.path.join(self.dir, name + '.asm')
        with open(src, 'w', encoding='utf-8') as fh:
            fh.write(text)
        ok, obj, _lst, msg = emit.assemble(src, self.dir)
        self.assertTrue(ok, msg)
        return obj

    def test_link(self):
        self.asm('main', MAIN)
        self.asm('helper', HELPER)
        lmap = {'output': 'T.EXE', 'kind': 'exe', 'objects': ['main.obj', 'helper.obj'],
                'segments': [{'name': '_TEXT', 'class': 'CODE', 'start': 0}, {'name': '_DATA', 'class': 'DATA'},
                             {'name': '_BSS', 'class': 'BSS'}, {'name': '_STACK', 'class': 'STACK'}],
                'relocs': [['helper', '_TEXT', 4], ['main', '_DATA', 10], ['main', '_TEXT', 1]],
                'header': {'signature': '0100fb306a72', 'maxalloc': 0xFFFF}, 'trim': True}
        lk = link.Linker(lmap, self.dir)
        data = lk.link()
        self.assertEqual(lk.warnings, [])
        hdr = struct.unpack_from('<2s13H', data, 0)
        img = data[hdr[4] * 16:]
        text = 19                                    # main's code
        dgroup = (text + 7 + 15) // 16               # helper's 7 bytes, then _DATA paragraph aligned
        self.assertEqual(data[0x1C:0x22], bytes.fromhex('0100fb306a72'))
        self.assertEqual(hdr[3], 3)                  # relocations: DGROUP in each module, the far pointer
        relocs = [struct.unpack_from('<HH', data, hdr[12] + 4 * i) for i in range(hdr[3])]
        self.assertEqual(relocs, [(text + 4, 0), (10, dgroup), (1, 0)])   # the link map's order
        self.assertEqual(struct.unpack_from('<H', img, 1)[0], dgroup)      # mov dx, DGROUP
        self.assertEqual(struct.unpack_from('<H', img, 6)[0], 0)           # offset message: start of DGROUP
        self.assertEqual(struct.unpack_from('<h', img, 9)[0], text - 11)   # call helper
        # counter: helper's _BSS, after both modules' _DATA (12 + 2 bytes) and word aligned
        self.assertEqual(struct.unpack_from('<H', img, 12)[0], 14)
        self.assertEqual(struct.unpack_from('<H', img, text + 1)[0], 0)    # helper: offset message
        self.assertEqual(struct.unpack_from('<HH', img, dgroup * 16 + 8), (0, 0))   # dd start
        # stack: its own segment after DGROUP; the BSS and the stack are not in the file
        self.assertEqual(len(img), dgroup * 16 + 14)
        ss, sp = hdr[7], hdr[8]
        self.assertEqual(sp, 32)
        self.assertEqual(ss * 16, (dgroup * 16 + 18 + 15) // 16 * 16)
        self.assertEqual(hdr[5], (ss * 16 + sp - len(img) + 15) // 16)     # MINALLOC
        self.assertEqual((hdr[11], hdr[10]), (0, 0))                       # CS:IP

    def test_link_fbov(self):
        self.asm('res', RESIDENT)
        self.asm('ovl', OVERLAY)
        trailer = b't.exe'.ljust(12, b'\0') + bytes([6, 11]) + struct.pack('<H', 2026)
        lmap = {'output': 'T.EXE', 'kind': 'fbov', 'objects': ['res.obj', 'ovl.obj'],
                'segments': [{'name': '_TEXT', 'class': 'CODE', 'start': 0},
                             {'name': '_EXEINFO_', 'class': 'OVRINFO', 'generated': 'exeinfo'},
                             {'name': 'OVL_STUB', 'class': 'STUBSEG', 'generated': 'stub'},
                             {'name': '_DATA', 'class': 'DATA'}, {'name': '_STACK', 'class': 'STACK'}],
                'relocs': [], 'header': {'signature': '0100fb306a72', 'maxalloc': 0xFFFF}, 'trim': False,
                'overlays': [{'segment': 'OVL_TEXT', 'stub': 'OVL_STUB', 'entries': ['ovfunc', 'ovlocal'],
                              'fixups': [], 'pad': 16}],
                'exeinfo': trailer.hex()}
        lk = link.Linker(lmap, self.dir)
        data = lk.link()
        self.assertEqual(lk.warnings, [])
        hdr = struct.unpack_from('<2s13H', data, 0)
        hsize = hdr[4] * 16
        img = data[hsize:hsize + 0xA0]
        # _TEXT 0-0e, _EXEINFO_ 10-48 (5 entries + 16), the stub 50-7a (2 entries), DGROUP 80, the stack 90-a0
        self.assertEqual(struct.unpack_from('<H', img, 1)[0], 8)                    # mov ax, DGROUP
        self.assertEqual(struct.unpack_from('<HH', img, 4), (0x20, 5))             # call ovfunc: its stub entry
        rows = [struct.unpack_from('<4H', img, 0x10 + 8 * i) for i in range(5)]
        self.assertEqual(rows, [(0, 14, 1, 0), (1, 0x38, 0, 0), (5, 0x2A, 3, 0), (8, 3, 0, 0), (9, 16, 0, 0)])
        self.assertEqual(img[0x38:0x48], trailer)
        stub = img[0x50:0x7A]
        self.assertEqual(stub[:16], b'\xcd\x3f' + struct.pack('<HIHHHH', 0, 0, 13, 6, 2, 0))
        self.assertEqual(stub[16:32], bytes(16))
        self.assertEqual(stub[32:], bytes.fromhex('cd3f000000' 'cd3f0c0000'))
        # relocations by address: DGROUP, the stub's segment, then the five table entries (frame _EXEINFO_)
        relocs = [struct.unpack_from('<HH', data, hdr[12] + 4 * i) for i in range(hdr[3])]
        self.assertEqual(relocs, [(1, 0), (6, 0)] + [(8 * i, 1) for i in range(5)])
        self.assertEqual((hdr[5], hdr[7], hdr[8]), (0, 9, 16))                     # MINALLOC 0, SS:SP
        # FBOV: header, then the overlay's code (segment words: table offsets), its fixups, 16 + 16 bytes free
        fb = data[hsize + 0xA0:]
        self.assertEqual(fb[:16], b'FBOV' + struct.pack('<III', 48, hsize + 0x10, 5))
        self.assertEqual(fb[16:29].hex(), 'b81800' '9a0d000000' 'bb1000' 'cb' 'cb')
        self.assertEqual(struct.unpack_from('<3H', fb, 29), (1, 6, 9))
        self.assertEqual(fb[35:], bytes(64 - 35))
        # the timing twin (build.py --twin16): 16 zero bytes after the overlay's code, the code size counts them,
        # nothing in the overlay moves
        tw = link.Linker(lmap, self.dir, overlay_tail=16).link()
        self.assertEqual(tw[hsize + 0x50:hsize + 0x60], b'\xcd\x3f' + struct.pack('<HIHHHH', 0, 0, 29, 6, 2, 0))
        fb = tw[hsize + 0xA0:]
        self.assertEqual(fb[:16], b'FBOV' + struct.pack('<III', 64, hsize + 0x10, 5))
        self.assertEqual(fb[16:29].hex(), 'b81800' '9a0d000000' 'bb1000' 'cb' 'cb')
        self.assertEqual(fb[29:45], bytes(16))
        self.assertEqual(struct.unpack_from('<3H', fb, 45), (1, 6, 9))

    def test_iw_macro(self):
        obj = self.asm('m', """
.8086
INCLUDE eob86.inc
_TEXT SEGMENT BYTE PUBLIC 'CODE'
ASSUME NOTHING
l_a:
    iw add, <ax>, <3>
    iw or, <word ptr ss:[bp-2]>, <2>
    iw cmp, <ax>, <offset l_a>
    add ax, 3
_TEXT ENDS
END
""")
        seg = omf.read(obj)[0].segments[1]
        self.assertEqual(bytes(seg.data[:seg.length]).hex(), '050300814efe02003d000083c003')
        self.assertEqual([l.at for l in seg.links], [9])

    def test_data_lines(self):
        e = emit.Emitter.__new__(emit.Emitter)

        class P:
            def space_bytes(self, sp):
                return b'Hello\x00\x01\x02' + bytes(10) + b"it's"
        e.p = P()
        lines = e.data_lines('r', 0, 22)
        self.assertEqual(lines, ["    db 'Hello'", '    db 0, 1, 2', '    db 0Ah dup(0)', "    db 69h, 74h, 27h, 73h"])
        self.assertEqual(e.data_lines('r', 0, 300, uninit=True), ['    db 12Ch dup(?)'])


class Rebuild(unittest.TestCase):
    """EOB1 START.EXE from the user's installation: generated, assembled, linked, SHA-1 equal (Y1)."""
    def test_start(self):
        import build
        if not have_uasm():
            self.skipTest('UASM not installed')
        row = next(r for r in build.PROGRAMS if r[0] == 'eob1/start')
        if build.find_original(*row[1:4]) is None:
            self.skipTest('EOB1 START.EXE not found (tests/local.cfg)')
        same, msg = build.build('eob1/start', check=True, log=lambda m: None)
        self.assertTrue(same, msg)


if __name__ == '__main__':
    unittest.main()
