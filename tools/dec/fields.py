# SPDX-License-Identifier: GPL-3.0-or-later
"""Field tables: the base-plus-displacement accesses of the game's code, per pointer source (docs/97-phase3.md WP9).

Usage: python -I tools/dec/fields.py <program> [--stride N]... [--source TEXT] [--min K] [--tsv file]
       python -I tools/dec/fields.py <program> --check [--list]

Records show in the code as a register that points at one, read or written at a displacement: `mov al,
es:[bx+0Dh]` after `les bx, [bp+6]` reads field 0Dh of the record a far pointer argument points at; `mov al,
[bx+0F58Fh]` after `mov dx, 0F3h / imul dx / mov bx, ax` reads a field of an element of a table of 0F3h-byte
records. This tool walks each function of the game's modules (build/asm's layout says which) block by block and
tracks what each register holds:

  idx s       an index scaled by s (`imul`/`mul` by a register holding a constant, `shl` by 1 or by CL holding a
              constant, `add r, r`): the displacements of accesses through it are the table's address plus a field;
  elem A s    such an index plus a table address (`add ax, 0F580h`): displacements are fields of that element;
  var NAME    loaded from a global (`mov bx, [d]`, `les bx, [d]`): a pointer kept in memory;
  arg F +N    loaded from a parameter of function F (`les bx, [bp+N]`), local F -N from a local;
  var/arg/local + idx s   such a pointer plus a scaled index: an array of records behind the pointer.

A block starts at a jump target, after a jump or return and at the function's entry, where every register is
unknown again; a call leaves AX, BX, CX, DX and ES unknown (Borland's callees keep SI, DI, BP and DS). Each access
is (source, displacement, size, read or write). --stride N keeps the sources of stride N, --source TEXT those whose
description contains TEXT; --min K drops sources with fewer than K accesses. Without --tsv the tables are printed:
for a stride, the displacements grouped into runs no wider than the stride, each run against the data label at or
below its first displacement (the table's start when the code reads its field 0). --tsv writes one row per
(source, displacement): source, displacement, the label there, sizes, reads, writes, functions.

--check holds the program's types to the code. The types are derived/dec/<game>/include/types.h (structs whose fields
carry their offset in a comment, DT_SIZE giving the size; Borland's sizes: int 2, long 4, a FAR pointer 4, a NEAR
one 2, a bare pointer is an error), the objects the 'object' rows of the program's hints.tsv
('object<TAB>addr<TAB>length<TAB>Type[count]<TAB>evidence', the emitter's rows: no label inside). It fails when a
comment's offset or a DT_SIZE disagrees with the layout, when a row's length is not the type's size times the count,
and when an access of a C module (any module modules.tsv does not mark asm-origin) lands in an object badly: off
every field (inside a field it may read the high word of a long or a far pointer, nothing else), or wider than the
field, or with a stride that is neither the record's nor a multiple of the elements of an array around the field.
The accesses are DS's (or SS's) through a stride or a table address, the absolute ones (`mov al, [party+27]`), and
those through a pointer that the same function (a parameter or local) or any function (a global) stored an element
address of one table in. --list prints every field access.
"""
import collections, os, re, sys
from bisect import bisect_right

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, '..', '..'))
sys.path[:0] = [HERE, os.path.join(ROOT, 'tools', 're'), os.path.join(ROOT, 'tools', 'build')]
import build  # noqa: E402
import cfg  # noqa: E402
import classify  # noqa: E402
import worklist  # noqa: E402
from image import Program  # noqa: E402
from capstone import x86_const as X  # noqa: E402

WIDE = {'al': 'ax', 'ah': 'ax', 'bl': 'bx', 'bh': 'bx', 'cl': 'cx', 'ch': 'cx', 'dl': 'dx', 'dh': 'dx',
        'eax': 'ax', 'ebx': 'bx', 'ecx': 'cx', 'edx': 'dx', 'esi': 'si', 'edi': 'di', 'ebp': 'bp', 'esp': 'sp'}
