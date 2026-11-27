# SPDX-License-Identifier: GPL-3.0-or-later
"""Compare a compiled C module with the original module (docs/97-phase3.md WP2).

Usage: python -I tools/dec/objdiff.py <program> <module> <file.c> <file.obj> [--func NAME] [--listing] [--quiet]

<program> is the database directory (eob1/start, eob1/eob, ...). The reference is the module's object from the
byte-identical build (build/asm/<program>/<module>.obj, assembled from derived/asm by tools/build/build.py, which
also writes labels.tsv there: every label with its address). The C file says where its definitions belong:
an address tag `/*@ 0000:0239 */` (or `/*@ o2106:0c77 */` in an overlay, `/*@ DGROUP:00a8 */` for data) before each
function and global, and before each extern declaration of a symbol of another module.

A module whose data the emitter writes to a data file of its own (<module>_d.asm, docs/97-phase3.md WP8) is
compared with both objects: the code with <module>.obj, the data with <module>_d.obj.

The comparison goes segment by segment (code by class CODE, data by segment name) and, in code, function by
function: the C side's functions start at their publics, else at the first line-number record after their tag
(cc.py compiles with -y); the original's at their tags. Instructions are decoded on both sides and aligned. A fixup
is compared by the place it names in the original program, not by its bytes: an external through the tags (C name ->
the original's label) and labels.tsv (label -> address), or through the publics of the original library objects
the program links (linkmap.json 'libobjects') for a name the assembler writes otherwise (Turbo C++'s F_LDIV@ is the
library's LDIV@, one place with two names), a target in the module's own segments as the original
module's piece start plus its offset. A near branch inside the module is compared as (function, instruction index).

Result per function: identical, or the number of instructions that differ and the size difference; per data
segment: size, differing bytes and fixups, and where each tagged variable lies against where the original has it.

As a library: compare(program, module, c_path, obj_path) -> Report.
"""
import collections, difflib, json, os, re, struct, sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, '..', '..'))
sys.path.insert(0, os.path.join(ROOT, 'tools', 're'))
import omf  # noqa: E402
from capstone import Cs, CS_ARCH_X86, CS_MODE_16, CS_GRP_JUMP, CS_GRP_CALL  # noqa: E402
from capstone import x86_const as X  # noqa: E402

ASM_OBJ = os.path.join(ROOT, 'build', 'asm')
TAG = re.compile(r'/\*@\s*((?:o[0-9a-fA-F]{4}|DGROUP|[0-9a-fA-F]{4}):[0-9a-fA-F]{4})\s*\*/')
LOC_BYTES = {0: 1, 1: 2, 2: 2, 3: 4, 4: 1, 5: 2}
_md = Cs(CS_ARCH_X86, CS_MODE_16)
_md.detail = True


class DiffError(Exception):
    pass


# -- the C source's tags ----------------------------------------------------------------------------------------
IDENT = re.compile(r'[A-Za-z_]\w*')
KEYWORDS = {'extern', 'static', 'register', 'const', 'volatile', 'unsigned', 'signed', 'char', 'int', 'short',
            'long', 'void', 'struct', 'union', 'enum', 'far', 'near', 'huge', 'cdecl', 'pascal', 'interrupt',
            '_far', '_near', '_huge', '_cdecl', '_pascal', '__far', '__near', 'FAR', 'NEAR', 'HUGE', 'typedef'}


def _declared_name(text):
    """The name a declaration or definition introduces: a function's name before its '(' (also through a
    parenthesised pointer declarator), else the last identifier before '=', '[', ';' or ','."""
    text = re.sub(r'/\*.*?\*/', ' ', text, flags=re.S)
    head = re.split(r'[=;{]', text, maxsplit=1)[0]
    head = re.sub(r'\b(?:FAR|NEAR|HUGE|_?_?far|_?_?near|_?_?huge)\b', ' ', head)
    first = head.find('(')                          # a pointer to a function: (*name)(parameters), at the first '('
    inner = re.compile(r'\(\s*\*+\s*([A-Za-z_]\w*)\s*\)\s*\(').match(head, first) if first >= 0 else None
    if inner:                                       # (a later one is a parameter: f(int a, void (*g)()))
        return inner.group(1), False
    m = next((x for x in re.finditer(r'([A-Za-z_]\w*)\s*\(', head) if x.group(1) not in KEYWORDS), None)
    if m:
        return m.group(1), True
    head = head.split('[', 1)[0]
    ids = [x for x in IDENT.findall(head) if x not in KEYWORDS]
    return (ids[-1] if ids else None), False


