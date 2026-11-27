# SPDX-License-Identifier: GPL-3.0-or-later
"""Names for the analysis database (docs/94-phase1.md WP8).

Usage: python -I tools/re/propagate.py <program or dir>... [--write] [--report]

Finds the 12 target programs among the arguments (by SHA-1; a directory is searched), analyses them (cfg.py) and
collects names from these sources, strongest first:

  hand     'name' rows in the program's hints.tsv: name<TAB>address<TAB>name<TAB>evidence (also what the Ghidra
           view exports, tools/re/ghidra/)
  lib      library publics (libmatch.py)
  scummvm  ScummVM's kyra engine (scummvm.py):
           * 'functable' rows in hints.tsv, functable<TAB>address<TAB>count<TAB>list<TAB>evidence: a table of far
             code pointers at address whose entries are, in order, the functions of a ScummVM list ('scummvm:inf',
             the INF script opcodes);
           * the static tables create_kyradat extracts (kyra.dat), located byte for byte in DGROUP's initialised
             data: byte/word arrays of 8 bytes or more found exactly once; string lists by the table of far
             pointers (near pointers in a small-model program) whose entries point at the list's strings in order
             (60 % of the entries at least), else the strings found once each
  ase      The All-Seeing Eye's memory map (docs/40-ase.md): the party array, found where the code indexes
           records of the party record size, and the areas ASE reads at fixed distances from it
  match    the same function in another program: functions are matched across the six executables and across the
           six graphics drivers by their bytes with every address masked (segment words, 16-bit immediates and
           displacements, near call and jump targets); a fingerprint found once in each of two programs (6
           instructions or more) is a match, and the direct callees of a matched pair, taken in call order, match
           when their fingerprints or their shapes agree (the mnemonic sequence with the immediates below 100h:
           registers and jump distances may differ); then, as a second tier, functions of 20 instructions or more
           whose shape is found once in each (code built by another compiler version). Matches form groups across
           programs; a name given to one member by hand or from ScummVM goes to the members that have none

--write writes derived/re/<game>/<program>/names.tsv (rows kind<TAB>address<TAB>name<TAB>source<TAB>note, bound
to the program by a sha1 row like hints.tsv; generated, do not edit) and derived/re/matches.tsv (the groups).
Addresses: code as in hints.tsv; data in DGROUP as DGROUP:offset.
"""
import collections, hashlib, os, struct, sys

from capstone import x86_const as X

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cfg  # noqa: E402
import scummvm  # noqa: E402
from image import Program  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DERIVED = os.path.join(ROOT, 'derived', 're')

