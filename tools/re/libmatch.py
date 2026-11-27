# SPDX-License-Identifier: GPL-3.0-or-later
"""Find Borland library modules in a program (docs/94-phase1.md WP4).

Usage: python -I tools/re/libmatch.py <program> [--compiler tcpp100|bcpp20|bcpp30|bcpp31] [--publics] [lib.LIB|obj.OBJ ...]

Each code segment of each library module is searched in the program's code (resident segments and overlays) with
the bytes its fixups set masked out. A hit counts only when the relocations agree as well: every segment-word fixup
of the module (base or pointer) must sit on a relocation of the program, and the program must have no relocation
inside the hit where the module has none. Longer modules claim their bytes first; shorter hits inside them are
dropped. Default libraries: the C0 startup, CL/CS.LIB and OVERLAY.LIB of the program's compiler (docs/91 §5).
"""
import collections, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, HERE)
import omf  # noqa: E402
from image import Program  # noqa: E402

LIBDIRS = {
    'tcpp100': os.path.join(ROOT, 'tools', 'external', 'tcpp-1.00', 'TC', 'LIB'),
    'bcpp20': os.path.join(ROOT, 'tools', 'external', 'bcpp-2.0', 'BORLANDC', 'LIB'),
    'bcpp30': os.path.join(ROOT, 'tools', 'external', 'bcpp-3.0', 'BORLANDC', 'LIB'),
    'bcpp31': os.path.join(ROOT, 'tools', 'external', 'bcpp-3.1', 'BORLANDC', 'LIB'),
}
MIN_LEN = 6                                             # shorter code is too common to place
MIN_INSIDE = 32                                         # large model: a hit off a module boundary needs this


def default_libs(prog, compiler):
    d = LIBDIRS[compiler]
    model = 'L' if prog.kind == 'fbov' else 'S'
    return [os.path.join(d, n) for n in ('C0%s.OBJ' % model, 'C%s.LIB' % model, 'OVERLAY.LIB')]


def guess_compiler(prog):
    rtl = prog.image[prog.dgroup * 16:prog.dgroup * 16 + 48] if prog.dgroup is not None else b''
    if b'Turbo C++' in rtl:
        return 'tcpp100'
    raw = prog.space_bytes('r')                         # every BC++ banner says 1991: the C0 at 0000:0000 decides
    for compiler in ('bcpp20', 'bcpp30', 'bcpp31'):
        c0 = default_libs(prog, compiler)[0]
        if os.path.exists(c0) and any(start_matches(raw, s) for _lib, _m, s in patterns([c0])):
            return compiler
    return 'bcpp20'


def start_matches(raw, s):
    return s.length <= len(raw) and match(raw, 0, s, translated(raw, 0, s))


class Hit:
    def __init__(self, lib, mod, seg, space, off):
        self.lib, self.mod, self.seg, self.space, self.off = lib, mod, seg, space, off
        self.length = seg.length

    @property
    def end(self):
        return self.off + self.length


def patterns(paths):
    out = []
    for path in paths:
        lib = os.path.basename(path).upper()
        for m in omf.read(path):
            for s in m.code_segments():
                s.farcalls = {at - 1 for at, loc, _rel, _t in s.fixups if loc == 3 and at and s.data[at - 1] in REWRITE}
                if s.length >= MIN_LEN and sum(1 for x in s.mask if not x) >= MIN_LEN:
                    out.append((lib, m, s))
    return out


def anchor(seg):
    """(offset, bytes) of the longest run without fixups (a far call opcode counts as one: the linker may rewrite
    it, see translated)."""
    best = (0, 0)
    k = 0
    n = seg.length
    while k < n:
        if seg.mask[k] or k in seg.farcalls:
            k += 1
            continue
        s = k
        while k < n and not seg.mask[k] and k not in seg.farcalls:
            k += 1
        if k - s > best[1]:
            best = (s, k - s)
    return best[0], bytes(seg.data[best[0]:best[0] + best[1]])


def boundaries(prog):
    """{(space, offset)} where a linked module's code can start: segment-table entries, overlay starts."""
    out = {('r', s.seg * 16 + s.minoff) for s in prog.segments if s.flags == 1}
    out |= {(o.space, 0) for o in prog.overlays.values()}
    out |= {('r', a) for a, _b in prog.code_segments.values()}
    return out