def read_tags(c_path):
    """[(address text, line number, name, is_function, is_definition)] in source order."""
    with open(c_path, encoding='latin-1') as fh:
        lines = fh.read().split('\n')
    out = []
    for i, line in enumerate(lines):
        for m in TAG.finditer(line):
            rest = line[m.end():]
            j = i
            text = rest
            while not re.search(r'[;{=]', text) and j + 1 < len(lines):
                j += 1
                text += '\n' + lines[j]
            name, func = _declared_name(text)
            if name is None:
                raise DiffError('%s:%d: tag %s before no declaration' % (c_path, i + 1, m.group(1)))
            head = re.sub(r'/\*.*?\*/', ' ', text, flags=re.S)
            is_extern = re.match(r'\s*extern\b', head) is not None
            body = re.search(r'[;{]', head)
            definition = not is_extern and not (func and body and body.group(0) == ';')
            out.append((m.group(1), i + 1, name, func, definition))
    return out


# -- the reference: labels.tsv ------------------------------------------------------------------------------------
class Labels:
    def __init__(self, program):
        path = os.path.join(ASM_OBJ, *program.split('/'), 'labels.tsv')
        if not os.path.exists(path):
            raise DiffError('%s missing: build the program first (tools/build/build.py %s)' % (path, program))
        self.by_name = {}
        self.by_addr = collections.defaultdict(list)
        self.seg_start = {}                             # segment name -> address of its first byte (linkmap.json)
        self.seg_class = {}                             # segment name -> its class
        self.group_start = {}                           # group name -> address of its first segment
        lm = os.path.join(ROOT, 'derived', 'asm', *program.split('/'), 'linkmap.json')
        if os.path.exists(lm):
            with open(lm, encoding='utf-8') as fh:
                segs = json.load(fh).get('segments', ())
                for sg in segs:
                    self.seg_start.setdefault(sg['name'], sg['start'])
                    self.seg_class.setdefault(sg['name'], sg.get('class', ''))
                # A group the map names on one of its segments (BC++'s _OVRGROUP_ on _EXEINFO_) is taken as the
                # segments of that class, as TLINK lays them out together: its frame is the first one's paragraph.
                for sg in segs:
                    if sg.get('group'):
                        starts = [x['start'] for x in segs if x.get('class') == sg.get('class')]
                        self.group_start[sg['group']] = min(starts)
        self.dgroup = None
        with open(path, encoding='utf-8') as fh:
            for line in fh:
                f = line.rstrip('\n').split('\t')
                if f[0] == '#dgroup':
                    self.dgroup = int(f[1], 16) if f[1] != '-' else None
                    continue
                name, mod, seg, sp, addr, off, insn = f
                rec = (name, mod, seg, sp, int(addr, 16), int(off, 16), insn == '1')
                self.by_name[name] = rec
                self.by_addr[(sp, int(addr, 16))].append(rec)

    def frame(self, at):
        """The paragraph of the code segment that holds the label at (space, address) of the program's memory,
        or None: what a segment fixup to the label gives."""
        if at is None or at[0] != 'r':
            return None
        seg = next((r[2] for r in self.by_addr.get(at, ()) if r[2].upper().endswith('TEXT') or is_far(r[2])
                    or self.in_group(r[2])), None)
        if seg is not None and self.in_group(seg):      # a public of a group's segment: the group is its frame
            cls = self.seg_class.get(seg)
            g = next((g for g, st in self.group_start.items()
                      if any(self.seg_start.get(x) == st and self.seg_class.get(x) == cls for x in self.seg_class)), None)
            if g is not None:
                return self.group_frame(g)
        return self.seg_frame(seg)

    def in_group(self, seg):
        """Whether a segment is one of a group's (group_start), whose paragraph a segment fixup gives."""
        cls = self.seg_class.get(seg)
        return bool(cls) and any(self.seg_class.get(s) == cls for s in self.group_seg_names())

    def group_seg_names(self):
        return [s for s in self.seg_class if any(self.seg_start.get(s) == g for g in self.group_start.values())]

    def group_frame(self, group):
        """The paragraph of a group (group_start), or None."""
        s = self.group_start.get(group)
        return s >> 4 if s is not None else None

    def seg_frame(self, seg):
        """The paragraph of the named segment of the program's memory (the paragraph its first byte lies in: the
        linker's frame of a BYTE-aligned segment), or None."""
        if seg is None:
            return None
        s = self.seg_start.get(seg, self.seg_start.get(seg.lower()))
        return s >> 4 if s is not None else None

    def addr(self, text):
        """(space, address) of a tag address."""
        a, b = text.split(':')
        if a == 'DGROUP':
            return 'r', self.dgroup * 16 + int(b, 16)
        if a.startswith('o'):
            return a, int(b, 16)
        return 'r', int(a, 16) * 16 + int(b, 16)