CALL_CLOBBERS = ('ax', 'bx', 'cx', 'dx', 'es')
DEC = os.path.join(ROOT, 'derived', 'dec')
HINTS = os.path.join(ROOT, 'derived', 're')
JUMPS = {X.X86_INS_JMP, X.X86_INS_LJMP, X.X86_INS_RET, X.X86_INS_RETF, X.X86_INS_IRET}


def wide(name):
    return WIDE.get(name, name)


def u16(v):
    return v & 0xFFFF


class Walker:
    def __init__(self, a, p, labels, dgroup):
        self.a, self.p, self.labels, self.dgroup = a, p, labels, dgroup
        new = lambda: {'sizes': set(), 'r': 0, 'w': 0, 'funcs': set(), 'mods': set(), 'segs': set(), 'modsegs': set()}
        self.acc = collections.defaultdict(new)
        self.absacc = collections.defaultdict(new)          # absolute DS accesses: displacement -> record
        self.mod = None
        self.slots = collections.defaultdict(set)   # ('arg'|'local', function, d) or ('var', d) -> {(table, stride)}

    def block_starts(self, f):
        sp = f.space
        preds = collections.defaultdict(set)
        for off in f.insns:
            for s in self.a.succ[sp].get(off, ()):
                preds[s].add(off)
        starts = {f.entry}
        for off in f.insns:
            lin = self.a.ends[sp].get(off)
            if lin is None or lin not in f.insns or preds[off] - {lin}:
                starts.add(off)
                continue
            if self.a.insn[sp][lin].raw.id in JUMPS:
                starts.add(off)
        return starts

    def walk(self, f, fname, mod=None):
        self.mod = mod
        sp = f.space
        starts = self.block_starts(f)
        regs, const = {}, {}
        for off in sorted(f.insns):
            if off in starts:
                regs, const = {}, {}
            ins = self.a.insn[sp][off].raw
            self.step(f, fname, ins, regs, const)

    def mem_source(self, f, o, regs):
        """The source an operand's base and index registers hold: (key, extra stride) or None."""
        m = o.mem
        names = [wide(self.reg(r)) for r in (m.base, m.index) if r]
        if not names or 'bp' in names and 'bp' not in regs:      # the frame
            return None
        srcs = [regs.get(n) for n in names]
        known = [s for s in srcs if s is not None]
        if not known:
            return None
        if len(known) == 1:
            return known[0]
        a, b = known
        if a[0] == 'idx' and b[0] != 'idx':
            a, b = b, a
        if b[0] == 'idx' and a[0] in ('var', 'arg', 'local'):
            return a + ('+idx', b[1])
        return None

    def reg(self, r):
        return self.md_reg(r) if r else None

    def step(self, f, fname, ins, regs, const):
        ops = ins.operands
        mn = ins.mnemonic
        # accesses through a tracked register
        for o in ops:
            if o.type == X.X86_OP_MEM and mn != 'lea':
                src = self.mem_source(f, o, regs)
                if src is not None:
                    rec = self.acc[(src, u16(o.mem.disp))]
                elif not o.mem.base and not o.mem.index and self.reg(o.mem.segment) in (None, '', 'ds'):
                    rec = self.absacc[u16(o.mem.disp)]          # an absolute DS access
                else:
                    continue
                w = o.access & 2 if hasattr(o, 'access') else 0
                rec['sizes'].add(o.size)
                rec['w' if w else 'r'] += 1
                rec['funcs'].add(fname)
                rec['mods'].add(self.mod)
                rec['segs'].add(self.reg(o.mem.segment) or 'ds')
                rec['modsegs'].add((self.mod, self.reg(o.mem.segment) or 'ds'))
        # register effects
        if mn in ('call', 'lcall'):
            for r in CALL_CLOBBERS:
                regs.pop(r, None)
                const.pop(r, None)
            return
        dst = wide(self.reg(ops[0].reg)) if ops and ops[0].type == X.X86_OP_REG else None
        if mn == 'mov' and len(ops) == 2 and ops[0].type == X.X86_OP_MEM and ops[1].type == X.X86_OP_REG:
            v = regs.get(wide(self.reg(ops[1].reg)))
            slot = self.loaded(f, ops[0], regs)
            if v is not None and v[0] == 'elem' and slot is not None and ops[0].size == 2:
                self.slots[slot].add((v[1], v[2]))      # a pointer to a table's element kept in memory
            return
        if mn == 'mov' and dst and len(ops) == 2:
            o = ops[1]
            regs.pop(dst, None)
            const.pop(dst, None)
            if o.type == X.X86_OP_IMM:
                const[dst] = u16(o.imm)
                if ops[0].size == 2 and u16(o.imm) >= 0x100:
                    regs[dst] = ('elem', u16(o.imm), 0)
            elif o.type == X.X86_OP_REG and ops[0].size == 2:
                s = wide(self.reg(o.reg))
                if s in regs:
                    regs[dst] = regs[s]
                if s in const:
                    const[dst] = const[s]
            elif o.type == X.X86_OP_MEM and ops[0].size == 2:
                src = self.loaded(f, o, regs)
                if src is not None:
                    regs[dst] = src
            return
        if mn in ('les', 'lds') and dst:
            regs.pop(dst, None)
            const.pop(dst, None)
            src = self.loaded(f, ops[1], regs)
            if src is not None:
                regs[dst] = src
            return
        if mn in ('imul', 'mul') and len(ops) == 1:
            o = ops[0]
            k = None
            if o.type == X.X86_OP_REG:
                k = const.get(wide(self.reg(o.reg)))
            for r in ('ax', 'dx'):
                regs.pop(r, None)
                const.pop(r, None)
            if k and o.size == 2:
                regs['ax'] = ('idx', k)
            return
        if mn in ('shl', 'sal') and dst and len(ops) == 2:
            o = ops[1]
            n = u16(o.imm) if o.type == X.X86_OP_IMM else const.get('cx') if o.type == X.X86_OP_REG else None
            cur = regs.get(dst)
            const.pop(dst, None)
            if n is not None and n < 16 and ops[0].size == 2:
                s = cur[1] if cur and cur[0] == 'idx' else 1
                regs[dst] = ('idx', s << n)
            else:
                regs.pop(dst, None)
            return
        if mn == 'add' and dst and len(ops) == 2 and ops[0].size == 2:
            o, cur = ops[1], regs.get(dst)
            const.pop(dst, None)
            if o.type == X.X86_OP_IMM and cur and cur[0] == 'idx' and u16(o.imm) >= 0x100:
                regs[dst] = ('elem', u16(o.imm), cur[1])
                return
            if o.type == X.X86_OP_REG:
                s = wide(self.reg(o.reg))
                other = regs.get(s)
                if s == dst and cur and cur[0] == 'idx':
                    regs[dst] = ('idx', cur[1] * 2)
                    return
                if cur and other:
                    if cur[0] == 'idx' and other[0] in ('var', 'arg', 'local'):
                        cur, other = other, cur
                    if other[0] == 'idx' and cur[0] in ('var', 'arg', 'local'):
                        regs[dst] = cur + ('+idx', other[1])
                        return
                    if other[0] == 'idx' and cur[0] == 'elem' and not cur[2]:
                        regs[dst] = ('elem', cur[1], other[1])
                        return
                    if cur[0] == 'idx' and other[0] == 'elem' and not other[2]:
                        regs[dst] = ('elem', other[1], cur[1])
                        return
            regs.pop(dst, None)
            return
        # anything else that writes a register forgets it
        try:
            _r, written = ins.regs_access()
        except Exception:
            written = ()
        for r in written:
            n = wide(self.reg(r))
            regs.pop(n, None)
            const.pop(n, None)

    def loaded(self, f, o, regs):
        """The source of a pointer loaded from memory operand o."""
        m = o.mem
        disp = u16(m.disp)
        if not m.base and not m.index:
            return ('var', disp)
        base = wide(self.reg(m.base)) if m.base else None
        if base == 'bp' and not m.index and 'bp' not in regs:
            d = m.disp if m.disp < 0x8000 else m.disp - 0x10000
            return ('arg' if d > 0 else 'local', f.key, d)
        return None

    def describe(self, src):
        kind = src[0]
        if kind == 'idx':
            return 'stride %Xh' % src[1]
        if kind == 'elem':
            return '%s + i*%Xh' % (self.name(src[1]), src[2]) if src[2] else 'table %s' % self.name(src[1])
        if kind == 'var':
            s = 'var %s' % self.name(src[1])
        else:
            s = '%s %s %+d' % (kind, self.fname(src[1]), src[2])
        if len(src) > 3 and src[-2] == '+idx':
            s += ' + i*%Xh' % src[-1]
        return s

    def fname(self, key):
        f = self.a.funcs.get(key)
        return self.p.fmt(key[0], key[1], f.cs if f else None)

    def name(self, off):
        lin = self.dgroup * 16 + off if self.dgroup is not None else off
        n = self.labels.get(lin)
        return n or 'DGROUP:%04X' % off

    def label_below(self, off):
        lin = self.dgroup * 16 + off
        best = None
        for l, n in self.labels.items():
            if l <= lin and (best is None or l > best[0]):
                best = (l, n)
        return best