# label (derived/re/<game>/<program>), SHA-1 (tests/golden/versions.tsv), ScummVM game, kind
TARGETS = [
    ('eob1/eob', 'f2bb352fbb1556d03aced278a026886817e4c2df', 'eob1', 'exe'),
    ('eob1/intro', 'ae2c50493473d6320785bbdf1242eab91cf91244', 'eob1', 'exe'),
    ('eob1/start', '897c34e6d4f199e6cc1d58f32fe16dacd1430b3c', 'eob1', 'exe'),
    ('eob1/cga', '20902a3fb33501244577838bd7e68869bebdfec7', None, 'driver'),
    ('eob1/ega', '8f8138c1b45b540e680f182b998f013374ed3450', None, 'driver'),
    ('eob1/mcga', '44b1617ba3247506e56cbd9d8a8bc33a7e9efaf4', None, 'driver'),
    ('eob1/tga', '076571fdba46d489b0710bb053f814d8bae27248', None, 'driver'),
    ('eob2/start', '197c98df140070b3e5aa0123768167f90f46809f', 'eob2', 'exe'),
    ('eob2/setup', '563099b75328006fc1135336263e316f90609981', 'eob2', 'exe'),
    ('eob2/mga', '52a03c755df301accfd6f2f39ed7b802d6c24f85', None, 'driver'),
    ('eob2/xga', '2f81ac1c0ef7c0befb059fcfeb9c12cf6f299b63', None, 'driver'),
    ('eob3/chgen', 'a09e666415f5f9ca92d4d505d5104f86ce5667c6', 'eob2', 'exe'),
]
SOURCES = ('hand', 'lib', 'scummvm', 'ase', 'match')
# The All-Seeing Eye (docs/40-ase.md, docs/data/ase_tables.txt): party record size, the record fields whose
# accesses locate the party array, and the areas ASE reads at fixed distances from character 1's name (record + 2).
ASE = {
    'eob1': {'size': 243, 'fields': {0x1B: 'hp', 0x1C: 'hpMax', 0x20: 'class', 0x24: 'level', 0x77: 'inventory'},
             'areas': [(0x646, 'ase_PartyPosition'), (-0x3CEE, 'ase_LevelMap'), (-0x6B00, 'ase_Monsters'),
                       (-0x67B2, 'ase_Items'), (-0x4B92, 'ase_ItemTypes')]},
    'eob2': {'size': 345, 'fields': {0x1B: 'hp', 0x1D: 'hpMax', 0x22: 'class', 0x26: 'level', 0xDD: 'inventory'},
             'areas': [(-0x783C, 'ase_PartyPosition'), (-0x42AA, 'ase_LevelMap'), (-0x77E0, 'ase_Monsters'),
                       (-0x7440, 'ase_Items'), (-0x519C, 'ase_ItemTypes')]},
}
MIN_ANCHOR = 6
MIN_SHAPE = 20
MIN_TABLE = 8


def find_targets(args):
    """{label: path} for the target programs among the files and directories given."""
    want = {t[1]: t[0] for t in TARGETS}
    out = {}
    files = []
    for a in args:
        if os.path.isdir(a):
            for d, _dirs, fs in os.walk(a):
                files.extend(os.path.join(d, f) for f in fs if f.upper().endswith(('.EXE', '.OVL')))
        else:
            files.append(a)
    for f in files:
        with open(f, 'rb') as fh:
            h = hashlib.sha1(fh.read()).hexdigest()
        if h in want and want[h] not in out:
            out[want[h]] = f
    return out