def is_far(seg):
    """A far data segment of the emitter's (far060): its paragraph is a fixup's frame, as a code segment's."""
    return re.match(r'far\d{3}$', seg, re.I) is not None


def lib_aliases(program, labels):
    """{public name: (space, address)} of the publics of the program's library objects (linkmap.json 'libobjects',
    the original objects that build.py --dec links), each at the place of the label at its module and offset."""
    path = os.path.join(ROOT, 'derived', 'asm', *program.split('/'), 'linkmap.json')
    if not os.path.exists(path):
        return {}
    with open(path, encoding='utf-8') as fh:
        libs = json.load(fh).get('libobjects', {})
    sys.path.insert(0, os.path.join(ROOT, 'tools', 'build'))
    import build
    at = {(r[1], r[2], r[5]): (r[3], r[4]) for recs in labels.by_addr.values() for r in recs}
    out = {}
    for mod, (lpath, mname, offset) in libs.items():
        for m in omf.parse(build.lib_module_bytes(os.path.join(ROOT, lpath), offset, mname)):
            for seg in m.segments[1:]:
                for off, name in seg.publics:
                    if (mod, seg.name, off) in at:
                        out.setdefault(name, at[(mod, seg.name, off)])
    return out


def link_name(name):
    return '_' + name


def read_asm_pieces(program, module):
    """{segment name: (space, start address)} of the module's pieces, from the generated source's headers."""
    path = os.path.join(ROOT, 'derived', 'asm', *program.split('/'), module + '.asm')
    if not os.path.exists(path):
        raise DiffError('%s missing' % path)
    out = {}
    seg = None
    with open(path, encoding='utf-8') as fh:
        for line in fh:
            m = re.match(r'^(\S+) SEGMENT\s*$', line)
            if m:
                seg = m.group(1)
                continue
            m = re.match(r'^; (o[0-9a-f]{4}|[0-9a-f]{4}):([0-9a-f]{4})-([0-9a-f]{4}), (\d+) bytes', line)
            if m and seg:
                if m.group(1).startswith('o'):
                    out[seg] = (m.group(1), int(m.group(2), 16), int(m.group(4)))
                else:
                    out[seg] = ('r', int(m.group(1), 16) * 16 + int(m.group(2), 16), int(m.group(4)))
                seg = None
    return out


# -- one object prepared --------------------------------------------------------------------------------------------
def role(seg):
    if getattr(seg, 'far_role', None):
        return seg.far_role
    return 'CODE' if seg.is_code else seg.name.upper()