def load_labels(pid):
    out, dgroup = {}, None
    with open(os.path.join(ROOT, 'build', 'asm', *pid.split('/'), 'labels.tsv'), encoding='utf-8') as fh:
        for line in fh:
            f = line.rstrip('\n').split('\t')
            if f[0] == '#dgroup':
                dgroup = int(f[1], 16) if f[1] != '-' else None
                continue
            if f[3] == 'r':
                out.setdefault(int(f[4], 16), f[0])
    return out, dgroup


def run(pid):
    row = next(r for r in build.PROGRAMS if r[0] == pid)
    p = Program(build.find_original(row[1], row[2], row[3]))
    a = cfg.analyse(p)
    labels, dgroup = load_labels(pid)
    w = Walker(a, p, labels, dgroup)
    w.md_reg = a.md.reg_name
    index = classify.module_index(pid)
    for f in sorted(a.funcs.values(), key=lambda f: (f.space, f.entry)):
        mod, _kind = classify.module_of(index, f.space, f.entry)
        if mod is None or not worklist.is_game(mod):
            continue
        w.walk(f, w.fname(f.key), mod)
    return w


# -- types (--check) -------------------------------------------------------------------------------------------------
BASIC = {'char': 1, 'signed char': 1, 'unsigned char': 1, 'u8': 1, 's8': 1, 'int': 2, 'unsigned': 2,
         'unsigned int': 2, 'short': 2, 'unsigned short': 2, 'u16': 2, 's16': 2, 'long': 4, 'unsigned long': 4,
         'u32': 4, 's32': 4}