def search(prog, pats):
    """All hits whose bytes and relocations agree. In a large-model program a short hit must start at a module
    boundary (library code otherwise lives in the combined _TEXT segment, where hits are long enough)."""
    hits = []
    bounds = boundaries(prog)
    ranges = [('r', a, b) for a, b in sorted(prog.code_segments.values())]
    ranges += [(o.space, 0, len(o.code)) for o in prog.overlays.values()]
    for lib, m, s in pats:
        aoff, abytes = anchor(s)
        for space, lo, hi in ranges:
            raw = prog.space_bytes(space)
            k = raw.find(abytes, lo, hi)
            while k >= 0:
                start = k - aoff
                near = translated(raw, start, s) if lo <= start and start + s.length <= hi else None
                segwords = {at + (2 if loc == 3 else 0) for at, loc, _rel, _t in s.fixups
                            if loc in (2, 3) and at - 1 not in (near or ())}
                if near is not None and match(raw, start, s, near) and \
                        relocs_agree(prog, space, start, s, segwords):
                    h = Hit(lib, m, s, space, start)
                    h.anchored = s.length >= MIN_INSIDE or (space, start) in bounds or prog.kind != 'fbov'
                    hits.append(h)
                k = raw.find(abytes, k + 1, hi)
    return chain(hits)


def chain(hits):
    """Keep anchored hits, then short ones that touch a kept hit (0 or 1 byte of alignment between them)."""
    kept = [h for h in hits if h.anchored]
    rest = [h for h in hits if not h.anchored]
    while True:
        edges = {(h.space, h.end + d) for h in kept for d in (0, 1)} | \
                {(h.space, h.off - d) for h in kept for d in (0, 1)}
        add = [h for h in rest if (h.space, h.off) in edges or (h.space, h.end) in edges]
        if not add:
            return kept
        kept += add
        rest = [h for h in rest if h not in add]


REWRITE = {0x9a: bytes((0x90, 0x0e, 0xe8)), 0xea: bytes((0x90, 0x90, 0xe9))}


def translated(raw, start, s):
    """Far calls and jumps the linker turned into near ones, into their own segment: 9a <far ptr> became 90 0e e8
    <rel16> (nop; push cs; call near), ea <far ptr> 90 90 e9 <rel16> (nop; nop; jmp near). EOB3 CHGEN (BC++ 3.1,
    TLINK 5.1) has them."""
    return {k for k in s.farcalls if raw[start + k:start + k + 3] == REWRITE[s.data[k]]}


def match(raw, start, s, near=()):
    d, m = s.data, s.mask
    for k in range(s.length):
        if not m[k] and raw[start + k] != d[k] and k not in near:
            return False
    return True


def relocs_agree(prog, space, start, s, segwords):
    for at in segwords:
        if prog.resolve_fixup(space, start + at) is None:
            return False
    for at in segwords_in(prog, space, start, start + s.length):
        if at - start not in segwords:
            return False
    return True


def segwords_in(prog, space, a, b):
    if space == 'r':
        return [x for x in range(a, b) if x in prog.relocs]
    fx = prog.overlays[int(space[1:], 16)].fixups
    return [x for x in range(a, b) if x in fx]


def resolve(hits):
    """Longest first; drop hits overlapping bytes already claimed. Returns (kept, ambiguous groups)."""
    hits = sorted(hits, key=lambda h: (-h.length, h.space, h.off, h.lib, h.mod.name))
    claimed = collections.defaultdict(set)
    kept, same = [], collections.defaultdict(list)
    for h in hits:
        key = (h.space, h.off, h.length)
        if key in same:                                 # identical bytes in another module
            same[key].append(h)
            continue
        if any(x in claimed[h.space] for x in range(h.off, h.end)):
            continue
        claimed[h.space].update(range(h.off, h.end))
        kept.append(h)
        same[key].append(h)
    kept.sort(key=lambda h: (h.space != 'r', h.space, h.off))
    amb = {k: v for k, v in same.items() if len(v) > 1}
    return kept, amb


def find(prog, compiler=None, libs=None):
    compiler = compiler or guess_compiler(prog)
    pats = patterns(libs or default_libs(prog, compiler))
    return resolve(search(prog, pats))


def main(argv):
    opts = [a for a in argv if a.startswith('--')]
    args = [a for a in argv if not a.startswith('--')]
    compiler = None
    if '--compiler' in argv:
        compiler = argv[argv.index('--compiler') + 1]
        args.remove(compiler)
    prog = Program(args[0])
    kept, amb = find(prog, compiler, args[1:] or None)
    total = sum(h.length for h in kept)
    print('%s: %d library code segments matched, %d bytes (compiler %s)' % (
        prog.name, len(kept), total, compiler or guess_compiler(prog)))
    for h in kept:
        alt = amb.get((h.space, h.off, h.length), [])
        names = '/'.join(sorted({x.mod.name for x in alt})) if alt else h.mod.name
        print('%s len %5d %-12s %s' % (prog.fmt(h.space, h.off), h.length, h.lib, names))
        if '--publics' in opts:
            for off, name in sorted(h.seg.publics):
                print('    %s %s' % (prog.fmt(h.space, h.off + off), name))


if __name__ == '__main__':
    main(sys.argv[1:])