def far_segments(mod):
    """The far data segments (class FAR_DATA) of an object that hold bytes, in the object's order."""
    return [s for s in mod.segments[1:] if (s.cls or '').upper() == 'FAR_DATA' and s.length]


class Side:
    def __init__(self, path, resolve_ext, place, labels=None, far_roles=None):
        mods = omf.read(path)
        if len(mods) != 1:
            raise DiffError('%s: %d modules' % (path, len(mods)))
        self.mod = m = mods[0]
        if far_roles is not None:                       # the C's far segments take the original's names, in order
            mine = far_segments(m)
            if len(mine) != len(far_roles):
                raise DiffError('%s: %d far data segments, the original module %d' % (path, len(mine),
                                                                                       len(far_roles)))
            for seg, r in zip(mine, far_roles):
                seg.far_role = r
        self.segs = {}
        for s in m.segments[1:]:
            r = role(s)
            if r in self.segs and self.segs[r].length and s.length:
                raise DiffError('%s: two segments of role %s' % (path, r))
            if r not in self.segs or s.length:
                self.segs[r] = s
        self.resolve_ext = resolve_ext
        self.place = place                              # (role, offset) -> (space, address) or None
        self.labels = labels                            # the program's Labels: segment fixups by paragraph
        self.fix = {}                                   # (role, at) -> (size, canonical target)
        for s in m.segments[1:]:
            for l in s.links:
                self.fix[(role(s), l.at)] = (LOC_BYTES.get(l.loc, 2), l)

    def target(self, seg, l, piece_base=None):
        """Canonical target of a fixup: ('at', space, address), ('ext', name, disp) or ('?', ...)."""
        m = self.mod
        n = LOC_BYTES.get(l.loc, 2)
        val = 0
        if l.segrel and l.loc in (1, 3, 5) and l.at + 2 <= seg.length:
            val = struct.unpack_from('<H', seg.data, l.at)[0]
        kind = 'off' if l.loc in (1, 5) else 'seg' if l.loc == 2 else 'ptr' if l.loc == 3 else 'loc%d' % l.loc
        rel = '' if l.segrel else 'rel'
        tm, ti = l.target
        if kind == 'seg':
            fr = self.seg_frame(tm, ti)
            if fr is not None:                          # the assembler names a code segment (mov ax, SEG36_TEXT),
                return (kind + rel, 'frame', fr)        # the C a symbol in it (seg _ovrInterrupt): the same value
        if tm == 2:
            name = m.externs[ti]
            at = self.resolve_ext(name)
            if at is not None:
                return (kind + rel, 'at', at[0], (at[1] + l.disp + val) & 0xFFFFF if kind != 'seg' else at[1])
            return (kind + rel, 'ext', name, l.disp + val)
        if tm == 0:
            t = m.segments[ti]
            if kind == 'seg':
                return (kind + rel, 'seg', role(t))
            at = self.place(role(t), l.disp + val)
            if at is not None:
                return (kind + rel, 'at', at[0], at[1])
            return (kind + rel, 'seg', role(t), l.disp + val)
        if tm == 1:
            return (kind + rel, 'grp', m.groups[ti], l.disp + val)
        return (kind + rel, '?', tm, ti)

    def seg_frame(self, tm, ti):
        """The paragraph a segment fixup to a code or far data segment or to a symbol in one gives, or None (a
        group, near data, an overlay, a target unknown)."""
        if self.labels is None:
            return None
        if tm == 2:
            return self.labels.frame(self.resolve_ext(self.mod.externs[ti]))
        if tm == 0:
            t = self.mod.segments[ti]
            if not t.is_code:
                name = getattr(t, 'far_role', t.name)  # a C module's own far segment: the original's name
                return self.labels.seg_frame(name) if is_far(name) else None
            if t.length:                                # the module's own code
                at = self.place(role(t), 0)
                return at[1] >> 4 if at and at[0] == 'r' else None
            return self.labels.seg_frame(t.name)
        if tm == 1:                                     # a group (mov ax, _OVRGROUP_): its first segment's paragraph
            return self.labels.group_frame(self.mod.groups[ti])
        return None