STRUCT_HEAD = re.compile(r'^\s*(typedef\s+)?struct\s+(\w+)\s*\{')
STRUCT_END = re.compile(r'^\s*\}\s*(\w*)\s*;')
ALIAS = re.compile(r'^\s*typedef\s+((?:unsigned\s+|signed\s+)?\w+)\s+(\w+)\s*;')
SIZE = re.compile(r'^\s*DT_SIZE\(\s*(\w+)\s*,\s*(0[xX][0-9A-Fa-f]+|\d+)\s*\)\s*;')
FUNCPTR = re.compile(r'^\s*[\w\s]+?\(\s*(FAR|NEAR)?\s*\*\s*(\w+)\s*\)\s*\([^)]*\)\s*;\s*(.*)$')
FIELD = re.compile(r'^\s*((?:const\s+|struct\s+)*)((?:unsigned\s+|signed\s+)?\w+)\s*(FAR|NEAR|HUGE)?\s*(\*)?\s*(\w+)\s*'
                   r'((?:\[\s*\w+\s*\])*)\s*;\s*(.*)$')
OFFSET = re.compile(r'^/\*\s*([0-9A-Fa-f]+)\b')


class Types:
    """The structs of a types.h: per struct its size, its fields (name, offset, size, element size, count, type) and
    its leaves (offset, size, path), the scalars it is made of; errors in self.errors."""
    def __init__(self, path):
        self.path = path
        self.alias, self.structs, self.declared, self.errors = {}, {}, {}, []
        with open(path, encoding='utf-8') as fh:
            text = fh.read()
        def blank(m):                           # keep a field's trailing comment, blank the others (lines stay)
            if text[text.rfind('\n', 0, m.start()) + 1:m.start()].strip():
                return m.group(0)
            return re.sub(r'[^\n]', ' ', m.group(0))
        text = re.sub(r'/\*.*?\*/', blank, text, flags=re.S)
        cur = None
        for n, line in enumerate(text.split('\n'), 1):
            if cur is None:
                m = STRUCT_HEAD.match(line)
                if m:
                    cur = {'name': m.group(2), 'fields': [], 'off': 0, 'line': n}
                    continue
                m = ALIAS.match(line)
                if m and 'struct' not in line:
                    self.alias[m.group(2)] = m.group(1)
                    continue
                m = SIZE.match(line)
                if m:
                    self.declared[m.group(1)] = int(m.group(2), 0)
                continue
            m = STRUCT_END.match(line)
            if m:
                self.structs[cur['name']] = cur
                if m.group(1):
                    self.alias[m.group(1)] = 'struct ' + cur['name']
                cur['size'] = cur['off']
                cur = None
                continue
            if not line.strip():
                continue
            self.field(cur, line, n)
        for name, n in sorted(self.declared.items()):
            got = self.size(name)
            if got != n:
                self.errors.append('DT_SIZE(%s, %#x): the fields make %s bytes' % (name, n, got))
        for s in self.structs.values():
            s['leaves'], s['arrays'] = self.expand(s)

    def field(self, cur, line, n):
        m = FUNCPTR.match(line)
        if m:
            kind, name, rest, size, dims, typ = m.group(1), m.group(2), m.group(3), None, '', 'code pointer'
            size = {'FAR': 4, 'NEAR': 2}.get(kind)
            if size is None:
                self.errors.append('%s line %d: %s: a pointer without FAR or NEAR' % (self.path, n, name))
                size = 4
        else:
            m = FIELD.match(line)
            if not m:
                self.errors.append('%s line %d: not a field: %s' % (self.path, n, line.strip()))
                return
            base, ptr, star, name, dims, rest = m.group(2), m.group(3), m.group(4), m.group(5), m.group(6), m.group(7)
            if star:
                size, typ = {'FAR': 4, 'HUGE': 4, 'NEAR': 2}.get(ptr), '%s pointer' % base
                if size is None:
                    self.errors.append('%s line %d: %s: a pointer without FAR or NEAR' % (self.path, n, name))
                    size = 4
            else:
                size, typ = self.size(base), base
                if size is None:
                    self.errors.append('%s line %d: %s: unknown type %s' % (self.path, n, name, base))
                    size = 1
        count = 1
        for d in re.findall(r'\[\s*(\w+)\s*\]', dims):
            count *= int(d, 0)
        mo = OFFSET.match(rest.strip())
        if mo is None:
            self.errors.append('%s line %d: %s has no offset comment' % (self.path, n, name))
        elif int(mo.group(1), 16) != cur['off']:
            self.errors.append('%s line %d: %s at %X, its comment says %s' % (self.path, n, name, cur['off'],
                                                                             mo.group(1)))
        dl = [int(d, 0) for d in re.findall(r'\[\s*(\w+)\s*\]', dims)]
        cur['fields'].append({'name': name, 'off': cur['off'], 'esize': size, 'count': count, 'dims': dl,
                              'type': typ})
        cur['off'] += size * count

    def resolve(self, name):
        seen = set()
        while name in self.alias and name not in seen:
            seen.add(name)
            name = self.alias[name]
        return name

    def size(self, name):
        name = self.resolve(name)
        if name in BASIC:
            return BASIC[name]
        if name.startswith('struct '):
            name = name[7:]
        s = self.structs.get(name)
        return s['off'] if s and 'size' in s else None

    def struct(self, name):
        name = self.resolve(name)
        return self.structs.get(name[7:] if name.startswith('struct ') else name)

    def expand(self, s, base=0, prefix=''):
        """Leaves [(offset, size, path)] and arrays [(start, end, element size)] of struct s at base."""
        leaves, arrays = [], []
        for f in s['fields']:
            sub = self.struct(f['type']) if not f['type'].endswith('pointer') else None
            esz, off = f['esize'], base + f['off']
            dims = f['dims']
            if dims:
                inner = esz
                for d in reversed(dims):
                    arrays.append((off, off + inner * d, inner))
                    inner *= d
            for i in range(f['count']):
                idx = ''
                if dims:
                    k, parts = i, []
                    for d in reversed(dims):
                        parts.append(k % d)
                        k //= d
                    idx = ''.join('[%d]' % x for x in reversed(parts))
                path = '%s%s%s' % (prefix, f['name'], idx)
                if sub is not None:
                    lv, ar = self.expand(sub, off + i * esz, path + '.')
                    leaves += lv
                    arrays += ar
                else:
                    leaves.append((off + i * esz, esz, path))
        return leaves, arrays


