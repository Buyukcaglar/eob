# SPDX-License-Identifier: GPL-3.0-or-later
"""Runtime coverage: check a harness block trace against the analysis database (docs/94-phase1.md WP6, X3).

Usage: python -I tools/re/runcov.py <blocks.tsv>... <game dir> [--list N]

<blocks.tsv> comes from 'tools/oracle/oracle.py run <replay> --trace-blocks'. Several traces of one game give their
union: the verdicts, edges and executed instructions of all runs together. Each executed block is mapped to a
program address: inside a loaded image (program or driver) by its load segment; outside (the overlay buffer) by
comparing the block's bytes with every overlay of the loaded programs, and with the drivers not seen loaded, at the
block's offset, with segment fixups masked. Then the database (tools/re/cfg.py) must have an instruction at the
block start and a chain of instructions covering the whole block.

Verdicts per block: ok; moved (ok, code copied elsewhere at run time and found by its bytes); patched (starts on a
decoded instruction or inside a patch, and its bytes are the image's with the 'patch' rows of hints.tsv applied:
code the program rewrites at run time; the patched form itself is not decoded); stub (overlay stub entry, patched at run time); thunk ('push bp / int n / pop bp / retf' built on the stack at run time); outside
(BIOS/DOS stubs of the harness); ambiguous (bytes match several overlays, and neither the overlay last seen at that
segment nor the next block there that fits one overlay only settles which); unmapped (bytes match nothing); and the
failures: notcode (block bytes are not classified as instructions in the database), split (the database decodes the
bytes differently), modified (inside a loaded image, but the bytes differ from the image outside relocated words:
code changed at run time). A short block that matches several overlays is given to the overlay last mapped at its segment.

Edges (X2): the trace's 'edge' rows give the target of each indirect call or jump executed. Each is mapped like the
blocks and checked against the target set the database records for that site (cfg.py --indirect): 'listed' when the
target is in it; failures: 'missing' (the site has a set without this target) and 'unresolved' (no set recorded).
"""
import collections, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from image import Program, STUB_HDR  # noqa: E402
import cfg  # noqa: E402

FAIL = ('notcode', 'split', 'modified')


class Target:
    """A program or driver with its analysis."""

    def __init__(self, path):
        self.p = Program(path)
        self.a = cfg.analyse(self.p)
        self.masks = {sp: self._mask(sp) for sp in self.p.spaces()}
        self.patches = {}                               # (space, offset) -> byte written at run time (hints.tsv)
        for row in self.a.hints:
            if row[0] == 'patch':
                space, off, _cs = self.a.parse_addr(row[1])
                for k, b in enumerate(bytes.fromhex(row[2])):
                    self.patches[(space, off + k)] = b

    def _mask(self, space):
        m = bytearray(len(self.p.space_bytes(space)))
        for at in self.p.fixup_sites(space):
            m[at:at + 2] = b'\x01\x01'
        return m

    def matches(self, space, off, data, patched=False):
        raw, m = self.p.space_bytes(space), self.masks[space]
        if off + len(data) > len(raw):
            return False
        get = (lambda k: self.patches.get((space, k), raw[k])) if patched else raw.__getitem__
        return all(m[off + k] or get(off + k) == data[k] for k in range(len(data)))

    def check(self, space, off, size):
        """Verdict for a block at space:off of the given size."""
        c = self.a.cls[space]
        insn = self.a.insn[space]
        k = off
        while k < off + size:
            if k not in insn:
                return 'notcode' if c[k] not in (cfg.INSN, cfg.BODY) else 'split'
            k += insn[k].size
        return 'ok' if k == off + size else 'split'