# -- instructions ---------------------------------------------------------------------------------------------------
class Insn:
    __slots__ = ('off', 'size', 'text', 'key', 'branch')

    def __init__(self, off, size, text, key, branch=None):
        self.off, self.size, self.text, self.key, self.branch = off, size, text, key, branch


def decode(side, seg, lo, hi, piece_base):
    """[Insn] of seg's bytes lo..hi; key: the bytes with fixup sites blanked, the canonical fixup targets, and a
    near branch's target offset (made a (function, index) pair later)."""
    data = bytes(seg.data)
    r = role(seg)
    out = []
    k = lo
    while k < hi:
        ins = next(_md.disasm(data[k:hi], k, 1), None)
        if ins is None:
            out.append(Insn(k, 1, 'db %02xh' % data[k], ('db', data[k])))
            k += 1
            continue
        b = bytearray(ins.bytes)
        tg = []
        for j in range(ins.size):
            f = side.fix.get((r, k + j))
            if f:
                n, l = f
                for q in range(n):
                    if j + q < len(b):
                        b[j + q] = 0
                tg.append((j, side.target(seg, l, piece_base)))
        branch = None
        if not tg and (ins.group(CS_GRP_JUMP) or ins.group(CS_GRP_CALL)) and len(ins.operands) == 1 \
                and ins.operands[0].type == X.X86_OP_IMM and ins.bytes[0] not in (0x9A, 0xEA):
            branch = ins.operands[0].imm & 0xFFFF
            rel = 1 if ins.size == 2 or ins.bytes[0] in (0xEB,) or 0x70 <= ins.bytes[0] <= 0x7F \
                or ins.bytes[0] in (0xE0, 0xE1, 0xE2, 0xE3) else 2
            for q in range(rel):
                b[-1 - q] = 0
        out.append(Insn(k, ins.size, '%s %s' % (ins.mnemonic, ins.op_str), (bytes(b), tuple(tg)), branch))
        k += ins.size
    return out


def keyed(insns, starts):
    """Keys with near branch targets as (function index, instruction index)."""
    pos = {ins.off: i for i, ins in enumerate(insns)}
    fidx = []
    for i, ins in enumerate(insns):
        fidx.append(max((n for n, s in enumerate(starts) if s <= ins.off), default=0))
    first = {}
    for i, ins in enumerate(insns):
        first.setdefault(fidx[i], i)
    out = []
    for i, ins in enumerate(insns):
        if ins.branch is not None:
            j = pos.get(ins.branch)
            if j is None:
                bt = ('mid', ins.branch)
            else:
                bt = ('fn', fidx[j], j - first[fidx[j]])
            out.append(ins.key + (bt,))
        else:
            out.append(ins.key)
    return out, fidx


# -- the comparison -------------------------------------------------------------------------------------------------
class FuncResult:
    def __init__(self, name, tag, ref, c, ops):
        self.name, self.tag, self.ref, self.c, self.ops = name, tag, ref, c, ops

    @property
    def identical(self):
        return self.c is not None and all(op == 'equal' for op, *_r in self.ops) and \
            sum(i.size for i in self.ref) == sum(i.size for i in self.c)

    @property
    def differing(self):
        return sum(max(i2 - i1, j2 - j1) for op, i1, i2, j1, j2 in self.ops if op != 'equal')


class Report:
    def __init__(self):
        self.funcs = []
        self.data = []                                  # (role, lines, ok)
        self.problems = []

    @property
    def identical(self):
        return not self.problems and all(f.identical for f in self.funcs) and all(ok for _r, _l, ok in self.data)

    def text(self, listing=False, only=None):
        out = []
        for f in self.funcs:
            if only and f.name != only:
                continue
            if f.c is None:
                out.append('  %-28s %s  not in the C' % (f.name, f.tag))
                continue
            rs, cs = sum(i.size for i in f.ref), sum(i.size for i in f.c)
            if f.identical:
                out.append('  %-28s %s  identical (%d bytes)' % (f.name, f.tag, rs))
            else:
                out.append('  %-28s %s  %d instructions differ, %d bytes against %d' % (
                    f.name, f.tag, f.differing, cs, rs))
                if listing or only:
                    out += listing_lines(f)
        for r, lines, ok in self.data:
            out += ['  ' + x for x in lines]
        out += ['  problem: ' + p for p in self.problems]
        return '\n'.join(out)