OBJECT_TYPE = re.compile(r'^(\w+)(?:\s+(FAR|NEAR)\s*\*)?(?:\[(\d+)\])?$')    # u8 FAR *, EoBItem[500]


def object_rows(pid):
    """[(DGROUP offset, length, type name, count, row text)] of the program's 'object' rows."""
    out = []
    path = os.path.join(HINTS, *pid.split('/'), 'hints.tsv')
    if not os.path.exists(path):
        return out
    for row in cfg.load_hints(path):
        if row[0] == 'object' and len(row) >= 4:
            seg, off = row[1].split(':')
            if seg != 'DGROUP':
                raise SystemExit('%s: object rows in DGROUP only (%s)' % (pid, row[1]))
            m = OBJECT_TYPE.match(row[3])
            if not m:
                raise SystemExit('%s: object type %r is not Type, Type FAR * or Type NEAR *, [count] after it'
                                 % (pid, row[3]))
            tname = m.group(1) + (' %s *' % m.group(2) if m.group(2) else '')
            out.append((int(off, 16), int(row[2], 16), tname, int(m.group(3) or 1), '\t'.join(row[:4])))
    return out


def judge(o, rel, sizes, stride):
    """The leaf (offset, size, path) at offset rel of a record of object o and what is wrong with accesses of these
    sizes and this stride there ([] when nothing)."""
    lo, lsz, lpath = o['leaves'][bisect_right(o['starts'], rel) - 1]
    why = []
    for z in sorted(sizes):
        if z > lsz:
            why.append('%d bytes wide, the field %d' % (z, lsz))
        elif rel != lo and not (lsz == 4 and z == 2 and rel - lo == 2):
            why.append('%d bytes at +%d of the field' % (z, rel - lo))       # only a long's or far pointer's high word
    if stride and stride % o['size'] and not any(a <= rel < b and stride % e == 0 for a, b, e in o['arrays']):
        why.append("stride %Xh, neither the record's (%Xh) nor an array's" % (stride, o['size']))
    return (lo, lsz, lpath), why