class Prog:
    """One target: its analysis, names and function fingerprints."""

    def __init__(self, label, path):
        self.label, self.path = label, path
        t = next(t for t in TARGETS if t[0] == label)
        self.sha1, self.game, self.kind = t[1], t[2], t[3]
        self.p = p = Program(path)
        self.hints = cfg.find_hints(p)
        self.a = cfg.analyse(p, self.hints)
        self.dg_lo = p.dgroup * 16 if p.dgroup is not None and p.kind != 'driver' else None
        self.names = {}                                   # key -> (kind, name, source, note)
        self.fp = {}                                      # function key -> (fingerprint, instruction count)
        self.shape = {}                                   # function key -> hash of its mnemonic sequence
        self.callees = {}                                 # function key -> callee keys in call-site order
        self.stats = collections.Counter()

    # -- addresses ---------------------------------------------------------------------------------------------
    def fmt(self, key):
        if key[0] == 'DGROUP':
            return 'DGROUP:%04x' % key[1]
        f = self.a.funcs.get(key)
        return self.p.fmt(key[0], key[1], f.cs if f is not None and key[0] == 'r' else None)

    def parse(self, s):
        if s.upper().startswith('DGROUP:'):
            return ('DGROUP', int(s.split(':')[1], 16))
        space, off, _cs = self.a.parse_addr(s)
        return (space, off)

    def name(self, key, kind, name, source, note=''):
        old = self.names.get(key)
        if old is None or SOURCES.index(source) < SOURCES.index(old[2]):
            self.names[key] = (kind, name, source, note)
            return True
        return False

    # -- sources -----------------------------------------------------------------------------------------------
    def seed(self):
        a = self.a
        for key, n in a.names.items():
            self.name(key, 'data' if n in cfg.LIB_DATA else 'func', n, 'lib')
        for h in self.hints:
            if h[0] == 'name':
                key = self.parse(h[1])
                self.name(key, 'func' if key in a.funcs else 'data', h[2], 'hand', h[3] if len(h) > 3 else '')
            elif h[0] == 'functable':
                self.functable(self.parse(h[1]), int(h[2], 0), h[3], h[4] if len(h) > 4 else '')
        if self.game and self.dg_lo is not None:
            self.kyra_tables()
        if self.label in ('eob1/eob', 'eob2/start'):
            self.ase()

    def functable(self, key, count, src, evidence):
        names = scummvm.inf_opcodes(self.game) if src == 'scummvm:inf' else []
        p = self.p
        lin = self.dg_lo + key[1] if key[0] == 'DGROUP' else key[1]
        self.name(key, 'data', 'InfOpcodeTable' if src == 'scummvm:inf' else 'table', 'scummvm',
                  '%d far code pointers; %s' % (count, evidence))
        for i in range(min(count, len(names))):
            off, seg = struct.unpack_from('<HH', p.image, lin + 4 * i)
            t = self.a.far_target(seg, off) if lin + 4 * i + 2 in p.relocs else None
            if t is None:
                self.stats['functable unresolved'] += 1
                continue
            if self.name((t[0], t[1]), 'func', names[i], 'scummvm', 'INF opcode %d (%s entry %d)' % (
                    -(i + 1), self.fmt(key), i)):
                self.stats['scummvm functions'] += 1

    def ase(self):
        """The party array: the base that the DS-relative [reg+disp] accesses within 8 instructions of the record
        size (mov reg, size / imul) fall into, in the record (scored by the ASE fields hit); then ASE's areas at their
        distances from character 1's name."""
        spec = ASE[self.game]
        size, a = spec['size'], self.a
        disps = collections.Counter()
        for f in a.funcs.values():
            ins = a.insn[f.space]
            ks = sorted(f.insns)
            for i, k in enumerate(ks):
                r = ins[k].raw
                if not any(o.type == X.X86_OP_IMM and o.imm & 0xFFFF == size for o in r.operands):
                    continue
                for kk in ks[i + 1:i + 9]:
                    for o in ins[kk].raw.operands:
                        if o.type == X.X86_OP_MEM and o.mem.base not in (0, X.X86_REG_BP) and not o.mem.index \
                                and o.mem.segment in (0, X.X86_REG_DS) and (o.mem.disp & 0xFFFF) >= 0x100:
                            disps[o.mem.disp & 0xFFFF] += 1
        best = None
        for d in disps:
            for fo in spec['fields']:
                b = d - fo
                hits = sum(disps[b + x] for x in spec['fields'])
                if best is None or hits > best[0]:
                    best = (hits, b)
        if not best or best[0] < 10:
            self.stats['ase party not found'] += 1
            return
        hits, base = best
        inside = sum(c for d, c in disps.items() if base <= d < base + size)
        self.name(('DGROUP', base), 'data', 'party', 'ase', '6 records of %d bytes; %d accesses in the first record '
                  'next to the record size, %d at ASE fields' % (size, inside, hits))
        for d, n in spec['areas']:
            self.name(('DGROUP', (base + 2 + d) & 0xFFFF), 'data', n, 'ase', 'ASE: party name %+#x' % d)
        self.stats['ase areas'] += len(spec['areas'])

    def kyra_tables(self):
        p = self.p
        lo = self.dg_lo
        img = bytes(p.image[lo:])
        far = collections.defaultdict(list)              # DGROUP offset -> DGROUP offsets of far pointers to it
        for k in range(0, len(img) - 3):                 # Westwood's data is not word-aligned
            if lo + k + 2 in p.relocs and p.relocs[lo + k + 2] == p.dgroup:
                far[struct.unpack_from('<H', img, k)[0]].append(k)
        small = p.kind == 'exe'                          # small model: near data pointers
        for name, kind, val in scummvm.tables(self.game):
            if kind == 'bytes':
                if len(val) < MIN_TABLE or not any(val):
                    continue
                at = img.find(val)
                if at < 0:
                    self.stats['kyra tables not found'] += 1
                    continue
                if img.find(val, at + 1) >= 0:
                    self.stats['kyra tables ambiguous'] += 1
                    continue
                self.name(('DGROUP', at), 'data', name, 'scummvm', 'kyra.dat table, %d bytes' % len(val))
                self.stats['kyra tables'] += 1
            else:
                self.string_list(name, val, img, far, small)

    def string_list(self, name, strs, img, far, small):
        def occurrences(s):
            out, k = [], img.find(s + b'\0')
            while k >= 0 and len(out) < 64:
                out.append(k)
                k = img.find(s + b'\0', k + 1)
            return out

        def at(t, s):
            return img[t:t + len(s) + 1] == s + b'\0'
        idx = [(i, s) for i, s in enumerate(strs) if s]
        if not idx:
            return
        best = None
        for stride, ptrs in ((4, far),) + (((2, None),) if small else ()):
            cands = collections.Counter()
            for i, s in idx:
                for o in occurrences(s):
                    if ptrs is not None:
                        for d in ptrs.get(o, ()):
                            cands[d - stride * i] += 1
                    else:
                        o16 = struct.pack('<H', o)
                        k = img.find(o16)
                        n = 0
                        while k >= 0 and n < 16:
                            cands[k - stride * i] += 1
                            k = img.find(o16, k + 1)
                            n += 1
            for start, _n in cands.most_common(8):
                if start < 0:
                    continue
                score = 0
                for i, s in idx:
                    e = start + stride * i
                    if e + stride > len(img):
                        break
                    if stride == 4 and not (self.dg_lo + e + 2 in self.p.relocs):
                        continue
                    if at(struct.unpack_from('<H', img, e)[0], s):
                        score += 1
                need = len(idx) if stride == 2 else max(2, (len(idx) * 6 + 9) // 10)
                if score >= need and (best is None or score > best[0]):
                    best = (score, start, stride)
            if best:
                break
        if best:
            score, start, stride = best
            self.name(('DGROUP', start), 'data', name, 'scummvm', 'kyra.dat string list: %d %s pointers, %d of %d '
                      'strings match' % (len(strs), 'far' if stride == 4 else 'near', score, len(idx)))
            self.stats['kyra string lists'] += 1
            for i, s in idx:
                t = struct.unpack_from('<H', img, start + stride * i)[0]
                if at(t, s):
                    self.name(('DGROUP', t), 'data', '%s_%d' % (name, i), 'scummvm', 'string')
            return
        found = 0
        for i, s in idx:
            occ = occurrences(s)
            if len(occ) == 1 and len(s) >= 4:
                self.name(('DGROUP', occ[0]), 'data', '%s_%d' % (name, i), 'scummvm', 'string, no table found')
                found += 1
        self.stats['kyra string lists, strings only' if found else 'kyra string lists not found'] += 1

    # -- fingerprints ------------------------------------------------------------------------------------------
    def fingerprints(self):
        a, p = self.a, self.p
        for key, f in a.funcs.items():
            if f.sources & {'lib'} or not f.insns:
                continue
            sp = f.space
            raw = p.space_bytes(sp)
            fix = set()
            for k in p.fixup_sites(sp):
                fix.update((k, k + 1))
            ins = a.insn[sp]
            h, shape = hashlib.sha1(), hashlib.sha1()
            n = 0
            for off in sorted(f.insns):
                i = ins[off]
                b = bytearray(raw[off:off + i.size])
                r = i.raw
                mask = set(x - off for x in range(off, off + i.size) if x in fix)
                if r.disp_size == 2:
                    mask.update((r.disp_offset, r.disp_offset + 1))
                if r.imm_size == 2 or (i.id in (X.X86_INS_LCALL, X.X86_INS_LJMP) and r.imm_size):
                    mask.update(range(r.imm_offset, i.size))
                if i.id in (X.X86_INS_CALL, X.X86_INS_JMP) and r.operands and r.operands[0].type == X.X86_OP_IMM:
                    mask.update(range(1, i.size))
                for m in mask:
                    if 0 <= m < len(b):
                        b[m] = 0
                h.update(bytes([len(b)]) + bytes(b))
                shape.update(i.raw.mnemonic.encode() + b''.join(
                    b' %d' % (o.imm & 0xFFFF) for o in r.operands if o.type == X.X86_OP_IMM and
                    (o.imm & 0xFFFF) < 0x100 and i.id not in (X.X86_INS_CALL, X.X86_INS_LCALL) and
                    X.X86_GRP_JUMP not in r.groups) + b';')
                n += 1
            self.fp[key] = (h.hexdigest(), n)
            self.shape[key] = shape.hexdigest()
            self.callees[key] = [k for _s, k in sorted(f.calls) if k in a.funcs]

    def by_fp(self):
        out = collections.defaultdict(list)
        for key, (h, _n) in self.fp.items():
            out[h].append(key)
        return out

    def by_shape(self):
        out = collections.defaultdict(list)
        for key, h in self.shape.items():
            out[h].append(key)
        return out


def match_pair(A, B):
    """Matched function pairs (key in A, key in B, how) between two programs."""
    fa, fb = A.by_fp(), B.by_fp()
    pairs, used_a, used_b = [], set(), set()
    queue = []
    for h, ka in fa.items():
        kb = fb.get(h)
        if kb and len(ka) == 1 and len(kb) == 1 and A.fp[ka[0]][1] >= MIN_ANCHOR:
            queue.append((ka[0], kb[0], 'unique'))

    def run():
        while queue:
            x, y, how = queue.pop()
            if x in used_a or y in used_b:
                continue
            used_a.add(x)
            used_b.add(y)
            pairs.append((x, y, how))
            ca, cb = A.callees.get(x, []), B.callees.get(y, [])
            if len(ca) == len(cb):
                for u, v in zip(ca, cb):
                    if u in A.fp and v in B.fp and u not in used_a and v not in used_b and (
                            A.fp[u][0] == B.fp[v][0] or A.shape[u] == B.shape[v]):
                        queue.append((u, v, 'callee'))
    run()
    sa, sb = A.by_shape(), B.by_shape()                   # second tier: the same mnemonics, found once in each
    for h, ka in sa.items():
        kb = sb.get(h)
        if kb and len(ka) == 1 and len(kb) == 1 and A.fp[ka[0]][1] >= MIN_SHAPE:
            queue.append((ka[0], kb[0], 'shape'))
    run()
    return pairs


def groups(progs):
    """Union of the pairwise matches: [[(label, key), ...], ...]."""
    parent = {}

    def find(x):
        while parent.setdefault(x, x) != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x
    labels = sorted(progs)
    stats = {}
    for kind in ('exe', 'driver'):
        ls = [l for l in labels if progs[l].kind == kind]
        for i in range(len(ls)):
            for j in range(i + 1, len(ls)):
                A, B = progs[ls[i]], progs[ls[j]]
                pr = match_pair(A, B)
                stats[(ls[i], ls[j])] = (len(pr), sum(A.fp[x][1] for x, _y, _h in pr))
                for x, y, _how in pr:
                    parent[find((ls[j], y))] = find((ls[i], x))
    out = collections.defaultdict(list)
    for m in list(parent):
        out[find(m)].append(m)
    gs = sorted((sorted(g) for g in out.values() if len(g) > 1), key=lambda g: g[0])
    return gs, stats


def propagate(progs, gs):
    conflicts = []
    for g in gs:
        given = {}
        for label, key in g:
            n = progs[label].names.get(key)
            if n and n[2] in ('hand', 'scummvm'):
                given.setdefault(n[1], (label, key))
        if len(given) > 1:
            conflicts.append((g, sorted(given)))
            continue
        if not given:
            continue
        (name, (sl, sk)), = given.items()
        for label, key in g:
            if progs[label].name(key, 'func', name, 'match', 'from %s %s' % (sl, progs[sl].fmt(sk))):
                progs[label].stats['matched names'] += 1
    return conflicts


def write(progs, gs):
    for label, P in sorted(progs.items()):
        if not P.names:
            continue
        path = os.path.join(DERIVED, label, 'names.tsv')
        os.makedirs(os.path.dirname(path), exist_ok=True)
        rows = sorted(P.names.items(), key=lambda kv: (kv[0][0] != 'r', kv[0][0], kv[0][1]))
        with open(path, 'w', encoding='utf-8', newline='\n') as fh:
            fh.write('# Generated by tools/re/propagate.py (docs/94-phase1.md WP8); do not edit: hand-made names are\n'
                     '# \'name\' rows in hints.tsv. Rows: kind<TAB>address<TAB>name<TAB>source<TAB>note.\n')
            fh.write('sha1\t%s\n' % P.sha1)
            for key, (kind, name, source, note) in rows:
                fh.write('%s\t%s\t%s\t%s\t%s\n' % (kind, P.fmt(key), name, source, note))
    path = os.path.join(DERIVED, 'matches.tsv')
    with open(path, 'w', encoding='utf-8', newline='\n') as fh:
        fh.write('# Generated by tools/re/propagate.py: the same function in several programs (docs/94-phase1.md\n'
                 '# WP8). Rows: group<TAB>program<TAB>address<TAB>instructions<TAB>name.\n')
        for i, g in enumerate(gs):
            for label, key in g:
                P = progs[label]
                n = P.names.get(key)
                fh.write('%d\t%s\t%s\t%d\t%s\n' % (i + 1, label, P.fmt(key), P.fp[key][1], n[1] if n else ''))


def load_names(prog):
    """Names for a Program: the rows of the names.tsv whose sha1 row matches, [(kind, address, name, source)]."""
    sha1 = hashlib.sha1(prog.data).hexdigest()
    for label, s, _g, _k in TARGETS:
        if s == sha1:
            path = os.path.join(DERIVED, label, 'names.tsv')
            if os.path.exists(path):
                return [r[:4] for r in cfg.load_hints(path) if r[0] in ('func', 'data')]
    return []


def run(args):
    found = find_targets(args)
    progs = {}
    for label, path in sorted(found.items()):
        P = Prog(label, path)
        P.seed()
        P.fingerprints()
        progs[label] = P
    gs, pstats = groups(progs)
    conflicts = propagate(progs, gs)
    return progs, gs, pstats, conflicts


def report(progs, gs, pstats, conflicts):
    out = []
    for label, P in sorted(progs.items()):
        src = collections.Counter(v[2] for v in P.names.values())
        nf = sum(1 for k in P.a.funcs if k in P.names)
        out.append('%-11s functions %4d, named %4d; names: %s; %s' % (
            label, len(P.a.funcs), nf, ', '.join('%s %d' % (s, src[s]) for s in SOURCES if src[s]),
            ', '.join('%s %d' % kv for kv in sorted(P.stats.items()))))
    out.append('matched pairs (functions, instructions in the first program):')
    for (x, y), (n, ni) in sorted(pstats.items()):
        if n:
            out.append('  %-11s %-11s %4d %6d' % (x, y, n, ni))
    out.append('groups %d, functions in groups %d, name conflicts %d' % (len(gs), sum(len(g) for g in gs),
                                                                      len(conflicts)))
    for g, names in conflicts:
        out.append('  conflict %s: %s' % (', '.join('%s %s' % (l, progs[l].fmt(k)) for l, k in g), ', '.join(names)))
    return '\n'.join(out)


def main(argv):
    args = [x for x in argv if not x.startswith('--')]
    progs, gs, pstats, conflicts = run(args)
    print(report(progs, gs, pstats, conflicts))
    if '--write' in argv:
        write(progs, gs)
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