def listing_lines(f, context=3):
    out = []
    for op, i1, i2, j1, j2 in f.ops:
        if op == 'equal':
            n = i2 - i1
            show = list(range(i1, i2)) if n <= 2 * context else list(range(i1, i1 + context)) + [None] + \
                list(range(i2 - context, i2))
            for k in show:
                if k is None:
                    out.append('      ...')
                    continue
                a, b = f.ref[k], f.c[j1 + (k - i1)]
                out.append('      %04x %-36s %04x %s' % (a.off, a.text, b.off, b.text))
            continue
        for q in range(max(i2 - i1, j2 - j1)):
            a = f.ref[i1 + q] if i1 + q < i2 else None
            b = f.c[j1 + q] if j1 + q < j2 else None
            out.append('    ! %s %s' % ('%04x %-36s' % (a.off, a.text) if a else ' ' * 41,
                                         '%04x %s' % (b.off, b.text) if b else ''))
    return out


def compare(program, module, c_path, obj_path):
    rep = Report()
    labels = Labels(program)
    tags = read_tags(c_path)
    pieces = read_asm_pieces(program, module)
    ref_obj = os.path.join(ASM_OBJ, *program.split('/'), module + '.obj')
    if not os.path.exists(ref_obj):
        raise DiffError('%s missing: build the program first' % ref_obj)
    alias = {}                                          # C link name -> (space, address)
    for at, _line, name, _func, _defn in tags:
        alias[link_name(name)] = labels.addr(at)

    def ref_ext(name):
        rec = labels.by_name.get(name)
        return (rec[3], rec[4]) if rec else None

    aliases = []

    def c_ext(name):
        if name in alias:
            return alias[name]
        a = ref_ext(name)
        if a is None:
            if not aliases:
                aliases.append(lib_aliases(program, labels))
            a = aliases[0].get(name)
        return a

    ref_roles = {}

    def base(r):
        return ref_roles.get(r)

    def ref_place(r, off):
        b = ref_roles.get(r)
        return (b[0], b[1] + off) if b else None

    c_pubs = {}                                         # role -> [(offset, (space, address))] of tagged publics

    def c_place(r, off):
        # a place in the C's own segment: through the tagged public it lies in (so the code compares the same
        # whatever order the data has), else the module's piece start plus the offset
        best = None
        for o, a in c_pubs.get(r, ()):
            if o <= off:
                best = (a[0], a[1] + off - o)
        return best or ref_place(r, off)

    ref = Side(ref_obj, ref_ext, ref_place, labels)
    sides = [(ref, pieces)]
    dref_obj = os.path.join(ASM_OBJ, *program.split('/'), module + '_d.obj')
    if os.path.exists(dref_obj):                        # the module's data file (WP8)
        sides.append((Side(dref_obj, ref_ext, ref_place, labels), read_asm_pieces(program, module + '_d')))
    # Turbo C++ puts each far global in a segment of its own (<MODULE><n>_FAR, class FAR_DATA, in the order of the
    # definitions); the emitter names the original's farNNN in address order. They pair in that order.
    ref_far = []
    for side, pcs in sides:
        for sg in far_segments(side.mod):
            ref_far.append((pcs.get(sg.name, (None, 0, 0))[:2], sg.name.upper()))
    ref_far.sort(key=lambda t: (str(t[0][0]), t[0][1]))
    sys.path.insert(0, os.path.join(ROOT, 'tools', 'build'))
    import build
    if module in build.dec_far_residue(program):        # the far data stays assembler: the C has none
        c = Side(obj_path, c_ext, c_place, labels)
    else:
        c = Side(obj_path, c_ext, c_place, labels, [n for _a, n in ref_far])
    data_segs = {}                                      # role -> (side, segment): the data of the original module
    for side, pcs in sides:
        for segname, (sp, start, size) in pcs.items():
            s = next((x for x in side.mod.segments[1:] if x.name == segname), None)
            if s is not None and (role(s) not in ref_roles or s.length):
                ref_roles[role(s)] = (sp, start)
        for r, rs in side.segs.items():
            if r == 'CODE':
                continue
            if r in data_segs and data_segs[r][1].length and rs.length:
                raise DiffError('%s: %s in both %s.obj and %s_d.obj' % (program, r, module, module))
            if r not in data_segs or rs.length:
                data_segs[r] = (side, rs)
    for s in c.mod.segments[1:]:
        lst = c_pubs.setdefault(role(s), [])
        for off, nm in s.publics:
            if nm in alias:
                lst.append((off, alias[nm]))
        lst.sort()

    # code
    for r, rs in ref.segs.items():
        if r != 'CODE':
            continue
        sp, start = ref_roles.get(r, (None, None))
        cseg = c.segs.get(r)
        ftags = [(labels.addr(at), line, name) for at, line, name, func, defn in tags if func and defn]
        ftags = [(a, line, name) for a, line, name in ftags if a[0] == sp and start <= a[1] < start + rs.length]
        if not ftags:
            rep.problems.append('no tagged function in the module\'s code')
            continue
        ref_starts = [a[1] - start for a, _l, _n in ftags]
        if ref_starts[0] != 0:
            rep.problems.append('the first tagged function is at +%x, not at the module\'s start' % ref_starts[0])
        pubs = {n: off for off, n in cseg.publics} if cseg else {}
        lin = sorted((line, off) for si, line, off in c.mod.linnums
                     if cseg is not None and c.mod.segments[si] is cseg)
        c_starts = []
        for _a, line, name in ftags:
            off = pubs.get(link_name(name))
            if off is None:
                off = next((o for ln, o in lin if ln > line), None)
            c_starts.append(off)
        ri = decode(ref, rs, 0, rs.length, base)
        rkeys, rf = keyed(ri, ref_starts)
        if cseg is None:
            rep.problems.append('the C object has no code segment')
            continue
        cs_ok = [s for s in c_starts if s is not None]
        ci = decode(c, cseg, 0, cseg.length, base)
        ckeys, cf = keyed(ci, [s if s is not None else 1 << 20 for s in c_starts])
        for n, (a, line, name) in enumerate(ftags):
            R = [i for i, f in enumerate(rf) if f == n]
            if c_starts[n] is None:
                rep.funcs.append(FuncResult(name, '%04x' % a[1] if sp == 'r' else '%s:%04x' % a, [ri[i] for i in R],
                                            None, []))
                continue
            C = [i for i, f in enumerate(cf) if f == n]
            sm = difflib.SequenceMatcher(None, [rkeys[i] for i in R], [ckeys[i] for i in C], autojunk=False)
            rep.funcs.append(FuncResult(name, _fmt(a, labels), [ri[i] for i in R], [ci[i] for i in C],
                                        sm.get_opcodes()))
        extra = [s for s in cs_ok if s is not None]
        if cseg.length and len(extra) < len(ftags):
            pass
    # data
    for r, (side, rs) in data_segs.items():
        cseg = c.segs.get(r)
        lines, ok = data_compare(r, rs, cseg, side, c, base, tags, labels, ref_roles)
        rep.data.append((r, lines, ok))
    for r, cs in c.segs.items():
        if r != 'CODE' and r not in data_segs and cs.length:
            rep.data.append((r, ['%s: %d bytes in the C, none in the original module' % (r, cs.length)], False))
    return rep


