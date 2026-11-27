# SPDX-License-Identifier: GPL-3.0-or-later
"""The Ghidra view's memory layout (docs/94-phase1.md WP9): the database as a Ghidra program description.

Usage: python -I tools/re/ghidra/layout.py <program>... [--out dir]   (default build/ghidra/; writes <label>.json)

The database stays the source of truth (docs/94 §4); this file only places it in one real-mode address space for
browsing and decompiling (x86:LE:16:Real Mode):

* the load image at segment BASE (1000h, as an MZ loader would place it), with every relocated segment word
  increased by BASE; then an uninitialised block for BSS and the stack, up to SS:SP (DGROUP's end at most);
* each FBOV overlay's code in a segment of its own after that, in stub order, its segment words (segment-table
  offsets in the file) replaced by BASE + the segment they name, so far calls into other overlays show the stub;
* a graphics driver (*.OVL) as one image at BASE.

Database addresses map as: resident seg:off -> (BASE + seg):off; overlay o<stub>:off -> (overlay segment):off;
DGROUP:off -> (BASE + DGROUP):off. The JSON keeps that map ('segments', 'blocks') so names edited in Ghidra map
back (view.py export).
Functions carry their instruction ranges (the body the database gives them) and their name from names.tsv; a stub
entry is a thunk of the overlay function behind it; DS is DGROUP over all code of a program with one (a view
approximation: Westwood's DS = CS routines are the exception).
"""
import base64, hashlib, json, os, struct, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import cfg  # noqa: E402
import propagate  # noqa: E402
from image import Program, STUB_HDR, STUB_ENTRY  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
BASE = 0x1000


class Layout:
    def __init__(self, path):
        self.p = p = Program(path)
        self.sha1 = hashlib.sha1(p.data).hexdigest()
        self.label = next((t[0] for t in propagate.TARGETS if t[1] == self.sha1), p.name.lower())
        self.a = cfg.analyse(p, cfg.find_hints(p))
        self.blocks = []                                  # {name, lin (linear address), bytes|size}
        self.ovl_seg = {}                                 # stub -> segment of its overlay code
        img = bytearray(p.image)
        for at, seg in p.relocs.items():
            struct.pack_into('<H', img, at, (seg + BASE) & 0xFFFF)
        self.blocks.append({'name': 'image', 'lin': BASE * 16, 'bytes': bytes(img)})
        end = len(img)
        if p.kind != 'driver':
            top = p.ss * 16 + p.sp
            if p.dgroup is not None:
                top = min(max(top, end), p.dgroup * 16 + 0x10000)
            if top > end:
                self.blocks.append({'name': 'bss', 'lin': BASE * 16 + end, 'size': top - end})
                end = top
        nxt = BASE + (end + 15 >> 4)
        for stub in sorted(p.overlays):
            ovl = p.overlays[stub]
            code = bytearray(ovl.code)
            for at, v in ovl.fixups.items():
                s = p.segtab_seg(v)
                if s is not None:
                    struct.pack_into('<H', code, at, (s + BASE) & 0xFFFF)
            self.ovl_seg[stub] = nxt
            self.blocks.append({'name': 'ovl_%04x' % stub, 'lin': nxt * 16, 'bytes': bytes(code)})
            nxt += len(code) + 15 >> 4

    # -- address map -------------------------------------------------------------------------------------------
    def addr(self, space, off, cs=None):
        """(segment, offset) in the Ghidra program of a database address."""
        if space == 'r':
            if cs is None:
                cs = self.p.code_seg_of(off)
                if cs is None:
                    cs = off >> 4
            return BASE + cs, off - cs * 16
        return self.ovl_seg[int(space[1:], 16)], off

    def segments(self):
        """Ghidra segment -> database form: ['r', link segment] or ['o', stub]; plus DGROUP."""
        out = {'base': BASE, 'overlays': {'%04x' % s: '%04x' % g for s, g in self.ovl_seg.items()},
               'dgroup': '%04x' % (BASE + self.p.dgroup) if self.p.dgroup is not None and self.p.kind != 'driver'
               else None}
        return out

    def describe(self):
        a, p = self.a, self.p
        names = {}
        for kind, addr, name, source in propagate.load_names(p):
            names[addr] = (kind, name, source)
        funcs = []
        for key, f in sorted(a.funcs.items()):
            seg, off = self.addr(f.space, f.entry, f.cs)
            ins = a.insn[f.space]
            body = []
            for o in sorted(f.insns):
                s, k = self.addr(f.space, o, f.cs)
                n = ins[o].size
                if body and body[-1][0] == s and body[-1][1] + body[-1][2] == k:
                    body[-1][2] += n
                else:
                    body.append([s, k, n])
            dbaddr = p.fmt(f.space, f.entry, f.cs if f.space == 'r' else None)
            n = names.get(dbaddr)
            funcs.append({'seg': seg, 'off': off, 'db': dbaddr, 'name': n[1] if n else None,
                          'source': n[2] if n else None, 'body': body,
                          'starts': [self.addr(f.space, o, f.cs)[1] for o in sorted(f.insns)]})
        thunks = []
        for stub, ovl in sorted(p.overlays.items()):
            for k, e in enumerate(ovl.entries):
                thunks.append({'seg': BASE + stub, 'off': STUB_HDR + STUB_ENTRY * k,
                               'target': [self.ovl_seg[stub], e]})
        labels = []
        dg = self.p.dgroup
        for addr, (kind, name, source) in sorted(names.items()):
            if kind != 'data':
                continue
            if addr.upper().startswith('DGROUP:') and dg is not None:
                seg, off = BASE + dg, int(addr.split(':')[1], 16)
            else:
                space, lin, cs = a.parse_addr(addr)
                seg, off = self.addr(space, lin, cs)
            labels.append({'seg': seg, 'off': off, 'db': addr, 'name': name, 'source': source})
        return {
            'label': self.label, 'sha1': self.sha1, 'file': os.path.basename(p.path),
            'language': 'x86:LE:16:Real Mode', 'segments': self.segments(),
            'ds': BASE + dg if dg is not None and p.kind != 'driver' else None,
            'entry': [BASE + p.cs, p.ip] if p.kind != 'driver' else [BASE, 0],
            'blocks': [dict(b, bytes=base64.b64encode(b['bytes']).decode()) if 'bytes' in b else b
                       for b in self.blocks],
            'functions': funcs, 'thunks': thunks, 'labels': labels,
        }


def main(argv):
    out = os.path.join(ROOT, 'build', 'ghidra')
    if '--out' in argv:
        out = argv[argv.index('--out') + 1]
        argv = [x for x in argv if x not in ('--out', out)]
    os.makedirs(out, exist_ok=True)
    for path in argv:
        L = Layout(path)
        d = L.describe()
        fn = os.path.join(out, L.label.replace('/', '_') + '.json')
        with open(fn, 'w', encoding='utf-8') as fh:
            json.dump(d, fh)
        print('%s: %d functions (%d named), %d labels, %d blocks -> %s' % (
            L.label, len(d['functions']), sum(1 for f in d['functions'] if f['name']), len(d['labels']),
            len(d['blocks']), fn))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