class Coverage:
    def __init__(self, game_dir):
        self.dir = game_dir
        self.targets = {}
        self.verdicts = collections.Counter()
        self.per = collections.defaultdict(collections.Counter)
        self.fails = []
        self.hit = collections.defaultdict(set)         # (name, space) -> executed instruction offsets
        self.edges = collections.defaultdict(set)       # (name, space, site) -> {(name, space, off) or None}
        self.next_run()
        files = {f.upper(): f for f in os.listdir(game_dir)}
        self.files = files
        self.drivers = [n for n in files if n.endswith('.OVL')]

    def next_run(self):
        """Forget what one trace's rows said about memory (what is loaded where) before the rows of another."""
        self.loaded = []                                # (name, load linear, end linear)
        self.ovl_at = {}                                # cs -> (name, space) of the overlay last mapped there
        self.thunks = set()                             # linear addresses after an 'int n' stack thunk
        self.moved_at = {}                              # cs -> (name, image offset - ip) of moved code
        self.at = {}                                    # block row index -> where it was mapped (or None)
        self.pending = {}                               # cs -> [(row index, ip, size, candidates)] ambiguous
        self.nrow = 0

    def target(self, name):
        if name not in self.targets:
            self.targets[name] = Target(os.path.join(self.dir, self.files[name.upper()]))
        return self.targets[name]

    def add(self, row):
        f = row.split('\t')
        index = self.nrow
        self.nrow += 1
        if f[0] == 'load':
            seg = int(f[2], 16)
            self.loaded.append((f[1].upper(), seg * 16, seg * 16 + int(f[3])))
            self.target(f[1].upper())
            return
        if f[0] == 'edge':
            src, delta, dst = self.at.get(int(f[1])), int(f[2]), self.at.get(int(f[3]))
            if src is not None:
                self.edges[(src[0], src[1], src[2] + delta)].add(dst)
            return
        name, cs, ip, size, raw = f[1].upper(), int(f[2], 16), int(f[3], 16), int(f[4]), f[5]
        lin = cs * 16 + ip
        where, verdict = self.locate(name, cs, ip, lin, size, raw)
        self.at[index] = where
        self.verdicts[verdict] += 1
        self.per[where[0] if where else '-'][verdict] += 1
        if verdict in FAIL:
            self.fails.append((where, cs, ip, size, verdict))

    def locate(self, name, cs, ip, lin, size, raw):
        if cs >= 0xF000 or lin >= 0xA0000:
            return None, 'outside'
        for pname, a, b in reversed(self.loaded):
            if a <= lin < b:
                t = self.target(pname)
                off = lin - a
                if self._in_stub(t.p, off):
                    return (pname, 'r', off), 'stub'
                if raw != '-' and not t.matches('r', off, bytes.fromhex(raw)):
                    if t.matches('r', off, bytes.fromhex(raw), patched=True) and (off in t.a.insn['r']
                                                                                   or ('r', off) in t.patches):
                        return (pname, 'r', off), 'patched'
                    return (pname, 'r', off), 'modified'
                v = t.check('r', off, size)
                if v == 'ok':
                    self._mark(pname, 'r', t, off, size)
                return (pname, 'r', off), v
        if raw == '-':
            return None, 'unmapped'
        data = bytes.fromhex(raw)
        if len(data) == 3 and data[:2] == b'\x55\xcd':
            self.thunks.add(lin + 3)
            return None, 'thunk'
        if data == b'\x5d\xcb' and lin in self.thunks:
            return None, 'thunk'
        cands = []
        for pname in dict.fromkeys(n for n, _a, _b in reversed(self.loaded)):
            t = self.target(pname)
            cands += [(pname, o.space) for o in t.p.overlays.values() if t.matches(o.space, ip, data)]
        for d in self.drivers:
            if any(d == n for n, _a, _b in self.loaded):
                continue
            t = self.target(d)
            if t.matches('r', ip, data):
                cands.append((d, 'r'))
        unique = len(cands) == 1
        if len(cands) > 1 and self.ovl_at.get(cs) in cands:
            cands = [self.ovl_at[cs]]                   # short block: the overlay last seen at this segment
        if len(cands) == 1:
            pname, space = cands[0]
            self.ovl_at[cs] = cands[0]
            if unique:
                self._settle(cs, cands[0])
            off = ip
        elif cands:
            self.pending.setdefault(cs, []).append((self.nrow - 1, ip, size, cands))
            return None, 'ambiguous'
        else:
            moved = None
            if cs in self.moved_at:                       # same copy as an earlier block: same displacement
                pname, delta = self.moved_at[cs]
                if self.target(pname).matches('r', ip + delta, data):
                    moved = pname, 'r', ip + delta
            if moved is None:
                moved = self._moved(data)
            if moved is None:
                return None, 'unmapped'
            pname, space, off = moved
            self.moved_at[cs] = pname, off - ip
        t = self.target(pname)
        v = t.check(space, off, size)
        if v == 'ok':
            self._mark(pname, space, t, off, size)
            if not cands:
                v = 'moved'
        return (pname, space, off), v

    def _settle(self, cs, cand):
        """Ambiguous blocks at segment cs, settled by the next block there whose bytes fit one overlay only. The
        overlay manager swaps another overlay into a segment; its entry block was traced at an earlier load (a block
        is listed once), so the first new block of it can be short enough to match several overlays."""
        for index, ip, size, cands in self.pending.pop(cs, []):
            if cand not in cands:
                continue
            pname, space = cand
            t = self.target(pname)
            v = t.check(space, ip, size)
            if v == 'ok':
                self._mark(pname, space, t, ip, size)
            self.at[index] = (pname, space, ip)
            for c in (self.verdicts, self.per['-']):
                c['ambiguous'] -= 1
                if not c['ambiguous']:
                    del c['ambiguous']
            self.verdicts[v] += 1
            self.per[pname][v] += 1
            if v in FAIL:
                self.fails.append(((pname, space, ip), cs, ip, size, v))

    def _moved(self, data):
        """Code copied elsewhere at run time (EOB1's START.EXE moves its loader to the top of memory before it loads
        EOB.EXE over itself): the block's bytes found once in the loaded images. When several images hold them once
        each (the same library module linked into START.EXE and INTRO.EXE, each of which moves its own copy), the
        copy is credited to the image loaded last, which is the program running."""
        if len(data) < 4:
            return None
        found = []
        for pname in reversed(list(dict.fromkeys(n for n, _a, _b in reversed(self.loaded)))):
            img = self.target(pname).p.image
            k = img.find(data)
            if k >= 0 and img.find(data, k + 1) >= 0:
                return None
            if k >= 0:
                found.append((pname, 'r', k))
        return found[-1] if found else None

    @staticmethod
    def _in_stub(p, off):
        for seg, ovl in p.overlays.items():
            a = seg * 16
            if a <= off < a + STUB_HDR + 5 * len(ovl.entries):
                return True
        return False

    def _mark(self, name, space, t, off, size):
        insn = t.a.insn[space]
        k = off
        while k < off + size and k in insn:
            self.hit[(name, space)].add(k)
            k += insn[k].size

    def recorded(self, name, space, site):
        """{(name, space, off) or None} the database records for an indirect site, or None when it has none."""
        t = self.target(name)
        if not hasattr(t, 'sets'):
            t.sets = {(sp, st): {parse_target(name, x) for x in tgts} for sp, st, _k, tgts in t.a.resolved()}
            for sp, st, _base, _n, tgts in t.a.all_tables():        # switch and jump tables
                if tgts:
                    t.sets.setdefault((sp, st), set()).update((name, sp, x) for x in tgts)
        return t.sets.get((space, site))

    def check_edges(self):
        """[(verdict, (name, space, site), target)] for every observed edge."""
        out = []
        for key, tgts in sorted(self.edges.items(), key=lambda kv: kv[0]):
            rec = self.recorded(*key)
            for tg in sorted(tgts, key=lambda x: (x is None, x or ())):
                ok = rec is not None and (tg in rec or self.stub_alias(tg) in rec or ('return',) in rec
                                          or self.same_code(tg, rec))
                out.append(('unresolved' if rec is None else 'listed' if ok else 'missing', key, tg))
        return out

    def same_code(self, tg, rec):
        """An observed target in another program whose code bytes equal those at a listed target: a loader blob
        that two programs carry byte for byte (Turbo C++'s EXEC, moved to the top of memory by each), which the
        harness attributes to the program that moved it first."""
        if not tg:
            return False
        b = self.target(tg[0]).p.space_bytes(tg[1])[tg[2]:tg[2] + 32]
        for r in rec:
            if len(r) == 3 and r[0] != tg[0] and r[1] == tg[1]:
                if self.target(r[0]).p.space_bytes(r[1])[r[2]:r[2] + 32] == b and len(b) == 32:
                    return True
        return False

    def stub_alias(self, tg):
        """An observed target inside a VROOMM stub segment (any normalisation of its address) as the overlay
        routine the stub entry stands for, which is how the analysis lists such targets."""
        if not tg or tg[1] != 'r':
            return None
        p = self.target(tg[0]).p
        for seg in getattr(p, 'overlays', {}):
            off = tg[2] - seg * 16
            if 0 <= off < 0x10000:
                st = p.stub_target(seg, off)
                if st:
                    return (tg[0], st[0], st[1])
        return None

    def report(self, limit=40):
        out = ['blocks: ' + ', '.join('%s %d' % kv for kv in sorted(self.verdicts.items()))]
        for name, c in sorted(self.per.items()):
            out.append('  %-10s %s' % (name, ', '.join('%s %d' % kv for kv in sorted(c.items()))))
        for name, t in sorted(self.targets.items()):
            ex = sum(len(v) for (n, _s), v in self.hit.items() if n == name)
            if ex:
                tot = sum(len(t.a.insn[sp]) for sp in t.p.spaces())
                out.append('  %-10s executed %d of %d database instructions (%.1f%%)' % (name, ex, tot,
                                                                                        100.0 * ex / tot))
        ranges = self.fail_ranges()
        edges = self.check_edges()
        c = collections.Counter(v for v, _k, _t in edges)
        out.append('indirect edges: %d sites, %s' % (len(self.edges), ', '.join('%s %d' % kv for kv in
                                                                                    sorted(c.items()))))
        for v, (pname, space, site), tg in [e for e in edges if e[0] != 'listed'][:limit]:
            out.append('  %-10s %-10s %s -> %s' % (v, pname, self.target(pname).p.fmt(space, site),
                                                    '%s %s' % (tg[0], self.target(tg[0]).p.fmt(tg[1], tg[2]))
                                                    if tg else 'outside'))
        out.append('failures: %d blocks in %d ranges' % (len(self.fails), len(ranges)))
        for (pname, space, a, b), (v, n) in list(ranges.items())[:limit]:
            t = self.target(pname)
            out.append('  %-8s %-10s %s %4d bytes %3d blocks, class %s' % (
                v, pname, t.p.fmt(space, a), b - a, n, cfg.CLASS_NAMES[t.a.cls[space][a]]))
        return '\n'.join(out)

    def fail_ranges(self):
        """Failed blocks merged into ranges of adjacent or overlapping bytes, per program space."""
        spans = collections.defaultdict(list)
        for where, _cs, _ip, size, v in self.fails:
            pname, space, off = where
            spans[(pname, space)].append((off, off + size, v))
        out = {}
        for (pname, space), lst in sorted(spans.items()):
            lst.sort()
            cur = None
            for a, b, v in lst:
                if cur and a <= cur[1]:
                    cur = [cur[0], max(cur[1], b), cur[2] if cur[2] == v else 'mixed', cur[3] + 1]
                else:
                    if cur:
                        out[(pname, space, cur[0], cur[1])] = (cur[2], cur[3])
                    cur = [a, b, v, 1]
            out[(pname, space, cur[0], cur[1])] = (cur[2], cur[3])
        return out


def parse_target(name, text):
    """(name, space, off) of a target as cfg.py records it: '[NAME ]seg:off', 'oSTUB:off', or 'outside'."""
    if text == 'outside':
        return None
    if text == 'return':                            # a saved return address: any return site
        return ('return',)
    parts = text.split()
    if len(parts) == 2:
        name, text = parts[0].upper(), parts[1]
    a, b = text.split(':')
    if a.startswith('o'):
        return name, a, int(b, 16)
    return name, 'r', int(a, 16) * 16 + int(b, 16)


def main(argv):
    limit = 40
    if '--list' in argv:
        limit = int(argv[argv.index('--list') + 1])
    pos = [a for k, a in enumerate(argv) if a != '--list' and (k == 0 or argv[k - 1] != '--list')]
    cov = Coverage(pos[-1])
    for path in pos[:-1]:
        cov.next_run()
        with open(path, encoding='utf-8') as f:
            for row in f:
                if row.strip():
                    cov.add(row.rstrip('\n'))
    print(cov.report(limit))
    return 1 if any(cov.verdicts[v] for v in FAIL) or any(v != 'listed' for v, _k, _t in cov.check_edges()) else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