def _fmt(a, labels):
    sp, addr = a
    if sp != 'r':
        return '%s:%04x' % (sp, addr)
    return '%05x' % addr


def data_compare(r, rs, cseg, ref, c, base, tags, labels, ref_roles):
    lines = []
    if cseg is None:
        if not rs.length:
            return [], True
        return ['%s: %d bytes in the original module, none in the C' % (r, rs.length)], False
    ok = True
    head = '%s: %d bytes' % (r, rs.length)
    if cseg.length != rs.length:
        head += ', the C has %d' % cseg.length
        last = rs.length - 1
        if cseg.length == last and last & 1 and (getattr(cseg, 'align', 1) or 1) >= 2 and not rs.data[last] and \
                not any(rr == r and at <= last < at + 4 for rr, at in ref.fix):
            head += ' (the last byte is the gap the linker leaves before the next module: aligned to a word)'
        else:
            ok = False
    n = min(cseg.length, rs.length)
    rfix = {at: v for (rr, at), v in ref.fix.items() if rr == r}
    cfix = {at: v for (rr, at), v in c.fix.items() if rr == r}
    skip_r = set()
    fixdiff, raw_ptr = [], []
    for at in sorted(set(rfix) | set(cfix)):
        a = ref.target(rs, rfix[at][1], base) if at in rfix else None
        b = c.target(cseg, cfix[at][1], base) if at in cfix else None
        for q in range(max(rfix.get(at, (0,))[0], cfix.get(at, (0,))[0])):
            skip_r.add(at + q)
        if a != b:
            one = a if b is None else b if a is None else None
            raw = rs if a is None else cseg
            if one is not None and one[:3] == ('off', 'at', 'r') and labels.dgroup is not None and                     at + 2 <= raw.length and                     struct.unpack_from('<H', raw.data, at)[0] == one[3] - labels.dgroup * 16:
                raw_ptr.append(at)                      # a DGROUP offset the original has as plain bytes
                continue
            fixdiff.append((at, a, b))
    bad = [k for k in range(n) if k not in skip_r and rs.data[k] != cseg.data[k]
           and (rs.init[k] or cseg.init[k])]
    if bad or fixdiff:
        ok = False
    head += '; %d bytes differ, %d fixups differ' % (len(bad), len(fixdiff))
    if raw_ptr:
        head += ' (%d pointers the original has as plain words agree)' % len(raw_ptr)
    lines.append(head)
    runs = []
    for k in bad:
        if runs and k == runs[-1][1] + 1:
            runs[-1][1] = k
        else:
            runs.append([k, k])
    sp, start = ref_roles.get(r, (None, None))
    for a, b in runs[:12]:
        lines.append('  bytes +%04x-%04x: original %s, C %s' % (a, b, bytes(rs.data[a:b + 1]).hex(' '),
                                                             bytes(cseg.data[a:b + 1]).hex(' ')))
    for at, a, b in fixdiff[:12]:
        lines.append('  fixup +%04x: original %s, C %s' % (at, a, b))
    # where the tagged variables are
    pubs = {nm: off for off, nm in cseg.publics}
    for at, _line, name, func, defn in tags:
        if func or not defn:
            continue
        a = labels.addr(at)
        if start is None or a[0] != sp or not start <= a[1] < start + max(rs.length, 1):
            continue
        want = a[1] - start
        got = pubs.get(link_name(name))
        if got is None:
            lines.append('  %s: tagged +%04x, not public in the C (static?)' % (name, want))
        elif got != want:
            lines.append('  %s: at +%04x in the C, the original has it at +%04x' % (name, got, want))
            ok = False
    return lines, ok


def main(argv):
    if len(argv) < 4:
        print(__doc__)
        return 2
    only = argv[argv.index('--func') + 1] if '--func' in argv else None
    rep = compare(argv[0], argv[1], argv[2], argv[3])
    print('%s %s: %s' % (argv[0], argv[1], 'identical' if rep.identical else 'differs'))
    print(rep.text(listing='--listing' in argv, only=only))
    return 0 if rep.identical else 1


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