def layout(t, tname, count=1):
    """An object record of type tname of Types t, for judge()."""
    s, size = t.struct(tname), t.size(tname)
    if tname.endswith('*'):                               # a pointer: one field, a far one read as two words
        s, size = None, 4 if ' FAR ' in tname else 2
    leaves, arrays = (s['leaves'], s['arrays']) if s else ([(0, size, tname)], [])
    return {'type': tname, 'count': count, 'size': size, 'leaves': leaves, 'arrays': arrays,
            'starts': [x[0] for x in leaves]}


def check(pid, w, listing=False):
    """--check: (errors of the types and rows, mismatched accesses, report lines)."""
    path = os.path.join(DEC, pid.split('/')[0], 'include', 'types.h')
    if not os.path.exists(path):
        return ['no %s' % os.path.relpath(path, ROOT)], [], []
    t = Types(path)
    errors = list(t.errors)
    objs = []
    for off, length, tname, count, text in object_rows(pid):
        size = layout(t, tname)['size'] if tname.endswith('*') or t.size(tname) else None
        if size is None:
            errors.append('%s: no type %s in types.h' % (text, tname))
            continue
        if size * count != length:
            errors.append('%s: %s is %Xh bytes, %d of them %Xh' % (text, tname, size, count, size * count))
        o = layout(t, tname, count)
        o.update({'off': off, 'end': off + size * count, 'text': text, 'n': 0, 'seen': set(), 'bad': [],
                  'skipped': 0, 'lines': []})
        objs.append(o)
    objs.sort(key=lambda o: o['off'])
    asm = {m for m, v in build.dec_modules(pid).items() if v[0] == 'asm-origin'}
    acc = []
    for (src, d), rec in w.acc.items():
        if src[0] == 'idx':
            acc.append((d, src[1], rec, w.describe(src)))
        elif src[0] == 'elem':
            acc.append((u16(src[1] + d), src[2], rec, w.describe(src)))
        elif src[0] in ('arg', 'local', 'var') and src[-2:-1] != ('+idx',):
            slot = w.slots.get(src)
            if slot and len(slot) == 1:                 # a pointer to an element of one table
                (table, stride), = slot
                acc.append((u16(table + d), stride, rec, 'via ' + w.describe(src)))
    for d, rec in w.absacc.items():
        acc.append((d, 0, rec, 'absolute'))
    for addr, stride, rec, desc in sorted(acc, key=lambda x: (x[0], x[1])):
        o = next((o for o in objs if o['off'] <= addr < o['end']), None)
        if o is None:
            continue
        if rec['mods'] <= asm:
            o['skipped'] += 1
            continue
        if not desc.startswith('via ') and not {sg for m, sg in rec['modsegs'] if m not in asm} & {'ds', 'ss'}:
            continue                                # a table in the code segment or behind ES: not DGROUP's (an
                                                    # assembler module's DS may be its CS: code's tables)
        o['n'] += rec['r'] + rec['w']
        rel = (addr - o['off']) % o['size']
        (lo, lsz, lpath), why = judge(o, rel, rec['sizes'], stride)
        o['seen'].add(lpath.split('[')[0].split('.')[0])
        where = '%s+%Xh %s%s (%s, %s)' % (o['type'], rel, lpath, '' if rel == lo else '+%d' % (rel - lo), desc,
                                          ' '.join(sorted(rec['funcs'])))
        if why:
            o['bad'].append('%s: %s' % (where, '; '.join(why)))
        elif listing:
            o['lines'].append('%s %s' % (where, ','.join(str(z) for z in sorted(rec['sizes']))))
    lines = ['%s: %d types in %s, %d objects' % (pid, len(t.structs), os.path.relpath(path, ROOT), len(objs))]
    for o in objs:
        s = t.struct(o['type'])
        nf = len(s['fields']) if s else 1
        lines.append('  %-26s DGROUP:%04X: %4d accesses, %2d of %2d fields, %d mismatches%s' % (
            '%s[%d]' % (o['type'], o['count']), o['off'], o['n'], len(o['seen']), nf, len(o['bad']),
            ', %d sources only in assembler modules' % o['skipped'] if o['skipped'] else ''))
        lines += ['    ' + x for x in o['lines']]
        lines += ['    mismatch ' + b for b in o['bad']]
    return errors, [b for o in objs for b in o['bad']], lines


def runs(disps, stride):
    """Displacements in runs no wider than the stride."""
    out = []
    for d in sorted(disps):
        if out and d - out[-1][0] < stride:
            out[-1].append(d)
        else:
            out.append([d])
    return out


def main(argv):
    args = [x for x in argv if not x.startswith('--')]
    opts = {}
    i = 0
    while i < len(argv):
        if argv[i] in ('--stride', '--source', '--min', '--tsv'):
            opts.setdefault(argv[i], []).append(argv[i + 1])
            args.remove(argv[i + 1]) if argv[i + 1] in args else None
            i += 2
        else:
            i += 1
    if len(args) != 1:
        print(__doc__)
        return 2
    pid = args[0]
    w = run(pid)
    if '--check' in argv:
        errors, bad, lines = check(pid, w, '--list' in argv)
        print('\n'.join(lines))
        for e in errors:
            print('  error ' + e)
        print('%s: %s' % (pid, 'ok' if not errors and not bad else '%d errors, %d mismatches' % (len(errors),
                                                                                                 len(bad))))
        return 1 if errors or bad else 0
    strides = {int(x, 16) for x in opts.get('--stride', ())}
    want = opts.get('--source', [None])[0]
    lo = int(opts.get('--min', ['1'])[0])
    by = collections.defaultdict(dict)
    for (src, d), rec in w.acc.items():
        by[src][d] = rec
    shown = []
    for src, fields in by.items():
        n = sum(r['r'] + r['w'] for r in fields.values())
        stride = (src[1] if src[0] == 'idx' else src[2] if src[0] == 'elem' else
                  src[-1] if src[-2:-1] == ('+idx',) else 0)
        if strides and stride not in strides:
            continue
        desc = w.describe(src)
        if want and want not in desc:
            continue
        if n < lo:
            continue
        shown.append((src, desc, n, fields))
    shown.sort(key=lambda x: (-x[2], x[1]))
    if '--tsv' in opts:
        with open(opts['--tsv'][0], 'w', encoding='utf-8', newline='\n') as fh:
            fh.write('# Generated by tools/dec/fields.py %s (docs/97-phase3.md WP9). Columns: source, displacement, '
                     'label there, sizes, reads, writes, functions.\n' % pid)
            for src, desc, n, fields in shown:
                for d, r in sorted(fields.items()):
                    fh.write('%s\t%04X\t%s\t%s\t%d\t%d\t%s\n' % (
                        desc, d, w.labels.get(w.dgroup * 16 + d, '') if w.dgroup is not None else '',
                        ','.join(str(s) for s in sorted(r['sizes'])), r['r'], r['w'], ' '.join(sorted(r['funcs']))))
        print('%d sources written to %s' % (len(shown), opts['--tsv'][0]))
        return 0
    for src, desc, n, fields in shown:
        print('%s: %d accesses, %d displacements' % (desc, n, len(fields)))
        if src[0] == 'idx':
            for run_ in runs(fields, src[1]):
                base = w.label_below(run_[0]) if w.dgroup is not None else None
                b = base[0] - w.dgroup * 16 if base else run_[0]
                print('  run %04X..%04X from %s: %s' % (run_[0], run_[-1], base[1] if base else '-', ' '.join(
                    '%+X:%s' % (d - b, ''.join(str(s) for s in sorted(fields[d]['sizes']))) for d in run_)))
        else:
            print('  ' + ' '.join('%X:%s%s' % (d, ''.join(str(s) for s in sorted(r['sizes'])), 'w' if r['w'] else '')
                                  for d, r in sorted(fields.items())))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
