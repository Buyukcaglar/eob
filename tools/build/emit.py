# SPDX-License-Identifier: GPL-3.0-or-later
"""Assembler source from the analysis database (docs/96-phase2.md WP1, WP2).

Usage: python -I tools/build/emit.py <program> [--out dir] [--obj dir] [--unsure const|offset] [--no-verify]

Writes one MASM-syntax source file per module of the program (UASM 2.57, OMF), a link map for tools/build/link.py
and a report, into derived/asm/<game>/<program>/ (or --out). The sources are generated: improve the database
(derived/re/<game>/<program>/hints.tsv, names.tsv) and generate again, never edit them.

Modules. The small-model programs follow Borland's C0: C0 itself with every segment its object declares (the empty
ones too, with their alignment: TLINK aligns empty segments, which is where the gap before _INIT_ comes from), the
game's code, one file per library module that tools/re/libmatch.py matched, and the game's DGROUP data and BSS. A
driver is one module.

What becomes a symbol (exit criterion Y2): every branch and call target, every relocated segment word, every far
pointer, every table entry and every word tools/re/offsets.py classifies as an offset whose base the emitter can
tell (the segment register's value at that instruction, the segment paired with it, the rule that classified it).
Inside a library module the original object's fixups decide instead of offsets.py: they are exact. An offset whose
base stays unknown is a number and is listed in the report. Unsure words stay numbers (--unsure offset makes them
symbols where a base is known).

Encodings: instructions are written as MASM text with an explicit segment on every memory operand (ASSUME NOTHING;
the assembler omits a prefix that equals the default). After writing, every module is assembled and each
instruction's bytes are compared with the original, symbolic fields masked (round trip). An instruction the
assembler encodes differently is written again with swapped register operands where that is the difference, else
as its original bytes with its symbolic fields still symbols (db/dw, the instruction as a comment).

Switches. PAD16 and PAD2 insert padding for the shiftable builds (WP7); TWIN16 puts 16 uninitialised bytes before a
driver's end, the label its init reports as its size (the timing twin, build.py --twin16). A release that differs
from the target in an instruction is a hints.tsv row 'variant<TAB>addr<TAB>switch<TAB>mnemonic<TAB>evidence': the
instruction is written as that mnemonic with the same operands under IFDEF switch, the original under ELSE (EOB1
GOG's crack, Y5; build.py --variant).

Objects. A hints.tsv row 'object<TAB>addr<TAB>length<TAB>type<TAB>evidence' (length in hex) makes length bytes one
datum, a record or an array of records of derived/dec/<game>/include/types.h (docs/97-phase3.md WP9): no label
inside it, and a reference into it is the object's label plus the distance (party+27, not d_f59b), so that a C
module can define it as one variable. tools/dec/fields.py --check holds the rows to the types and the code.
"""
import bisect, collections, copy, glob, hashlib, json, os, re, struct, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, '..', '..'))
sys.path.insert(0, os.path.join(ROOT, 'tools', 're'))
from capstone import x86_const as X  # noqa: E402
from image import Program  # noqa: E402
import cfg  # noqa: E402
import libmatch  # noqa: E402
import offsets as offsets_mod  # noqa: E402
import omf  # noqa: E402

UASM = os.path.join(ROOT, 'tools', 'external', 'uasm-2.57r', 'uasm64.exe')
NAMES_DIR = os.path.join(ROOT, 'derived', 're')
ASM_DIR = os.path.join(ROOT, 'derived', 'asm')
OBJ_DIR = os.path.join(ROOT, 'build', 'asm')

NOT_LIBDATA = ('BSS', 'INITDATA', 'EXITDATA')     # library segment classes lib_data_pieces leaves alone
SEGREG = {X.X86_REG_ES: 'es', X.X86_REG_CS: 'cs', X.X86_REG_SS: 'ss', X.X86_REG_DS: 'ds'}
PREFIX_SEG = {0x26: 'es', 0x2E: 'cs', 0x36: 'ss', 0x3E: 'ds'}
PREFIXES = {0x26, 0x2E, 0x36, 0x3E, 0xF0, 0xF2, 0xF3}
REGNAME = {}
for _n in ('al', 'ah', 'bl', 'bh', 'cl', 'ch', 'dl', 'dh', 'ax', 'bx', 'cx', 'dx', 'si', 'di', 'bp', 'sp', 'es', 'cs',
           'ss', 'ds'):
    REGNAME[getattr(X, 'X86_REG_' + _n.upper())] = _n
STRING_OPS = {'movsb', 'movsw', 'cmpsb', 'cmpsw', 'stosb', 'stosw', 'lodsb', 'lodsw', 'scasb', 'scasw', 'insb', 'insw',
              'outsb', 'outsw'}
OWN = 'own'                                   # frame of an overlay's own code segment (check_frame)
RENAME = {'cdq': 'cwd', 'cwde': 'cbw', 'lcall': 'call', 'ljmp': 'jmp', 'xlatb': 'xlat', 'int3': 'int 3',
          'pushal': 'pusha', 'popal': 'popa', 'pushfd': 'pushf', 'popfd': 'popf'}
SIZE = {1: 'byte', 2: 'word', 4: 'dword', 6: 'fword', 8: 'qword', 10: 'tbyte'}
OPS186 = {0x60, 0x61, 0x62, 0x68, 0x69, 0x6A, 0x6B, 0x6C, 0x6D, 0x6E, 0x6F, 0xC0, 0xC1, 0xC8, 0xC9}
REL8 = set(range(0x70, 0x80)) | {0xE0, 0xE1, 0xE2, 0xE3, 0xEB}
REL16 = {0xE8, 0xE9}
COMBINE = {0: 'PRIVATE', 2: 'PUBLIC', 4: 'PUBLIC', 5: 'STACK', 6: 'COMMON', 7: 'PUBLIC'}
ALIGN = {1: 'BYTE', 2: 'WORD', 16: 'PARA', 256: 'PAGE'}
RESERVED = set('''
ah al ax bh bl bp bx ch cl cx dh di dl ds dx es si sp ss cs fs gs eax ebx ecx edx esi edi ebp esp
byte word dword fword qword tbyte ptr offset seg near far short type length size this high low and or not xor shl
shr mod eq ne lt le gt ge segment ends group assume proc endp public extrn extern label end equ org even align db dw
dd dq dt name title page include comment if else endif macro endm local rept irp irpc exitm purge struc struct record
st flat c pascal basic fortran syscall stdcall option invoke proto
'''.split())


def hexn(v):
    s = '%X' % v
    if not s[0].isdigit():
        s = '0' + s
    return s + 'h'


def num(v):
    return hexn(v) if v > 9 else str(v)


def align_up(v, a):
    return (v + a - 1) // a * a


class EmitError(Exception):
    pass


class Contrib:
    """A piece of the image that one module contributes to one segment."""
    def __init__(self, module, seg, cls, space, start, end, kind, align=1, combine=2, group=None):
        self.module, self.seg, self.cls, self.space = module, seg, cls, space
        self.start, self.end, self.kind = start, end, kind
        self.align, self.combine, self.group = align, combine, group
        self.frame = None                       # frame of offsets to its labels: its group's or its segment's
        self.uninit = kind == 'bss'             # bytes past the end of the file (BSS, stack)
        self.file_end = None                    # a code or data piece whose tail lies past the end of the file

    def __repr__(self):
        return 'Contrib(%s %s %s:%05x-%05x)' % (self.module, self.seg, self.space, self.start or 0, self.end or 0)


class Emitter:
    def __init__(self, path, unsure='const'):
        self.path = path
        self.p = p = Program(path)
        self.sha1 = hashlib.sha1(p.data).hexdigest()
        self.a = cfg.analyse(p, hints=self._hints())
        self.o = offsets_mod.Offsets(path, self.a)
        self.fl = self.o.fl
        self.unsure = unsure
        self.lib = sorted(self.a.lib, key=lambda h: (h.space, h.off))
        self.report = collections.Counter()
        self.notes = []
        self.cross_frames = set()               # (address, frame): DGROUP targets through a code frame (cross_frame)
        self._twins()
        self.names = self._load_names()
        self.alt = {}                           # (space, off) -> rendering: 'swap' or 'raw'
        self.variants = collections.defaultdict(list)   # (space, off) -> [(switch, mnemonic, evidence)] (Y5)
        self.comments = collections.defaultdict(list)   # (space, off) -> comment lines written before it (WP14)
        self.equs = {}                                  # (space, off) -> (name, value): an immediate by name (WP14)
        self.pinned = {}                                # (space, addr) -> contribution of the library public there
        self.obj_publics = {}                           # library module -> the publics of its object
        self.pub_sites = collections.defaultdict(list)  # id(contribution) -> [(addr, public)] of a library module
        self.lib_aliases = collections.defaultdict(list)  # id(contribution) -> [(addr, public)] beside another's
        self.own_targets = {}                           # (library module, space, addr) -> the segment of its own
                                                        # that its object's fixup names there (own_label)
        self.typed = {}                                 # (space, addr) -> length of an object (WP9)
        for h in self.a.hints or ():
            if h[0] == 'variant' and len(h) >= 4:   # variant<TAB>addr<TAB>switch<TAB>mnemonic<TAB>evidence
                key = self.addr(h[1])
                if key is not None:
                    self.variants[key].append((h[2], h[3], h[4] if len(h) > 4 else ''))
            if h[0] == 'comment' and len(h) >= 3:   # comment<TAB>addr<TAB>text
                key = self.addr(h[1])
                if key is not None:
                    self.comments[key].append(h[2])
            if h[0] == 'equ' and len(h) >= 4:       # equ<TAB>addr<TAB>NAME<TAB>value<TAB>evidence
                key = self.addr(h[1])
                if key is not None:
                    self.equs[key] = (h[2], int(h[3][:-1], 16) if h[3].lower().endswith('h') else int(h[3], 0))
            if h[0] == 'object' and len(h) >= 3:    # object<TAB>addr<TAB>length<TAB>type<TAB>evidence
                key = self.addr(h[1])
                if key is not None:
                    self.typed[key] = int(h[2], 16)

    # -- database ----------------------------------------------------------------------------------------------
    def _hints(self):
        """hints.tsv rows of this program (cfg.analyse finds them by SHA-1 too; read here to know the directory)."""
        self.game_dir = None
        for path in sorted(glob.glob(os.path.join(NAMES_DIR, '*', '*', 'hints.tsv'))):
            rows = cfg.load_hints(path)
            if ['sha1', self.sha1] in rows:
                self.game_dir = os.path.relpath(os.path.dirname(path), NAMES_DIR).replace(os.sep, '/')
                return rows
        return None

    def _load_names(self):
        out = {}
        for path in sorted(glob.glob(os.path.join(NAMES_DIR, '*', '*', 'names.tsv'))):
            rows = cfg.load_hints(path)
            if ['sha1', self.sha1] not in rows:
                continue
            if self.game_dir is None:
                self.game_dir = os.path.relpath(os.path.dirname(path), NAMES_DIR).replace(os.sep, '/')
            for r in rows:
                if r[0] in ('func', 'data') and len(r) >= 3:
                    key = self.addr(r[1])
                    if key is not None:
                        out.setdefault(key, r[2])
        if self.game_dir is None:
            work = os.path.basename(os.path.dirname(os.path.abspath(self.path))).lower()
            game = work.split('-')[0] if work.startswith('eob') else 'other'
            self.game_dir = '%s/%s' % (game, os.path.splitext(os.path.basename(self.path))[0].lower())
        return out

    def addr(self, s):
        """(space, offset) of an address written as in hints.tsv: ssss:oooo, oSSSS:oooo, DGROUP:oooo."""
        a, b = s.split(':')
        if a == 'DGROUP':
            return ('r', self.p.dgroup * 16 + int(b, 16)) if self.p.dgroup is not None else None
        if a.startswith('o'):
            return (a, int(b, 16))
        return ('r', int(a, 16) * 16 + int(b, 16))

    # -- layout ------------------------------------------------------------------------------------------------
    def layout(self):
        self.overlay_segs = {}                  # overlay space -> its code segment name
        self.stub_segs = {}                     # stub segment name -> overlay space
        if self.p.kind == 'exe':
            self.layout_small()
        elif self.p.kind == 'driver':
            self.layout_driver()
        elif self.p.kind == 'fbov':
            self.layout_large()
        else:
            raise EmitError('layout for %s programs: not yet' % self.p.kind)
        self.place()

    def _c0(self):
        for h in self.lib:
            if h.mod.name.upper().startswith('C0'):
                return h
        return None

    def _c0_facts(self, h):
        """Group frames and segment starts (linear) as C0's fixups found them in the image."""
        img, mod = self.p.image, h.mod
        gframe, segoff = {}, {}
        for l in h.seg.links:
            if l.loc == 2 and l.target[0] == 1:
                gframe[mod.groups[l.target[1]]] = struct.unpack_from('<H', img, h.off + l.at)[0]
        gframe.setdefault('DGROUP', self.p.dgroup)
        for l in h.seg.links:
            if l.loc == 1 and l.segrel and l.frame[0] == 1 and l.target[0] == 0:
                g = mod.groups[l.frame[1]]
                if g in gframe:
                    pre = struct.unpack_from('<H', h.seg.data, l.at)[0]      # the label's offset in its segment
                    v = (struct.unpack_from('<H', img, h.off + l.at)[0] - l.disp - pre) & 0xFFFF
                    segoff.setdefault(mod.segments[l.target[1]].name, gframe[g] * 16 + v)
        return gframe, segoff

    def layout_small(self):
        """Small model (EOB1 START.EXE, EOB2 SETUP.EXE)."""
        p = self.p
        h = self.c0 = self._c0()
        if h is None:
            raise EmitError('no C0 found')
        mod = h.mod
        gframe, segoff = self._c0_facts(h)
        self.orig_gframe = gframe
        segs = mod.segments[1:]
        self.segdefs = collections.OrderedDict((s.name, (s.cls, s.combine)) for s in segs)
        self.groups = collections.OrderedDict()
        for gi in range(1, len(mod.groups)):
            members = sorted(mod.members[gi])
            self.groups[mod.groups[gi]] = [mod.segments[si].name for si in members]
        group_of = {s: g for g, ms in self.groups.items() for s in ms}
        dg = p.dgroup * 16
        img = p.image
        # _TEXT: C0, the game's code and the library modules up to the first byte of fill before the next segment
        nxt = min(v for k, v in segoff.items() if v > p.cs * 16)
        text_hi = nxt
        while text_hi > p.cs * 16 and img[text_hi - 1] == 0 and nxt - text_hi < 15 \
                and self.a.cls['r'][text_hi - 1] not in (cfg.INSN, cfg.BODY, cfg.LIB):
            text_hi -= 1
        cs_list = []
        for name, a, b, kind, al in self._split_code('r', p.cs * 16, text_hi):
            cs_list.append(Contrib(name, '_TEXT', 'CODE', 'r', a, b, kind, al))
        cs_list[0].align = segs[0].align
        self.contribs = list(cs_list)
        # C0's other segments, empty unless the image says otherwise
        c0name = cs_list[0].module
        c0data = next(s.length for s in segs if s.name == '_DATA')
        for s in segs[1:]:
            c = Contrib(c0name, s.name, s.cls, 'r', None, None, 'empty', s.align, s.combine, group_of.get(s.name))
            if s.name == '_DATA':
                c.start, c.end, c.kind = dg, dg + c0data, 'data'
            elif s.name == '_STACK':
                c.start, c.end, c.kind, c.uninit = p.ss * 16, p.ss * 16 + p.sp, 'bss', True
            self.contribs.append(c)
        # startup and exit tables: the library modules' records in link order, else one module
        for seg, end in (('_INIT_', '_INITEND_'), ('_EXIT_', '_EXITEND_')):
            if seg not in segoff or end not in segoff or segoff[end] == segoff[seg]:
                continue
            lo, hi = segoff[seg], segoff[end]
            parts = [(h2, next(s for s in h2.mod.segments[1:] if s.name == seg)) for h2 in self.lib
                     if h2 is not h and any(s.name == seg and s.length for s in h2.mod.segments[1:])]
            pos = lo
            plan = []
            for h2, s in parts:
                pos = align_up(pos, s.align)
                plan.append((self._libname(h2), pos, pos + s.length, s.align))
                pos += s.length
            if pos != hi or not parts:
                plan = [('startup', lo, hi, 1)]
                self.notes.append('%s: records not matched to library modules' % seg)
            for name, a, b, al in plan:
                self.contribs.append(Contrib(name, seg, self.segdefs[seg][0], 'r', a, b, 'table', al,
                                             group=group_of.get(seg)))
        # the rest of DGROUP: the game's data up to the next segment C0 knows, and the BSS
        names = [s.name for s in segs]
        later = [segoff[n] for n in names[names.index('_DATA') + 1:] if n in segoff]
        data_hi = min(later) if later else len(img)
        bss_lo = segoff.get('_BSS', len(img))
        bss_hi = segoff.get('_BSSEND', p.ss * 16)
        if dg + c0data < data_hi:
            self.contribs.append(Contrib('dgroup', '_DATA', 'DATA', 'r', dg + c0data, data_hi, 'data',
                                         group=group_of.get('_DATA')))
        if bss_lo < bss_hi:
            self.contribs.append(Contrib('dgroup', '_BSS', 'BSS', 'r', bss_lo, bss_hi, 'bss',
                                         group=group_of.get('_BSS')))
        if bss_lo < len(img):
            raise EmitError('BSS starts at %05x, before the end of the file %05x' % (bss_lo, len(img)))
        # what lies past the end of the file was never written: TLINK stops at the last byte an object set
        for c in self.contribs:
            if c.start is not None and c.end > len(img) and not c.uninit:
                if c.start >= len(img):
                    c.uninit = True
                else:
                    c.file_end = len(img)
        # link order: C0, the game's modules, the game's data, the library; code after the first library module
        # is a library module libmatch did not find, linked in its place
        rest = [c for c in cs_list if c.module != c0name]
        k = next((i for i, c in enumerate(rest) if c.kind == 'lib'), len(rest))
        self.objects = [c0name] + [c.module for c in rest[:k]] + ['dgroup'] + [c.module for c in rest[k:]]
        if any(c.module == 'startup' for c in self.contribs):
            self.objects.append('startup')
        self.seg_order = list(self.segdefs)
        self.frames = {'_TEXT': p.cs, '_STACK': p.ss}

    def layout_driver(self):
        """A graphics driver: one segment at frame 0 (the slot table at offset 3 holds far pointers into it), its
        uninitialised tail as long as MINALLOC says, to the paragraph."""
        p = self.p
        self.c0 = None
        c = Contrib('driver', '_TEXT', 'CODE', 'r', 0, len(p.image) + p.minalloc * 16, 'code')
        c.file_end = len(p.image)
        self.contribs = [c]
        self.segdefs = collections.OrderedDict([('_TEXT', ('CODE', 2))])
        self.groups = collections.OrderedDict()
        self.orig_gframe = {}
        self.objects = ['driver']
        self.seg_order = ['_TEXT']
        self.frames = {'_TEXT': 0}

    def layout_large(self):
        """Large model with VROOMM overlays (EOB1 INTRO.EXE and EOB.EXE, EOB2 START.EXE, EOB3 CHGEN.EXE).

        The FBOV segment table lists every segment of the link in TLINK's order with its place, so the layout is
        read from it: segments by class in first-seen order, C0's and the overlay manager's by name, the game's code
        and far data segments in between, TLINK's c_common (communal variables) after _BSS. A group's later members
        are listed at the group's frame plus their distance from its first member (TLINK computes them so); their
        real place follows from that first member's. The overlay stubs and _EXEINFO_ (the segment table itself, the
        output file's name and the link date) are written by the linker."""
        p = self.p
        h = self.c0 = self._c0()
        if h is None:
            raise EmitError('no C0 found')
        n = len(p.segments)
        raw = [struct.unpack_from('<4H', p.data, p.segtab_fileoff + 8 * i) for i in range(n)]
        start = [s * 16 + mn for s, _mx, _fl, mn in raw]
        first_of = {}
        for i in range(n):
            if raw[i][2] == 4:
                j = i
                while j > 0 and raw[j][2] == 4:
                    j -= 1
                first_of[i] = j
                start[i] = start[j] + start[i] - raw[j][0] * 16
        for i in range(n):
            if raw[i][2] == 0 and i + 1 < n and raw[i + 1][2] == 4:
                first_of[i] = i
        end = []
        for i in range(n):
            s, mx, fl, mn = raw[i]
            if i in first_of:
                j = first_of[i]
                end.append(start[i + 1] if first_of.get(i + 1) == j else raw[j][0] * 16 + raw[j][1])
            else:
                end.append(s * 16 + mx)
        c0segs = {s.name: s for s in h.mod.segments[1:]}
        classes = []
        for s in h.mod.segments[1:]:
            if s.cls not in classes:
                classes.append(s.cls)
        stubs = [i for i in range(n) if raw[i][2] & 2]
        if not stubs:
            raise EmitError('no overlay stubs in the segment table')
        one_stub = stubs[0] - 1
        exe_lin = p.segtab_fileoff - p.hdr
        exeinfo = max((i for i in range(n) if start[i] == exe_lin), default=None)     # after the empty ones
        if exeinfo is None or raw[exeinfo - 5][2] != 0 or any(raw[k][2] != 4 for k in range(exeinfo - 4, exeinfo + 1)):
            raise EmitError('the segment table at %05x is not where _EXEINFO_ is expected' % exe_lin)
        ovrtext = {i for i in range(n) if raw[i][2] == 1 and any(
            hh.seg.name == '_OVRTEXT_' and start[i] <= hh.off < end[i] for hh in self.lib if hh.space == 'r')}
        if len(ovrtext) != 1:
            raise EmitError('_OVRTEXT_ not found')
        ovrtext = ovrtext.pop()
        ncode = 0
        while raw[ncode][2] == 1:
            ncode += 1
        names = {0: ('_TEXT', 'CODE'), ovrtext: ('_OVRTEXT_', 'CODE')}
        # a game module's code segment has the name a Borland compiler gives it, its file's in upper case and _TEXT
        # (seg27.c: SEG27_TEXT), so that a module compiled from derived/dec/ links in the assembler's place
        for i in range(1, ncode):
            names.setdefault(i, ('SEG%02d_TEXT' % i, 'CODE'))
        # far data: _FARDATA, the game's far segments, _FARBSS (BC++: the last empty one), the game's far BSS
        far = list(range(ncode, exeinfo - 6))
        if not far or end[far[0]] != start[far[0]]:
            raise EmitError('_FARDATA not found at entry %d' % ncode)
        names[far[0]] = ('_FARDATA', 'FAR_DATA')
        fbss = None
        if '_FARBSS' in c0segs:
            fbss = max((i for i in far[1:] if start[i] == end[i]), default=None)
            if fbss is None:
                raise EmitError('_FARBSS not found')
            names[fbss] = ('_FARBSS', 'FAR_BSS')
        for i in far[1:]:
            if i != fbss:
                names[i] = ('far%03d' % i, 'FAR_BSS' if fbss is not None and i > fbss else 'FAR_DATA')
        for k, nm in enumerate(('_OVERLAY_', '_OVRDATA_', '_STUB_', '_EXTSEG_', '_EMSSEG_', '_VDISKSEG_', '_EXEINFO_')):
            names[exeinfo - 6 + k] = (nm, 'OVRINFO')
        # C0's segments of the classes after OVRINFO, in class order: before the stubs, after them
        order = [s for c in classes for s in h.mod.segments[1:] if s.cls == c]
        ci = classes.index
        before = [s for s in order if ci('OVRINFO') < ci(s.cls) < ci('STUBSEG')]
        after = [s for s in order if ci(s.cls) > ci('STUBSEG')]
        if one_stub - exeinfo - 1 != len(before):
            raise EmitError('%d segments between _EXEINFO_ and _1STUB_, C0 has %d'
                            % (one_stub - exeinfo - 1, len(before)))
        for k, s in enumerate(before):
            names[exeinfo + 1 + k] = (s.name, s.cls)
        names[one_stub] = ('_1STUB_', 'STUBSEG')
        ovls = sorted(p.overlays.values(), key=lambda o: o.code_off)
        by_stub = {o.segment.index: o for o in ovls}
        for k, i in enumerate(stubs):
            o = by_stub[i]
            names[i] = ('ovl%02d_STUB' % (k + 1), 'STUBSEG')
            self.overlay_segs[o.space] = 'OVL%02d_TEXT' % (k + 1)
            self.stub_segs['ovl%02d_STUB' % (k + 1)] = o.space
        # DGROUP: C0's segments in class order, the game's own at the end of their class: DATA (an assembler
        # module's data, EOB1 and EOB2), else BSS (TLINK's c_common), whichever leaves the BSS all zeros
        dg = list(range(stubs[-1] + 1, n))
        tail = [s for s in after if s.name != '_STACK']
        extra = len(dg) - 1 - len(tail)
        if extra < 0:
            raise EmitError('%d segments after the stubs, C0 has %d' % (len(dg), len(tail) + 1))
        bss_cls = ('BSS', 'BSSEND', 'ENDBSS')

        def fits(t, cls):
            for i, s in zip(dg, t):
                c = cls if s is None else s.cls
                if c in bss_cls and any(p.image[start[i]:end[i]]):
                    return False
                if s is not None and s.name.endswith('END') and start[i] != end[i]:
                    return False
            return True
        choice = None
        for cls in (('DATA', 'BSS') if extra else (None,)):
            if cls is not None and not any(s.cls == cls for s in tail):
                continue
            k = max(i for i, s in enumerate(tail) if s.cls == cls) + 1 if cls else len(tail)
            t = tail[:k] + [None] * extra + tail[k:]
            if choice is None or fits(t, cls):
                choice = (t, cls)
                if fits(t, cls):
                    break
        tail, xcls = choice
        for i, s in zip(dg, tail):
            if s is not None:
                names[i] = (s.name, s.cls)
            else:
                names[i] = ('c_common' if xcls == 'BSS' and extra == 1 else 'dseg%03d' % i, xcls)
        names[n - 1] = ('_STACK', 'STACK')
        if set(names) != set(range(n)):
            raise EmitError('segment table entries without a name: %s' % sorted(set(range(n)) - set(names)))
        self.segtab_names = [names[i][0] for i in range(n)]
        self.seg_range = {names[i][0]: (start[i], end[i]) for i in range(n)}
        # segment definitions and groups: C0's, the overlay manager's, the game's
        self.segdefs = collections.OrderedDict()
        for i in range(n):
            nm, cls = names[i]
            self.segdefs[nm] = (cls, c0segs[nm].combine if nm in c0segs else 2)
        for o in ovls:
            self.segdefs[self.overlay_segs[o.space]] = ('CODE', 2)
        self.groups = collections.OrderedDict()
        for gi in range(1, len(h.mod.groups)):
            self.groups[h.mod.groups[gi]] = [h.mod.segments[si].name for si in sorted(h.mod.members[gi])]
        self.groups['_OVRGROUP_'] = ['_OVRDATA_', '_STUB_', '_EXTSEG_', '_EMSSEG_', '_VDISKSEG_', '_EXEINFO_']
        for i in dg[:-1]:
            if names[i][0] not in c0segs:
                self.groups['DGROUP'].append(names[i][0])
        group_of = {s: g for g, ms in self.groups.items() for s in ms}
        rng = self.seg_range
        img = p.image
        # code: _TEXT (C0, the game's code linked with it, the library), the game's segments, _OVRTEXT_
        cs_list = [Contrib(nm, '_TEXT', 'CODE', 'r', a, b, kind, al)
                   for nm, a, b, kind, al in self._split_code('r', *rng['_TEXT'])]
        cs_list[0].align = c0segs['_TEXT'].align
        c0name = cs_list[0].module
        self.contribs = list(cs_list)
        game = []
        for i in range(1, ncode):
            if i != ovrtext:
                nm = names[i][0]
                game.append(Contrib(nm[:-5].lower(), nm, 'CODE', 'r', rng[nm][0], rng[nm][1], 'code'))
        ovr_list = [Contrib(nm, '_OVRTEXT_', 'CODE', 'r', a, b, kind, al)
                    for nm, a, b, kind, al in self._split_code('r', *rng['_OVRTEXT_'], prefix='ovrcode')]
        self.contribs += game + ovr_list
        # C0's other segments: empty unless the image says otherwise
        for s in h.mod.segments[1:]:
            if s.name == '_TEXT':
                continue
            c = Contrib(c0name, s.name, s.cls, 'r', None, None, 'empty', s.align, s.combine, group_of.get(s.name))
            if s.name == '_DATA':
                c.start, c.end, c.kind = rng['_DATA'][0], rng['_DATA'][0] + s.length, 'data'
            elif s.name == '_STACK':
                c.start, c.end, c.kind, c.uninit = rng['_STACK'][0], rng['_STACK'][1], 'bss', True
            elif s.length:
                raise EmitError('C0 segment %s: %d bytes, not expected' % (s.name, s.length))
            self.contribs.append(c)
        # far data, the overlay manager's data (whole segments), the game's DGROUP data and BSS
        for i in far:
            nm, cls = names[i]
            a, b = rng[nm]
            if a < b:
                self.contribs.append(Contrib('fardata', nm, cls, 'r', a, b, 'bss' if cls == 'FAR_BSS' else 'data',
                                             16 if i != far[0] else 1))
        for nm in ('_OVRDATA_', '_STUB_', '_EXTSEG_', '_EMSSEG_', '_VDISKSEG_'):
            a, b = rng[nm]
            c = Contrib('ovrdata', nm, 'OVRINFO', 'r', a, b, 'data' if a < b else 'empty', 16, group='_OVRGROUP_')
            self.contribs.append(c)
        a, b = rng['_EXEINFO_']
        # TLINK's symbols in it (__SEGTABLE__ ...) belong to the segment, not to _OVRGROUP_
        self.contribs.append(Contrib('@exeinfo', '_EXEINFO_', 'OVRINFO', 'r', a, b, 'gen', 16))
        for nm, sp in self.stub_segs.items():
            a, b = rng[nm]
            self.contribs.append(Contrib('@stub', nm, 'STUBSEG', 'r', a, b, 'gen', 16))
        libs = self._lib_order(cs_list, ovr_list)
        for seg, endseg in (('_INIT_', '_INITEND_'), ('_EXIT_', '_EXITEND_')):
            if seg in rng and rng[seg][0] < rng[seg][1]:
                self._records(seg, rng[seg][0], rng[seg][1], libs, group_of.get(seg))
        dsegs = [names[i][0] for i in dg[:-1]]
        for nm in dsegs:
            a, b = rng[nm]
            if nm == '_DATA':
                a += c0segs['_DATA'].length
            if a >= b or nm in ('_INIT_', '_INITEND_', '_EXIT_', '_EXITEND_'):
                continue
            cls = self.segdefs[nm][0]
            kind = 'bss' if cls in ('BSS', 'BSSEND', 'ENDBSS') else 'data'
            if nm in ('_BSSEND',):
                raise EmitError('%s holds %d bytes' % (nm, b - a))
            self.contribs.append(Contrib('dgroup', nm, cls, 'r', a, b, kind, group=group_of.get(nm)))
        # the overlays: one module each, in their own address space
        for o in ovls:
            nm = self.overlay_segs[o.space]
            self.contribs.append(Contrib(nm[:-5].lower(), nm, 'CODE', o.space, 0, len(o.code), 'code'))
        for c in self.contribs:
            if c.space == 'r' and c.end is not None and c.end > len(img):
                raise EmitError('%s %s ends at %05x, past the load image' % (c.module, c.seg, c.end))
            # the whole image is in the file: BSS that is not all zeros there is written as data
            if c.uninit and c.end is not None and any(img[c.start:c.end]):
                c.uninit = False
                self.notes.append('%s %s: BSS with bytes in the file, written as data' % (c.module, c.seg))
        rest = [c.module for c in cs_list[1:]]
        k = next((i for i, c in enumerate(cs_list[1:]) if c.kind == 'lib'), len(rest))
        self.objects = [c0name] + rest[:k] + [c.module for c in game] + \
            [self.overlay_segs[o.space][:-5].lower() for o in ovls] + ['fardata', 'dgroup', 'ovrdata']
        self.objects += [m for m in libs if m not in self.objects]
        self.objects += [m for m in ('startup',) if any(c.module == m for c in self.contribs)]
        self.objects += ['@exeinfo', '@stub']
        self.seg_order = [names[i][0] for i in range(n)] + [self.overlay_segs[o.space] for o in ovls]
        self.frames = {'_TEXT': p.cs, '_STACK': p.ss}
        self.orig_gframe = {'DGROUP': p.dgroup}
        self.ovls = ovls
        self.exeinfo_trailer = p.data[p.segtab_fileoff + 8 * n:p.segtab_fileoff + 8 * n + 16]

    def _lib_order(self, cs_list, ovr_list):
        """Modules of the libraries in link order: _TEXT's in address order, the overlay manager's modules whose
        code is in _OVRTEXT_ only before the first overlay module in _TEXT (OVRHALT: OVERLAY.LIB's order), the
        pieces of _OVRTEXT_ no library module explains among them."""
        text = [c.module for c in cs_list[1:]]
        k = next((i for i, c in enumerate(cs_list[1:]) if c.kind == 'lib'), len(text))
        text = text[k:]
        ovr = [c.module for c in ovr_list]
        at = next((i for i, m in enumerate(text) if m.startswith('lib_ovr')), len(text))
        return text[:at] + [m for m in ovr if m not in text] + text[at:]

    def _records(self, seg, lo, hi, libs, group):
        """Startup or exit records lo..hi: the library modules' in link order, else one module."""
        h0 = self.c0
        byname = {self._libname(h): h for h in self.lib}
        parts = []
        for m in libs:
            h = byname.get(m)
            if h is None or h is h0:
                continue
            s = next((s for s in h.mod.segments[1:] if s.name == seg and s.length), None)
            if s is not None:
                parts.append((m, s))
        pos, plan = lo, []
        for m, s in parts:
            pos = align_up(pos, s.align)
            plan.append((m, pos, pos + s.length, s.align))
            pos += s.length
        if pos != hi or not parts:
            plan = [('startup', lo, hi, 1)]
            self.notes.append('%s: records not matched to library modules' % seg)
        for m, a, b, al in plan:
            self.contribs.append(Contrib(m, seg, self.segdefs[seg][0], 'r', a, b, 'table', al, group=group))

    def _twins(self):
        """libmatch takes the first by name of library modules with the same code (BC++ 3.1's CL.LIB has STPCPY,
        public _stpcpy, and _STPCPY, public __stpcpy, byte for byte): TLINK took the one whose publics the other
        matched modules name."""
        wanted = {e for h in self.lib for e in h.mod.externs[1:]}
        libs = {}
        for i, h in enumerate(self.lib):
            if not h.lib.endswith('.LIB') or {n for _s, _o, n in h.mod.publics} & wanted:
                continue
            if h.lib not in libs:
                libs[h.lib] = [m for path in libmatch.default_libs(self.p, libmatch.guess_compiler(self.p))
                               if os.path.basename(path).upper() == h.lib and os.path.exists(path)
                               for m in omf.read(path)]
            ext = sorted(h.mod.externs[1:])
            for m in libs[h.lib]:
                seg = next((sg for sg in m.segments[1:] if sg.name == h.seg.name and sg.is_code), None)
                if m is h.mod or seg is None or seg.length != h.seg.length or seg.data[:seg.length] != \
                        h.seg.data[:h.seg.length] or sorted(m.externs[1:]) != ext:
                    continue
                if {n for _s, _o, n in m.publics} & wanted:
                    self.notes.append('library module %s in place of %s: same code, and its publics are named' % (
                        m.name, h.mod.name))
                    self.lib[i] = libmatch.Hit(h.lib, m, seg, h.space, h.off)
                    break

    def _libname(self, h):
        nm = re.sub(r'[^a-z0-9_]', '_', h.mod.name.split('.')[0].lower())
        return 'c0' if nm.startswith('c0') else 'lib_' + nm

    def _split_code(self, space, lo, hi, prefix='code'):
        """[(module, start, end, kind, align)] for a code range: each matched library module one module, the code
        between them game modules. Zero fill that the next library module's alignment explains belongs to no one."""
        hits = sorted((h.off, h.end, h) for h in self.lib if h.space == space and lo <= h.off < hi)
        img = self.p.space_bytes(space)
        out, pos, n = [], lo, 0
        for a, b, h in hits:
            al = h.seg.align or 1
            if a > pos and not (align_up(pos, al) == a and not any(img[pos:a])):
                n += 1
                out.append(('%s%d' % (prefix, n) if n > 1 else prefix, pos, a, 'code', 1))
            out.append((self._libname(h), a, min(b, hi), 'lib', al))
            pos = max(pos, min(b, hi))
        if pos < hi:
            n += 1
            out.append(('%s%d' % (prefix, n) if n > 1 else prefix, pos, hi, 'code', 1))
        seen = collections.Counter()
        res = []
        for nm, a, b, k, al in out:
            seen[nm] += 1
            res.append((nm if seen[nm] == 1 else '%s_%d' % (nm, seen[nm]), a, b, k, al))
        return res

    def place(self):
        """Simulate the linker in link order: each contribution's alignment (its own when that lands where the
        image has it, else the smallest that does), the empty segments' positions, and the frames."""
        by = collections.defaultdict(list)
        for c in self.contribs:
            by[(c.seg, c.module)].append(c)
        pos = collections.defaultdict(int)                  # per address space (an overlay's starts at 0)
        first = {}
        self.seg_first = {}                                 # segment -> (link position, alignment) of its first piece
        ovl_seg = set(self.overlay_segs.values())
        for seg in self.seg_order:
            for m in self.objects:
                for c in by.get((seg, m), ()):
                    sp = c.space
                    if c.start is None:
                        pos[sp] = align_up(pos[sp], c.align)
                        c.start = c.end = pos[sp]
                    else:
                        for al in [c.align, 1, 2, 16, 256]:
                            if align_up(pos[sp], al) == c.start:
                                c.align = al
                                break
                        else:
                            raise EmitError('%s %s at %05x cannot follow %05x' % (c.module, seg, c.start, pos[sp]))
                        pos[sp] = c.end
                    first.setdefault(seg, c.start)
                    self.seg_first.setdefault(seg, (self.objects.index(m), c.align))
        self.size = pos['r']
        self.seg_start = first
        gframe = {g: min(first[s] for s in ms if s in first) >> 4 for g, ms in self.groups.items()}
        for g, f in gframe.items():
            if g in self.orig_gframe and self.orig_gframe[g] != f:
                raise EmitError('group %s at frame %04x, the image has %04x' % (g, f, self.orig_gframe[g]))
        self.gframe = gframe
        for seg, st in first.items():
            if seg in ovl_seg:
                continue
            f = self.frames.setdefault(seg, st >> 4)
            if f != st >> 4:
                raise EmitError('segment %s at %05x, the image has frame %04x' % (seg, st, f))
        for c in self.contribs:
            c.frame = None if c.space != 'r' else gframe[c.group] if c.group else self.frames[c.seg]
        self.contribs.sort(key=lambda c: (c.space != 'r', c.space, c.start, c.end, self.objects.index(c.module)))
        self.modules = collections.OrderedDict((m, [c for c in self.contribs if c.module == m])
                                               for m in self.objects if not m.startswith('@'))
        self._own = collections.defaultdict(list)
        for c in self.contribs:
            self._own[c.space].append(c)
        self._own_start = {sp: [c.start for c in cs] for sp, cs in self._own.items()}

    def owner(self, space, addr, frame=None):
        """The contribution a label at space:addr belongs to: one that contains it, else an empty one there, else
        one that ends there; with frame, only those whose labels have that frame. (The contributions of a space
        tile it in address order.)"""
        cs = self._own.get(space, ())
        i = bisect.bisect_right(self._own_start.get(space, ()), addr)
        cands = []
        j = i - 1
        while j >= 0 and cs[j].end >= addr:
            cands.append(cs[j])
            j -= 1
        cands.reverse()
        best = gen = None
        pin = self.pinned.get((space, addr))
        if pin is not None and any(c is pin for c in cands) and (
                frame is None or pin.frame == frame or (pin.group and self.frames.get(pin.seg) == frame)):
            return pin                          # a library public: in the module whose object defines it
        for c in cands:
            if frame is not None and c.frame != frame and not (c.group and self.frames.get(c.seg) == frame):
                continue                        # (a group's member is reached through its own frame too: OMF F0)
            if c.start <= addr < c.end:
                if c.module != '@stub' or c.start != addr:
                    return c
                gen = c                         # a stub's start: a module's label just before it if any
            elif c.start == c.end == addr:             # empty ones: the first module's, its last segment
                if best is None or best.start != best.end or best.module == c.module:
                    best = c
            elif c.end == addr and best is None:
                best = c
        return best or gen

    def containing(self, space, addr):
        """The contribution that holds the byte at space:addr, or None."""
        cs = self._own.get(space, ())
        j = bisect.bisect_right(self._own_start.get(space, ()), addr) - 1
        while j >= 0 and cs[j].end >= addr:
            if cs[j].start <= addr < cs[j].end:
                return cs[j]
            j -= 1
        return None

    # -- symbolic fields ---------------------------------------------------------------------------------------
    def prepare(self):
        a, p = self.a, self.p
        self.insn_at = {}
        self.cs_of = {}
        for sp in p.spaces():
            for off, ins in a.insn[sp].items():
                self.insn_at[(sp, off)] = ins
                k = a.owner[sp].get(off)
                self.cs_of[(sp, off)] = a.funcs[k].cs if k in a.funcs else p.code_seg_of(off)
        # (space, at) -> ('off', 2, space, address, frame) | ('seg', 2, segment value) | ('far', 4, (space, address))
        self.fields = {}
        for sp in p.spaces():
            for at in p.fixup_sites(sp):
                self.fields[(sp, at)] = ('seg', 2, p.resolve_fixup(sp, at))
                if sp != 'r':                    # the segment-table entry: segments can share a value
                    byteoff = p.overlays[int(sp[1:], 16)].fixups[at]
                    self.fields[(sp, at)] += (self.segtab_names[byteoff // 8],)
        self.lib_fields()
        self.far_tables()
        self.table_fields()
        self.x6_fields()

    def table_fields(self):
        """Jump and call tables the disassembly resolved: each entry a near offset of its target (any alignment)."""
        p = self.p
        for sp, site, base, count, targets in self.a.all_tables():
            if not targets or self.in_lib(sp, base):
                continue
            cs = self.cs_of.get((sp, site)) if sp == 'r' else None
            data = p.space_bytes(sp)
            ats = [base + 2 * k for k in range(len(targets))]
            vals = [t - cs * 16 if sp == 'r' else t for t in targets]
            if any(at + 2 > len(data) or struct.unpack_from('<H', data, at)[0] != v for at, v in zip(ats, vals)):
                continue
            for at, v in zip(ats, vals):
                if any((sp, k) in self.fields for k in range(at - 1, at + 2)):
                    continue
                t = self.check_frame(sp, cs, v)
                if t is not None:
                    self.fields[(sp, at)] = ('off', 2) + t
                    self.report['table entries'] += 1

    def far_tables(self):
        """Far pointers in tables of them (a driver's slot table at offset 3): the word before each relocated
        segment word in a table is its offset."""
        cls = self.a.cls
        for (sp, at), fv in sorted(self.fields.items()):
            if fv[0] != 'seg' or at < 2 or (sp, at - 2) in self.fields:
                continue
            if all(cls[sp][k] == cfg.TABLE for k in range(at - 2, at + 2)) and self.insn_containing(sp, at) is None:
                w = struct.unpack_from('<H', self.p.space_bytes(sp), at - 2)[0]
                self.fields[(sp, at - 2)] = ('far', 4, self.far_target(fv[2], w))
                del self.fields[(sp, at)]
                self.report['far pointers in tables'] += 1

    def lib_segments(self):
        """(hit, OMF segment, space, start) of every library module segment whose place in the image is known: the
        code, C0's _DATA, the startup and exit records."""
        out = [(h, h.seg, h.space, h.off) for h in self.lib]
        byname = {self._libname(h): h for h in self.lib}
        for c in self.contribs:
            h = byname.get(c.module)
            if h is None or c.start == c.end or c.kind in ('code', 'lib'):
                continue
            seg = next((s for s in h.mod.segments[1:] if s.name == c.seg), None)
            if seg is not None and seg.length == c.end - c.start:
                out.append((h, seg, c.space, c.start))
        return out

    def in_lib(self, sp, at):
        return any(s == sp and a <= at < a + seg.length for _h, seg, s, a in self.lib_ranges)

    def lib_fields(self):
        """Offsets in library modules from the original object's fixups."""
        p = self.p
        pubseg = {}
        self.lib_only = self.lib_data_modules()
        for h in self.lib + self.lib_only:
            for si, _off, name in h.mod.publics:
                if si:
                    g = h.mod.pubgroup.get(name, 0)
                    pubseg[name] = h.mod.groups[g] if g else h.mod.segments[si].name
        self.pubseg = pubseg
        self.lib_ranges = self.lib_segments()
        self.lib_names = {}                                  # (space, address) -> external name the object used
        self._lib_links(self.lib_ranges, pubseg)
        extra = self.lib_data_pieces()                       # library data inside the game's DGROUP data
        self.lib_ranges += extra
        self._lib_links(extra, pubseg)
        self.lib_layout()                                    # and each module's data in its own module (Y6)
        self.lib_publics()

    def lib_publics(self):
        """The publics of every library module at their places, those of its empty segments too (C0's
        __RealCvtVector, at the start of _INIT_ when no floating point conversion is linked): game code that reaches
        one names it as the object does, and the label stays in that module, so the object can take its place."""
        byname = {self._libname(h): h for h in self.lib + self.lib_only}
        for c in self.contribs:
            h = byname.get(c.module)
            if h is None:
                continue
            seg = next((s for s in h.mod.segments[1:] if s.name == c.seg), None)
            if seg is None or seg.length != c.end - c.start:
                continue
            self.obj_publics.setdefault(c.module, {n for _s, _o, n in h.mod.publics})
            for si, off, name in h.mod.publics:
                if si and h.mod.segments[si] is seg:
                    if self.lib_names.setdefault((c.space, c.start + off), name) != name:
                        self.lib_aliases[id(c)].append((c.start + off, name))   # a second public there (F_LDIV@)
                    self.pinned.setdefault((c.space, c.start + off), c)
                    self.pub_sites[id(c)].append((c.start + off, name))
        for v in self.pub_sites.values():
            v.sort()

    def lib_data_pieces(self):
        """(hit, OMF segment, space, start) of the library modules' data segments (_DATA, _CVTSEG ...) that TLINK
        put among the game's DGROUP data, where they have no contribution of their own. A piece is placed by a
        public of it that the library code's fixups name (lib_names), or next to a placed piece of the same segment
        in link order at its alignment; either way its initialised bytes, less the fixup sites, must match."""
        p = self.p
        data = p.space_bytes('r')
        have = {(id(h), seg.name) for h, seg, _s, _a in self.lib_ranges}
        where = {}
        for (sp, at), name in self.lib_names.items():
            if sp == 'r':
                where.setdefault(name, at)

        def fits(seg, start, anywhere=False):
            if start < 0 or start + seg.length > len(data):
                return False
            for k in (start, start + seg.length - 1):
                c = self.containing('r', k)
                if c is None or c.kind != 'data' or not (anywhere or c.module == 'dgroup') or self.in_lib('r', k):
                    return False
            return all(data[start + k] == seg.data[k] for k in range(seg.length) if seg.init[k] and not seg.mask[k])

        def solid(seg):                                      # enough known bytes for a placement by neighbours
            return any(seg.init[k] and not seg.mask[k] and seg.data[k] for k in range(seg.length))

        out = []
        for h in self.lib_only:                              # placed by their publics alone: no place in link order
            for s in h.mod.segments[1:]:                     # (in any data module: the overlay manager's OVRINFO)
                if not s.length or s.is_code or s.cls.upper() in NOT_LIBDATA + ('STACK',):
                    continue
                st = next((where[pub] - off for off, pub in s.publics
                           if pub in where and fits(s, where[pub] - off, anywhere=True)), None)
                if st is not None:
                    out.append((h, s, 'r', st))
                    self.report['library data pieces placed'] += 1
                elif s.links:
                    self.report['library data pieces not placed'] += 1
                    self.notes.append('library data %s %s (%d bytes, %d fixups) not placed'
                                      % (h.mod.name, s.name, s.length, len(s.links)))
        # _INIT_/_EXIT_ records are X6's (offsets.py: startup records), whoever wrote them
        names = sorted({s.name for h in self.lib for s in h.mod.segments[1:]
                        if s.length and s.cls.upper().endswith('DATA') and s.cls.upper() not in NOT_LIBDATA})
        for name in names:
            chain = [(h, s) for h in self.lib for s in h.mod.segments[1:]
                     if s.name == name and s.length and (id(h), name) not in have]
            pos = [None] * len(chain)
            for i, (h, s) in enumerate(chain):
                for off, pub in s.publics:
                    st = where.get(pub)
                    if st is not None and fits(s, st - off):
                        pos[i] = st - off
                        break
            own = [c for c in self.contribs if c.module == 'dgroup' and c.seg == name and c.start < c.end]
            if chain and not any(x is not None for x in pos) and len(own) == 1:
                st, laid = own[0].start, []                  # a segment the library alone fills (_CVTSEG, _SCNSEG)
                for _h, s1 in chain:
                    st = -(-st // s1.align) * s1.align
                    laid.append(st)
                    st += s1.length
                if st == own[0].end and all(fits(s1, x) for (_h, s1), x in zip(chain, laid)):
                    pos = laid
            for i in range(1, len(chain)):                   # forward from each placed piece
                if pos[i] is None and pos[i - 1] is not None:
                    s0, s1 = chain[i - 1][1], chain[i][1]
                    st = -(-(pos[i - 1] + s0.length) // s1.align) * s1.align
                    if solid(s1) and fits(s1, st):
                        pos[i] = st
            for i in range(len(chain) - 2, -1, -1):          # and backward
                if pos[i] is None and pos[i + 1] is not None:
                    s0, s1 = chain[i][1], chain[i + 1][1]
                    st = (pos[i + 1] - s0.length) // s0.align * s0.align
                    if -(-(st + s0.length) // s1.align) * s1.align == pos[i + 1] and solid(s0) and fits(s0, st):
                        pos[i] = st
            for (h, s), st in zip(chain, pos):
                if st is not None:
                    out.append((h, s, 'r', st))
                    self.report['library data pieces placed'] += 1
                elif s.links:
                    self.report['library data pieces not placed'] += 1
                    self.notes.append('library data %s %s (%d bytes, %d fixups) not placed'
                                      % (h.mod.name, name, s.length, len(s.links)))
        return out

    # -- library modules as their objects (WP10, Y6) -----------------------------------------------------------
    HOSTS = ('dgroup', 'ovrdata', 'fardata')
    NOT_SPLIT = ('INITDATA', 'EXITDATA', 'STACK')

    def _own_anchors(self, h):
        """{segment name: start} of the data segments a library module's code reaches through its own fixups (a
        segment target in a group whose frame is known): exact, statics and BSS too."""
        out = collections.defaultdict(set)
        if h.space != 'r' or h.off is None:                  # lib_only: no code in the image
            return {}
        img = self.p.image
        for l in h.seg.links:
            if l.loc != 1 or not l.segrel or l.target[0] != 0 or l.frame[0] != 1:
                continue
            t = h.mod.segments[l.target[1]]
            g = h.mod.groups[l.frame[1]]
            if t is h.seg or t.is_code or g not in self.gframe or h.off + l.at + 2 > len(img):
                continue
            pre = struct.unpack_from('<H', h.seg.data, l.at)[0]
            v = (struct.unpack_from('<H', img, h.off + l.at)[0] - l.disp - pre) & 0xFFFF
            out[t.name].add(self.gframe[g] * 16 + v)
        return {k: min(v) for k, v in out.items() if len(v) == 1}

    def lib_layout(self):
        """Each library module's data, BSS and overlay manager segments as contributions of its own module, so
        that its source holds what its object holds and the object can take its place (build.py --lib original).

        TLINK lays out a segment's contributions in module order: C0's, the game's, then the library modules' in
        the order it took them from the libraries. That order is merged from the code's order and, per segment,
        the order of the pieces whose place is known (lib_data_pieces, or the module's own fixups into it); a
        module with data only (FILES, OVRDATA) goes where its data says. Each segment's pieces are then laid out
        from the known ones at their alignments. A segment is split only when the whole chain fits: every known
        piece where it was found, the initialised bytes equal, the gaps zero, the chain ending where the game's
        contribution ends; else it stays in the game's module (a note says why). Bytes between two known pieces are
        the game's, from modules TLINK took after the first (EOB2's START.EXE: after OVERLAY.LIB's OVRDATA): a game
        data module of their own (dgroup2 ...) just before the second in link order."""
        p = self.p
        if p.kind == 'driver' or not self.lib:
            return
        hits = [h for h in self.lib if h is not self.c0 and h.space == 'r']
        hits += [h for h in self.lib_only if all(h is not x for x in hits)]
        name = {id(h): self._libname(h) for h in hits}
        img = p.space_bytes('r')
        renamed = False
        for h in self.lib_only:                           # code too short to match (OVRDATA's ret and retf):
            for sg in h.mod.segments[1:]:                 # the one game code module with exactly its bytes is it
                if not sg.is_code or not sg.length or name[id(h)] in self.objects:
                    continue
                cands = [c for c in self.contribs if c.space == 'r' and c.kind == 'code' and c.seg == sg.name
                         and c.end - c.start == sg.length and not c.module.startswith(('lib_', 'c0', '@'))
                         and all(img[c.start + k] == sg.data[k] for k in range(sg.length)
                                 if sg.init[k] and not sg.mask[k])]
                if len(cands) == 1 and sum(1 for c in self.contribs if c.module == cands[0].module) == 1:
                    old = cands[0].module
                    cands[0].module = name[id(h)]
                    self.objects[self.objects.index(old)] = name[id(h)]
                    renamed = True
                    self.notes.append('code module %s is %s\'s %s' % (old, h.mod.name, sg.name))
        if renamed:
            self.place()
        known = {}
        for h, sg, sp, st in self.lib_ranges:
            if sp == 'r' and id(h) in name:
                known[(id(h), sg.name)] = st
        for h in hits:
            for nm, st in self._own_anchors(h).items():
                if known.setdefault((id(h), nm), st) != st:
                    self.notes.append('library %s %s: placed at %05x, its code says %05x' % (
                        h.mod.name, nm, known[(id(h), nm)], st))
        pieces = collections.OrderedDict()                # module -> [(hit, OMF segment)], empty ones too:
        for h in hits:                                    # TLINK aligns those as well
            for sg in h.mod.segments[1:]:
                if not sg.is_code and sg.cls.upper() not in self.NOT_SPLIT:
                    pieces.setdefault(name[id(h)], []).append((h, sg))
        # TLINK's module order: the library part of the link order, merged with each segment's known order
        hosts = [m for m in self.HOSTS if m in self.objects]
        if not hosts:
            return
        tail = max(self.objects.index(m) for m in hosts) + 1
        seq = [m for m in self.objects[tail:] if not m.startswith('@') and m != 'startup']
        nodes = list(seq) + [m for m in pieces if m not in seq and any((id(h), sg.name) in known
                                                                         for h, sg in pieces[m])]
        succ, indeg = collections.defaultdict(set), collections.Counter()

        def edge(a, b):
            if b not in succ[a]:
                succ[a].add(b)
                indeg[b] += 1
        for a, b in zip(seq, seq[1:]):
            edge(a, b)
        by_seg = collections.defaultdict(list)
        for m in nodes:
            for h, sg in pieces.get(m, ()):
                if (id(h), sg.name) in known:
                    by_seg[sg.name].append((known[(id(h), sg.name)], m))
        for lst in by_seg.values():
            lst.sort()
            for (_a, x), (_b, y) in zip(lst, lst[1:]):
                if x != y:
                    edge(x, y)
        rank = {m: i for i, m in enumerate(seq)}
        order, ready = [], [m for m in nodes if not indeg[m]]
        while ready:
            ready.sort(key=lambda m: (rank.get(m, 1 << 30), m))
            m = ready.pop(0)
            order.append(m)
            for n in succ[m]:
                indeg[n] -= 1
                if not indeg[n]:
                    ready.append(n)
        if len(order) != len(nodes):
            self.notes.append('library data: the module order and the data order disagree; left in place')
            return
        for m in pieces:                                  # (a matched module with empty data segments only: no note)
            if m not in nodes and any(sg.length for _h, sg in pieces[m]):
                self.notes.append('library module %s: none of its data found, taken as not linked' % m)
        # lay out each segment's chain
        new = []
        extra = {}                                        # library module -> game data module just before it
        listed = {(id(x), y.name) for x, y, _s, _a in self.lib_ranges}
        for segname in collections.OrderedDict.fromkeys(sg.name for m in order for _h, sg in pieces.get(m, ())):
            chain = [(m, h, sg) for m in order for h, sg in pieces.get(m, ()) if sg.name == segname]
            host = [c for c in self.contribs if c.seg == segname and c.module in hosts and c.space == 'r'
                    and c.start < c.end]
            if not any(sg.length for _m, _h, sg in chain):
                continue
            if len(host) != 1:
                self.notes.append('library data %s: %d game contributions, left in place' % (segname, len(host)))
                continue
            host = host[0]
            res = self._chain(chain, known, host)
            if isinstance(res, str):
                self.notes.append('library data %s: %s; left in place' % (segname, res))
                continue
            res, game = res
            parts = [(m, sg.align, a, a + sg.length) for (m, h, sg), a in zip(chain, res)]
            for i, a, b in game:                          # the game's, from modules TLINK took after a library's:
                where = ('before', chain[i][0]) if i < len(chain) else ('after', chain[-1][0])
                m = extra.get(where)                      # a game data module of its own there in link order
                if m is None:
                    k = 2
                    while '%s%d' % (host.module, k) in self.objects or '%s%d' % (host.module, k) in extra.values():
                        k += 1
                    m = extra[where] = '%s%d' % (host.module, k)
                    order.insert(order.index(where[1]) + (where[0] == 'after'), m)
                parts.append((m, 1, a, b))
                self.notes.append('game data %s %05x-%05x %s %s: module %s' % (segname, a, b, where[0], where[1], m))
            for m, al, a, b in parts:
                c = Contrib(m, segname, host.cls, 'r', a, b, host.kind, al, host.combine, host.group)
                c.uninit = host.uninit
                if host.file_end is not None:
                    if a >= host.file_end:
                        c.uninit = True
                    elif b > host.file_end:
                        c.file_end = host.file_end
                new.append(c)
            for (m, h, sg), a in zip(chain, res):
                if (id(h), segname) not in listed:
                    self.lib_ranges.append((h, sg, 'r', a))
                    self._lib_links([(h, sg, 'r', a)], self.pubseg)
            if host.file_end is not None and host.file_end > res[0]:
                host.file_end = None
            host.end = res[0]
            self.report['library data pieces in their modules'] += len(chain)
        if not new:
            return
        self.contribs = [c for c in self.contribs if c.module not in hosts or c.kind == 'empty'
                         or c.start < c.end] + new
        have = {c.module for c in self.contribs}
        self.objects = self.objects[:tail] + [m for m in order if m in have] + \
            [m for m in self.objects[tail:] if m not in order]
        self.objects = [m for m in self.objects if m in have or m.startswith('@')]
        self.place()

    def _chain(self, chain, known, host):
        """(starts of a segment's library pieces in link order, [(index, start, end)] of the game data before piece
        index, len(chain) for after the last), or why they do not fit (a str)."""
        img = self.p.image
        n = len(chain)
        st = [known.get((id(h), sg.name)) for _m, h, sg in chain]
        given = [x is not None for x in st]
        size = [sg.length for _m, _h, sg in chain]
        al = [sg.align or 1 for _m, _h, sg in chain]
        if all(x is None for x in st):                    # nothing known: the library's alone, or at the end
            pos = host.start
            for i in range(n):
                pos = align_up(pos, al[i]) + size[i]
            if 0 <= host.end - pos < 16:
                st[0] = align_up(host.start, al[0])
            else:
                st[-1] = host.end - size[-1]
                if st[-1] % al[-1]:
                    return 'nothing known and the last piece cannot end at %05x' % host.end
        for _ in range(2):
            for i in range(1, n):
                if st[i] is None and st[i - 1] is not None:
                    st[i] = align_up(st[i - 1] + size[i - 1], al[i])
            for i in range(n - 2, -1, -1):
                if st[i] is None and st[i + 1] is not None:
                    a = (st[i + 1] - size[i]) // al[i] * al[i]
                    if align_up(a + size[i], al[i + 1]) != st[i + 1]:
                        return 'no place for %s before %05x' % (chain[i][0], st[i + 1])
                    st[i] = a
        game = []                                         # (index, start, end) of game data between two pieces
        for i in range(1, n):                             # (after the last given one, past empty ones only)
            if align_up(st[i - 1] + size[i - 1], al[i]) != st[i]:
                j = max((k for k in range(i) if given[k]), default=None)
                if given[i] and j is not None and st[i] > st[i - 1] + size[i - 1] and \
                        not any(size[k] for k in range(j + 1, i)):
                    game.append((i, st[i - 1] + size[i - 1], st[i]))
                    continue
                return '%s at %05x does not follow %s' % (chain[i][0], st[i], chain[i - 1][0])
        end = st[-1] + size[-1]
        if st[0] < host.start or end > host.end:
            return 'the chain %05x-%05x is not inside %05x-%05x' % (st[0], end, host.start, host.end)
        if host.end - end >= 16:                          # the game's after the libraries' (CHGEN's BSS)
            game.append((n, end, host.end))
        if host.uninit or host.kind == 'bss':
            return st, game
        for (m, h, sg), a in zip(chain, st):
            trap = {off + j for si, off, nm in h.mod.publics if nm == '__OVRTRAP__' and si and h.mod.segments[si] is sg
                    for j in (0, 1)}                     # int 3Fh, which TLINK writes (link.py)
            for k in range(sg.length):
                if a + k < len(img) and sg.init[k] and not sg.mask[k] and k not in trap and img[a + k] != sg.data[k]:
                    return '%s differs at %05x' % (m, a + k)
        between = {i for i, _a, _b in game}
        gaps = [(st[i - 1] + size[i - 1], st[i]) for i in range(1, n) if i not in between] + \
            ([(end, host.end)] if n not in between else [])
        for a, b in gaps:
            if any(img[a:min(b, len(img))]):
                return 'bytes between the pieces at %05x' % a
        return st, game

    def lib_data_modules(self):
        """Library modules that the code matches did not find but whose publics the matched modules' externs name,
        from the program's libraries (libmatch.default_libs): TC++'s FILES (_streams, _openfd: no code at all), and
        OVERLAY.LIB's OVRDATA (two bytes of code, too few to match), OVRDAT and OVRMAN (a version the library does
        not hold). Hits with no place: lib_data_pieces places their data segments by those publics, and their
        publics' segments give the frames of the matched modules' fixups that name them."""
        if not self.lib:
            return []
        matched = {(h.lib, h.mod.name) for h in self.lib}
        defined = {name for h in self.lib for _si, _o, name in h.mod.publics}
        wanted = {e for h in self.lib for e in h.mod.externs[1:]} - defined
        out = []
        for path in libmatch.default_libs(self.p, libmatch.guess_compiler(self.p)):
            if not path.upper().endswith('.LIB') or not os.path.exists(path):
                continue
            lib = os.path.basename(path).upper()
            for m in omf.read(path):
                pubs = {name for _si, _o, name in m.publics}
                if pubs & wanted and (lib, m.name) not in matched:
                    out.append(libmatch.Hit(lib, m, m.segments[1], 'r', None))
                    wanted -= pubs
        return out

    def _lib_links(self, ranges, pubseg):
        p = self.p
        for h, seg, space, base in ranges:
            data = p.space_bytes(space)
            for l in seg.links:
                at = base + l.at
                ext = h.mod.externs[l.target[1]] if l.target[0] == 2 else None
                if l.loc == 2:
                    continue                                 # a relocation: kept as a segment field
                if l.loc in (1, 5) and not l.segrel:
                    if ext and space == 'r':                 # a call or jump to another module: name its target
                        rel = struct.unpack_from('<h', data, at)[0]
                        pre = struct.unpack_from('<h', seg.data, l.at)[0]
                        self.lib_names.setdefault((space, at + 2 + rel - pre - l.disp), ext)
                    continue                                 # a branch displacement: a label
                if l.loc not in (1, 5, 3):
                    self.notes.append('library fixup type %d at %s' % (l.loc, p.fmt(h.space, at)))
                    continue
                w = struct.unpack_from('<H', data, at)[0]
                if l.loc == 3:
                    sv = p.resolve_fixup(space, at + 2)
                    ft = self.far_target(sv, w)
                    self.fields[(space, at)] = ('far', 4, ft)
                    self.fields.pop((space, at + 2), None)
                    if ext and not struct.unpack_from('<H', seg.data, l.at)[0] and not l.disp:
                        self.lib_names.setdefault(ft, ext)   # a far call to another module (C0L's _main)
                    continue
                if space != 'r':
                    self.fields[(space, at)] = ('off', 2, space, w, None)
                    continue
                fr = self._lib_frame(h, l, pubseg, seg)
                if fr is None and any(m.at == l.at + 2 and m.loc == 2 and m.target == l.target for m in seg.links):
                    fr = p.resolve_fixup(space, at + 2)      # offset and segment of one far pointer (an _EXIT_ record)
                if fr is not None:
                    t = self.check_frame(space, fr, w)
                else:
                    t = self.target_for(space, at, w, self.insn_containing(space, at), '')
                if t is None:
                    self.notes.append('library fixup without a target at %s' % p.fmt(space, at))
                    continue
                self.fields[(space, at)] = ('off', 2) + t
                self.report['library offsets'] += 1
                if l.target[0] == 0:                         # the module's own segment: its label (own_label)
                    self.own_targets.setdefault((self._libname(h), t[0], t[1]), h.mod.segments[l.target[1]].name)
                if ext:
                    pre = struct.unpack_from('<H', seg.data, l.at)[0]
                    self.lib_names.setdefault((space, t[1] - pre - l.disp), ext)

    def _seg_frame(self, name):
        if name in self.gframe:
            return self.gframe[name]
        return self.frames.get(name)

    def _lib_frame(self, h, l, pubseg, seg=None):
        mod = h.mod
        fm, fi = l.frame
        tm, ti = l.target
        if fm == 1:
            return self._seg_frame(mod.groups[fi])
        if fm == 0:
            return self._seg_frame(mod.segments[fi].name)
        if fm == 4:                                          # the location's own segment
            if seg is not None and not seg.is_code:          # a data piece: its group's frame, else its own
                g = next((gi for gi, members in enumerate(mod.members) if seg.index in members), 0)
                return self._seg_frame(mod.groups[g] if g else seg.name)
            return self.p.code_seg_of(h.off) if h.space == 'r' else None
        if fm in (2, 5):
            if tm == 0:
                return self._seg_frame(mod.segments[ti].name)
            if tm == 1:
                return self._seg_frame(mod.groups[ti])
            if tm == 2:
                name = mod.externs[ti]
                if name in pubseg:
                    return self._seg_frame(pubseg[name])
        return None

    def far_target(self, seg, off):
        st = self.p.stub_target(seg, off) if seg is not None else None
        return st if st else ('r', (seg or 0) * 16 + off)

    def x6_fields(self):
        p, a = self.p, self.a
        fields = self.fields
        span = set()
        for (sp, at), fv in fields.items():
            span.update((sp, k) for k in range(at, at + fv[1]))
        for kind, sp, at, v, cls, rule in self.o.rows:
            if self.in_lib(sp, at) or (kind == 'data' and ((sp, at) in span or (sp, at + 1) in span)):
                continue
            if not (cls == 'offset' or (cls == 'unsure' and self.unsure == 'offset')):
                if cls == 'unsure':
                    self.report['unsure, kept as numbers'] += 1
                continue
            ins = None
            if kind in ('imm', 'disp'):
                ins = self.insn_containing(sp, at)
                if ins is None:
                    continue
            if kind == 'imm' and ins.id in (X.X86_INS_LCALL, X.X86_INS_LJMP):
                seg = p.resolve_fixup(sp, at + 2)
                fields[(sp, at)] = ('far', 4, self.far_target(seg, v))
                fields.pop((sp, at + 2), None)
                continue
            if kind == 'data' and (sp, at + 2) in fields and fields[(sp, at + 2)][0] == 'seg':
                fields[(sp, at)] = ('far', 4, self.far_target(fields[(sp, at + 2)][2], v))
                del fields[(sp, at + 2)]
                continue
            t = None
            ht = self.o.targets.get((sp, at))           # a hint row's or a rule's target: its frame decides
            if ht is not None:
                tsp, tat, tseg = ht
                bias = (v - (tat - tseg * 16) + 0x8000) % 0x10000 - 0x8000 if tsp == 'r' else 0
                if tsp == 'r' and tat - tseg * 16 == v:
                    t = self.check_frame('r', tseg, v)
                    if t is None and sp == 'r':
                        t = self.cross_frame(at, tat, tseg)
                elif tsp == 'r' and -0x100 <= bias < 0:           # the target less a little: a C index from 1
                    t = self.check_frame('r', tseg, tat - tseg * 16)   # (table[i - 1]) or a field of the record
                                                                        # before, written name-n
                    if t is not None:
                        fields[(sp, at)] = ('off', 2) + t + (bias,)
                        self.report['%s %s symbolic' % (cls, kind)] += 1
                        continue
                elif tsp != 'r' and tat == v:
                    t = self.check_frame(tsp, OWN, v)
                if t is None:
                    self.notes.append('hint target %s does not hold %s (%04x)' % (p.fmt(tsp, tat), p.fmt(sp, at), v))
            if t is None and kind == 'data' and a.cls[sp][at] == cfg.TABLE:
                t = self.table_target(sp, at, v)
            if t is None:
                t = self.target_for(sp, at, v, ins, rule)
            if t is None:
                self.report['%s %s without a base' % (cls, kind)] += 1
                self.notes.append('no base: %s %s %s %04x (%s)' % (kind, p.fmt(sp, at), cls, v, rule))
                continue
            if cls == 'unsure' and t[0] == 'r':
                c = self.containing('r', t[1])            # --unsure offset: no label inside what the linker writes
                if c is not None and c.module.startswith('@') and not (
                        c.module == '@exeinfo' and t[1] in (c.start, c.end - 16, c.end - 4)):
                    self.report['unsure, kept as numbers'] += 1
                    continue
            fields[(sp, at)] = ('off', 2) + t
            self.report['%s %s symbolic' % (cls, kind)] += 1

    def insn_containing(self, sp, at):
        for k in range(at, max(at - 7, -1), -1):
            ins = self.insn_at.get((sp, k))
            if ins is not None and k <= at < k + ins.size:
                return ins
        return None

    def table_target(self, sp, at, v):
        for tsp, site, base, count, targets in self.a.all_tables():
            if tsp == sp and base <= at < base + 2 * count:
                cs = self.cs_of.get((sp, site))
                if sp == 'r' and cs is not None:
                    return self.check_frame(sp, cs, v)
                return self.check_frame(sp, None, v)
        return None

    # -- bases of offsets from the value flow --------------------------------------------------------------------
    def segval_frame(self, sv):
        """Frame of a segment value: a paragraph of the load image, OWN for an overlay's own code segment, or None."""
        if sv is None:
            return None
        sv = self.fl._resolve_seg(sv)
        if sv[0] == 'seg':
            return sv[1]
        if sv[0] == 'ovlcs':
            return OWN
        return None

    def state(self, space, off):
        k = self.a.owner[space].get(off)
        if k is None:
            return {}, {}
        return self.fl.states.get(k, {}).get(off, ({}, {}))

    def func_of(self, space, off):
        return self.a.funcs.get(self.a.owner[space].get(off))

    def op_frame(self, space, ins, o):
        f = self.func_of(space, ins.off)
        if f is None:
            return None
        _regs, sregs = self.state(space, ins.off)
        return self.segval_frame(self.fl._segval(f, o, sregs))

    def seg_frame_named(self, space, ins, seg):
        f = self.func_of(space, ins.off)
        if f is None:
            return None
        if seg == 'cs':
            return self.segval_frame(self.fl._cs(f))
        if seg == 'ss':
            return self.segval_frame(self.fl.dg)
        _regs, sregs = self.state(space, ins.off)
        return self.segval_frame(sregs.get(seg))

    def use_frame(self, space, ins, r):
        """Frame through which the register loaded by ins is first used as an address."""
        r = offsets_mod.full(r)
        for nxt in self.o._next_insns(space, ins.off, 12):
            ops = nxt.raw.operands
            for o in ops:
                if o.type == X.X86_OP_MEM and r in (o.mem.base, o.mem.index):
                    return self.op_frame(space, nxt, o)
            words = nxt.raw.mnemonic.split()
            pre = next((PREFIX_SEG[b] for b in nxt.raw.bytes[:2] if b in PREFIX_SEG), 'ds')
            if words and words[-1] in STRING_OPS:
                if r == X.X86_REG_DI:
                    return self.seg_frame_named(space, nxt, 'es')
                if r == X.X86_REG_SI:
                    return self.seg_frame_named(space, nxt, pre)
            if nxt.id == X.X86_INS_XLATB and r == X.X86_REG_BX:
                return self.seg_frame_named(space, nxt, pre)
            if nxt.id in (X.X86_INS_CALL, X.X86_INS_JMP) and ops and ops[0].type == X.X86_OP_REG and ops[0].reg == r:
                return self.seg_frame_named(space, nxt, 'cs')
            if nxt.id == X.X86_INS_INT:
                return self.seg_frame_named(space, nxt, 'ds')
            if nxt.id == X.X86_INS_MOV and ops and ops[0].type == X.X86_OP_REG and offsets_mod.full(ops[0].reg) == r:
                return None
        return None

    def pair_frame(self, space, ins):
        r = ins.raw.operands[0].reg
        near = self.o._prev_insns(space, ins.off, 2) + self.o._next_insns(space, ins.off, 2)
        for o in near:
            ops = o.raw.operands
            if o.id == X.X86_INS_MOV and len(ops) == 2 and ops[0].type == X.X86_OP_REG and ops[0].reg != r:
                if ops[1].type == X.X86_OP_IMM and o.raw.imm_size == 2:
                    s = self.p.resolve_fixup(space, o.off + o.raw.imm_offset)
                    if s is not None:
                        return s
                if ops[1].type == X.X86_OP_REG and ops[1].reg in SEGREG:
                    return self.seg_frame_named(space, o, SEGREG[ops[1].reg])
        prev = self.o._prev_insns(space, ins.off, 2)          # nearest first
        if prev and prev[0].id == X.X86_INS_PUSH and prev[0].raw.operands and \
                prev[0].raw.operands[0].type == X.X86_OP_REG:
            pr = prev[0].raw.operands[0].reg
            if pr in SEGREG:
                return self.seg_frame_named(space, prev[0], SEGREG[pr])
            if len(prev) == 2 and prev[1].id == X.X86_INS_MOV and len(prev[1].raw.operands) == 2:
                o0, o1 = prev[1].raw.operands                    # 'mov r2, seg X / push r2 / mov r, off / push r'
                if o0.type == X.X86_OP_REG and o0.reg == pr and o1.type == X.X86_OP_IMM and prev[1].raw.imm_size == 2:
                    return self.p.resolve_fixup(space, prev[1].off + prev[1].raw.imm_offset)
        return None

    def stored_seg_frame(self, space, ins):
        for nxt in self.o._next_insns(space, ins.off, 3):
            no = nxt.raw.operands
            if nxt.id == X.X86_INS_MOV and len(no) == 2 and no[0].type == X.X86_OP_MEM:
                o = no[1]
                if o.type == X.X86_OP_IMM and nxt.raw.imm_size == 2:
                    s = self.p.resolve_fixup(space, nxt.off + nxt.raw.imm_offset)
                    if s is not None:
                        return s
                if o.type == X.X86_OP_REG and o.reg in SEGREG:
                    return self.seg_frame_named(space, nxt, SEGREG[o.reg])
        return None

    def target_for(self, space, at, v, ins, rule):
        """(space, address, frame) the offset word v at space:at refers to, or None."""
        cands = []
        if ins is not None:
            raw = ins.raw
            ops = raw.operands
            if raw.disp_size == 2 and ins.off + raw.disp_offset == at:
                o = next((o for o in ops if o.type == X.X86_OP_MEM), None)
                if o is not None:
                    cands.append(self.op_frame(space, ins, o))
            elif raw.imm_size == 2 and ins.off + raw.imm_offset == at:
                if rule == 'far pointer pair':
                    cands.append(self.pair_frame(space, ins))
                if rule == 'far pointer stored':
                    cands.append(self.stored_seg_frame(space, ins))
                if rule == 'code pointer stored':
                    cands.append(self.seg_frame_named(space, ins, 'cs'))
                if ops and ops[0].type == X.X86_OP_REG and ins.id in (X.X86_INS_MOV, X.X86_INS_ADD, X.X86_INS_SUB):
                    cands.append(self.use_frame(space, ins, ops[0].reg))
            if rule == 'string start':
                cands.append(self.p.dgroup)
            cands += [self.seg_frame_named(space, ins, 'ds'), self.p.dgroup, self.seg_frame_named(space, ins, 'cs')]
        else:
            c = self.owner(space, at)
            if c is not None:
                cands.append(c.frame)
            cands.append(self.p.dgroup)
        seen = set()
        for fr in cands:
            if fr is None or fr in seen:
                continue
            seen.add(fr)
            t = self.check_frame(space, fr, v)
            if t is not None:
                return t
        return None

    def cross_frame(self, at, tat, fr):
        """(space, address, frame) of a DGROUP target reached through the frame of the code segment that holds
        the word at 'at' (EOB1 INTRO's seg05: 'mov cs:[8084h], ax', DGROUP:28C4 through its own CS): the assembler
        gives an external through CS the current segment's frame (F0), so the label needs no group; else None."""
        c, d = self.containing('r', at), self.owner('r', tat)
        if c is None or d is None or c.frame != fr or d.group != 'DGROUP' or c.module == d.module \
                or not 0 <= tat - fr * 16 < 0x10000:
            return None
        self.cross_frames.add((tat, fr))
        return ('r', tat, fr)

    def check_frame(self, space, fr, v):
        """(space, address, frame) of offset v in frame fr when a contribution with that frame holds it. In an
        overlay, frame None or OWN is the overlay's own segment; any other frame is one of the load image (DGROUP,
        far data, resident code), whose offsets the overlay reaches as the resident code does."""
        src = space
        if space != 'r':
            if fr is None or fr is OWN:
                c = self.owner(space, v)
                return (space, v, None) if c is not None else None
            space = 'r'
        if fr is None or fr is OWN:
            return None
        c = self.owner('r', fr * 16 + v, fr)
        if c is None:                                          # TLINK's symbols through _OVRGROUP_
            x = self.containing('r', fr * 16 + v) or self.containing('r', fr * 16 + v - 1)
            if x is not None and x.module == '@exeinfo' and fr == self.gframe.get('_OVRGROUP_'):
                return ('r', fr * 16 + v, fr)
        if c is not None and c.module == '@stub':             # an overlay function's stub entry
            t = self.p.stub_target(fr, v)                     # (the linker sends a reference from outside the
            if t is None or t[0] == src:                      # overlay there; inside it the assembler would take
                return None                                   # the label's own offset: a number, which stays right)
            return (t[0], t[1], None)
        x = self.containing('r', fr * 16 + v)
        if x is not None and x.module == '@exeinfo' and fr * 16 + v not in (x.start, x.end - 16, x.end - 4):
            return None                                        # inside the segment table: not an address
        if c is not None and c.module == '@exeinfo' and fr * 16 + v == c.end:
            return None
        return ('r', fr * 16 + v, fr) if c is not None else None

    # -- labels ------------------------------------------------------------------------------------------------
    def assign_labels(self):
        """A label at every named function and datum and at the entry; the other targets get theirs while the
        modules are written (target())."""
        p, a = self.p, self.a
        self.label_of = {}                      # (space, addr, contrib id) -> name
        self.label_c = {}                       # (space, addr, contrib id) -> contrib
        self.used = collections.Counter()
        self.span_start = {}
        for (sp, off), ins in self.insn_at.items():
            for k in range(1, ins.size):
                self.span_start[(sp, off + k)] = off
        for (sp, at), fv in self.fields.items():
            if (sp, at) in self.span_start:
                continue
            for k in range(1, fv[1]):
                self.span_start.setdefault((sp, at + k), at)
        inside = set()
        for (sp, at), n in sorted(self.typed.items()):  # an object is one datum: its label plus a distance inside
            c = self.containing(sp, at)
            if c is None or at + n > c.end or c.kind == 'code':
                raise EmitError('object %s of %Xh bytes is not inside one data piece' % (p.fmt(sp, at), n))
            for k in range(1, n):
                if (sp, at + k) in inside or (sp, at + k) in self.typed:
                    raise EmitError('objects overlap at %s' % p.fmt(sp, at + k))
                inside.add((sp, at + k))
                self.span_start[(sp, at + k)] = at
        for (sp, e), f in sorted(a.funcs.items()):
            nm = self.lib_names.get((sp, e)) or self.names.get((sp, e)) or a.names.get((sp, e))
            self.target(sp, e, f.cs if sp == 'r' else None, nm, 'f')
        names = dict(self.names)
        names.update(self.lib_names)                    # the objects' names: a library object links by them
        for (sp, addr), nm in sorted(names.items()):
            if (sp, addr) in inside:
                raise EmitError('the name %s at %s is inside an object (hints.tsv object rows)' % (nm, p.fmt(sp, addr)))
            c = self.owner(sp, addr)
            if c is not None:
                self.target(sp, addr, c.frame, nm, 'd' if c.group == 'DGROUP' else 'c')
        self.entry = self.target('r', p.cs * 16 + p.ip, p.cs, None, 'f') if p.kind != 'driver' else None
        # the overlays' entry points: the linker writes each overlay's stub from these (public) labels
        self.entry_labels = collections.OrderedDict(
            (o.space, [self.target(o.space, t, None, None, 'f')[0] for t in o.entries])
            for o in getattr(self, 'ovls', ()))

    def target(self, sp, addr, frame, name=None, kind=None):
        """(label key, difference) for target sp:addr reached through frame; creates the label."""
        c = self.containing(sp, addr) if sp == 'r' else None
        if c is None or c.module != '@exeinfo':
            c = self.owner(sp, addr, frame if sp == 'r' else None)
        if c is None:
            c = self.owner(sp, addr)
            if c is None:
                raise EmitError('target %s outside every module' % self.p.fmt(sp, addr))
            if (addr, frame) not in self.cross_frames:
                self.notes.append('target %s reached through frame %s, which no module at it has' % (
                    self.p.fmt(sp, addr), frame))
        if c.module == '@exeinfo':               # the symbols TLINK defines for the overlay manager
            nm = {c.start: '__SEGTABLE__', c.end - 16: '__SEGTABEND__', c.end - 4: '__EXEDATE__'}.get(addr)
            if nm is None:
                raise EmitError('target %s inside the segment table' % self.p.fmt(sp, addr))
            key = (sp, addr, id(c))
            self.label_of[key] = self.lib_names.get((sp, addr), nm)
            self.label_c[key] = c
            return key, 0
        if c.module.startswith('@'):
            raise EmitError('target %s in %s, which the linker writes' % (self.p.fmt(sp, addr), c.seg))
        base = self.span_start.get((sp, addr))
        if base is not None and not (c.start <= base < c.end):
            base = None
        anchor = base if base is not None else addr
        key = (sp, anchor, id(c))
        if key not in self.label_of:
            if kind is None or base is not None:
                kind = 'l' if (sp, anchor) in self.insn_at else ('d' if c.group == 'DGROUP' else 'c')
            if name is None or base is not None:
                name = self.auto_name(sp, anchor, c, kind)
            self.label_of[key] = self.unique(name)
            self.label_c[key] = c
        return key, addr - anchor

    def auto_name(self, sp, addr, c, kind):
        if sp != 'r':
            return '%s_%s_%04x' % (kind, sp, addr)
        if c.group == 'DGROUP':
            return 'd_%04x' % (addr - c.frame * 16)
        return '%s_%04x_%04x' % (kind, c.frame, addr - c.frame * 16)

    def unique(self, name):
        n = re.sub(r'[^A-Za-z0-9_@$?]', '_', name)
        if not n or n[0].isdigit():
            n = '_' + n
        if n.lower() in RESERVED:
            n += '_'
        base = n
        while n in self.used:
            self.used[base] += 1
            n = '%s_%d' % (base, self.used[base])
        self.used[n] += 1
        return n

    # -- rendering ---------------------------------------------------------------------------------------------
    def ref(self, sp, addr, frame, mod, over=False, far=None):
        """Symbol text for target sp:addr through frame, used from module mod; with over, (text, the group to
        name when frame is not the label's own frame: a group's, or the label's segment's when that segment is in a
        group; else None). far='insn': the target of a far call or jump, which takes no public less a distance."""
        key, d = self.target(sp, addr, frame)
        if d == 0 and self.label_c[key].module != mod and (mod, sp, addr) in self.own_targets:
            key = self.own_label(sp, addr, mod, self.own_targets[(mod, sp, addr)]) or key
        name = self.label_of[key]
        c = self.label_c[key]
        if c.module != mod and c.module in self.obj_publics and name not in self.obj_publics[c.module]:
            k2, d2 = self.via_public(sp, addr, frame, key, d)
            if d2 >= 0 or far != 'insn':
                key, d = k2, d2
            name = self.label_of[key]
        if self.label_c[key].module != mod:
            self.externs[mod][name] = key
            self.publics.add(name)
        text = name if d == 0 else '%s%+d' % (name, d)
        if not over:
            return text
        g = None
        c = self.label_c[key]
        if sp == 'r' and frame is not None and c.frame != frame:
            g = next((g for g, f in self.gframe.items() if f == frame), None)
            if g is not None:
                self.need_group[mod].add(g)
            elif self.frames.get(c.seg) == frame:        # a group's member through its own segment's frame
                g = c.seg
                self.need_seg[mod].add(g)
        return text, g

    def own_label(self, sp, addr, mod, seg):
        """The label in library module mod's own segment seg at sp:addr, its start or its end, for a fixup of mod's
        object that names that segment, or None. C0's bdata@, InitEnd, ExitStart and ExitEnd are its empty _BSS,
        _INITEND_, _EXIT_ and _EXITEND_, at the first byte of the game's _BSS, where the game module holds the label
        owner() gives: the reference stays inside C0, as in its object, so that a C module can take the game
        module's place (docs/97-phase3.md WP5) without a label at that byte."""
        cs = self._own.get(sp, ())
        j = bisect.bisect_right(self._own_start.get(sp, ()), addr) - 1
        mine = None
        while j >= 0 and cs[j].end >= addr:
            if cs[j].module == mod and cs[j].seg == seg:
                mine = cs[j]
                break
            j -= 1
        if mine is None:
            return None
        key = (sp, addr, id(mine))
        if key not in self.label_of:
            name = '%s_%s' % (self.auto_name(sp, addr, mine, 'd' if mine.group == 'DGROUP' else 'c'),
                              seg.strip('_').lower())
            self.label_of[key] = self.unique(name)
            self.label_c[key] = mine
        return key

    def via_public(self, sp, addr, frame, key, d):
        """(label key, distance) for a target inside a library module that its object has no public at, used from
        another module (EOB1's INTRO.EXE and EOB.EXE patch the int 21h in C0's exit): its nearest public before it
        in that piece, else the first after it, plus the distance; the object can then take the module's place."""
        c = self.label_c[key]
        sites = self.pub_sites.get(id(c), ())
        best = next((x for x in reversed(sites) if x[0] <= addr), None) or (sites[0] if sites else None)
        if best is None:
            return key, d
        k2, d2 = self.target(sp, best[0], frame)
        if d2 or self.label_of[k2] != best[1] or self.label_c[k2] is not c:
            return key, d
        self.report['references through a library public'] += 1
        return k2, addr - best[0]

    def data_field(self, fv, mod):
        """A field as data: dw, or dd for a far pointer; one written as a public less a distance gets two words
        (dd would put the distance's sign into the segment word, which the linker adds the frame to)."""
        if fv[0] != 'far':
            return 'dw ' + self.field_text(fv, mod)
        text = self.field_text(fv, mod, far='data')
        if '-' in text:
            return 'dw offset %s, seg %s' % (text, text.split('-')[0])
        return 'dd ' + text

    def field_text(self, fv, mod, far='insn'):
        kind = fv[0]
        if kind == 'off':
            text, g = self.ref(fv[2], fv[3], fv[4], mod, over=True)
            if len(fv) > 5:                                     # a target less a little (x6_fields)
                text += '%+d' % fv[5]
            return 'offset ' + ('%s:' % g if g else '') + text
        if kind == 'far':
            sp, addr = fv[2]
            fr = None
            if sp == 'r':
                c = self.owner('r', addr)
                fr = c.frame if c is not None else None
            return self.ref(sp, addr, fr, mod, far=far)
        if kind == 'seg':
            return self.seg_name(fv[2], mod, fv[3] if len(fv) > 3 else None)
        raise EmitError(kind)

    def seg_name(self, value, mod, entry=None):
        """Name for a segment value; entry: the segment-table entry an overlay's segment word names (a group's
        first member stands for the group)."""
        if entry is not None:
            for g, ms in self.groups.items():
                present = [s for s in self.seg_order if s in ms and s in self.seg_start]
                if present and present[0] == entry:
                    self.need_group[mod].add(g)
                    return g
            self.need_seg[mod].add(entry)
            return entry
        for g, f in self.gframe.items():
            if f == value:
                self.need_group[mod].add(g)
                return g
        for s, f in self.frames.items():
            if f == value and s in self.seg_start:
                self.need_seg[mod].add(s)
                return s
        raise EmitError('segment value %04x is no segment or group' % value)

    def mem_text(self, sp, ins, o, mod, size=True):
        raw = ins.raw
        seg = SEGREG.get(o.mem.segment) or ('ss' if o.mem.base == X.X86_REG_BP else 'ds')
        parts = []
        if o.mem.base:
            parts.append(REGNAME[o.mem.base])
        if o.mem.index:
            parts.append(REGNAME[o.mem.index])
        dtext = None
        if raw.disp_size:
            fv = self.fields.get((sp, ins.off + raw.disp_offset))
            if fv is not None and fv[0] == 'off':
                dtext, g = self.ref(fv[2], fv[3], fv[4], mod, over=True)
                if len(fv) > 5:                  # a target less a little (x6_fields)
                    dtext += '%+d' % fv[5]
                if g is not None:                # the frame of a group: an ASSUME around the instruction
                    self.assume.append((seg, g))
        disp = o.mem.disp
        s = '+'.join(parts)
        if dtext is not None:
            s = (s + '+' + dtext) if s else dtext
        elif disp or not parts:
            if parts:
                if raw.disp_size == 2 and disp >= 0x8000:
                    disp -= 0x10000
                s += ('-' + num(-disp)) if disp < 0 else ('+' + num(disp))
            else:
                s = num(disp & 0xFFFF)
        sz = ''
        if size:
            n = o.size
            if ins.id in (X.X86_INS_LES, X.X86_INS_LDS, X.X86_INS_LCALL, X.X86_INS_LJMP):
                n = 4
            sz = SIZE.get(n, 'byte') + ' ptr '
        return '%s%s:[%s]' % (sz, seg, s)

    def render_insn(self, sp, ins, mod):
        """MASM text of an instruction, or None when it must be written as bytes."""
        raw = ins.raw
        b = bytes(raw.bytes)
        k = 0
        segpre = None
        while k < len(b) and b[k] in PREFIXES:
            if b[k] in PREFIX_SEG:
                if segpre is not None:
                    return None
                segpre = PREFIX_SEG[b[k]]
            k += 1
        op = b[k]
        if op in OPS186:
            self.uses186.add(mod)
        words = raw.mnemonic.split()
        base = words[-1]
        ops = raw.operands
        if base in STRING_OPS or base == 'xlatb':
            if 0xF2 in b[:k] and base[:4] not in ('cmps', 'scas'):
                return None                      # REPNE on a string op that ignores it: UASM refuses it
            if segpre is None:
                words[-1] = RENAME.get(base, base)
                return ' '.join(words)
            # a segment override on the source operand: MASM's operand form
            stem, size = (base[:-1], 'byte' if base.endswith('b') else 'word') if base != 'xlatb' else ('xlat', 'byte')
            src = '%s ptr %s:[%s]' % (size, segpre, 'bx' if stem == 'xlat' else 'si')
            dst = '%s ptr es:[di]' % size
            ops_text = {'lods': src, 'xlat': src, 'movs': dst + ', ' + src, 'cmps': src + ', ' + dst,
                        'outs': 'dx, ' + src}.get(stem)
            if ops_text is None:
                return None
            return ' '.join(words[:-1] + [stem, ops_text])
        if segpre is not None and not any(o.type == X.X86_OP_MEM for o in ops):
            return None
        if base in ('aam', 'aad'):
            return base if b[k + 1:k + 2] == b'\x0a' else None
        if op in REL8 or op in REL16:
            cs = self.cs_of[(sp, ins.off)]
            t = ops[0].imm & 0xFFFF
            addr = cs * 16 + t if sp == 'r' else t
            name = self.ref(sp, addr, cs if sp == 'r' else None, mod)
            if op == 0xE8:
                return 'call near ptr ' + name
            if op == 0xE9:
                return 'jmp near ptr ' + name
            if op == 0xEB:
                return 'jmp short ' + name
            return '%s %s' % (base, name)
        if op in (0x9A, 0xEA):
            fv = self.fields.get((sp, ins.off + k + 1))
            if fv is None or fv[0] != 'far':
                return None
            return '%s far ptr %s' % ('call' if op == 0x9A else 'jmp', self.field_text(fv, mod))
        mn = RENAME.get(base, base)
        if len(words) > 1:
            mn = ' '.join(words[:-1] + [mn])
        texts = []
        for o in ops:
            if o.type == X.X86_OP_REG:
                if o.reg not in REGNAME:
                    return None
                texts.append(REGNAME[o.reg])
            elif o.type == X.X86_OP_MEM:
                texts.append(self.mem_text(sp, ins, o, mod, size=ins.id != X.X86_INS_LEA))
            elif o.type == X.X86_OP_IMM:
                fv = self.fields.get((sp, ins.off + raw.imm_offset)) if raw.imm_size == 2 else None
                if fv is not None and fv[0] in ('off', 'seg'):
                    texts.append(self.field_text(fv, mod))
                else:
                    v = o.imm & ((1 << (8 * (o.size or raw.imm_size or 2))) - 1)
                    e = self.equs.get((sp, ins.off))
                    if e is not None and e[1] == v:         # an equ row: the immediate by its name (WP14)
                        self.equ_used[mod][e[0]] = v
                        texts.append(e[0])
                    else:
                        texts.append(num(v))
        if self.assume and ins.id == X.X86_INS_LEA:
            return None                          # LEA ignores the ASSUME: the bytes, the field as offset G:x
        alt = self.alt.get((sp, ins.off))
        if alt == 'swap' and len(texts) == 2:
            texts.reverse()
        if alt == 'iw' and len(texts) == 2:
            self.uses_inc.add(mod)
            return 'iw %s, <%s>, <%s>' % (mn, texts[0], texts[1])
        return mn + (' ' + ', '.join(texts) if texts else '')

    def fields_in(self, sp, a, b):
        return [(at, self.fields[(sp, at)]) for at in range(a, b) if (sp, at) in self.fields]

    def render_raw(self, sp, off, size, mod, rel=None):
        """db/dw lines for bytes space:off..off+size with the symbolic fields kept; rel: (position, size, target
        text) of a branch displacement."""
        data = self.p.space_bytes(sp)
        out, k, buf = [], off, []
        flist = dict(self.fields_in(sp, off, off + size))

        def flush():
            if buf:
                out.append('db ' + ', '.join(num(x) for x in buf))
                del buf[:]
        while k < off + size:
            fv = flist.get(k)
            if fv is not None and k + fv[1] <= off + size:
                flush()
                out.append(self.data_field(fv, mod))
                k += fv[1]
                continue
            if rel is not None and k == rel[0]:
                flush()
                out.append('%s %s-($+%d)' % ('db' if rel[1] == 1 else 'dw', rel[2], rel[1]))
                k += rel[1]
                continue
            buf.append(data[k])
            k += 1
        flush()
        return out

    def insn_lines(self, sp, ins, mod):
        txt = None
        if self.alt.get((sp, ins.off)) != 'raw':
            self.assume = []
            txt = self.render_insn(sp, ins, mod)
        where = self.p.fmt(sp, ins.off)
        if txt is not None:
            body = ['    %-48s; %s' % (txt, where)]
            if (sp, ins.off) in self.variants:
                body = self.variant_lines(self.variants[(sp, ins.off)], txt, where, body)
            return (['ASSUME %s:%s' % a for a in self.assume] + body +
                    ['ASSUME %s:NOTHING' % s for s, _g in self.assume])
        if (sp, ins.off) in self.variants:
            self.notes.append('variant at %s not written: the instruction is written as bytes' % where)
        self.report['instructions as bytes'] += 1
        raw = ins.raw
        b = bytes(raw.bytes)
        rel = None
        k = 0
        while b[k] in PREFIXES:
            k += 1
        if b[k] in REL8 or b[k] in REL16:
            cs = self.cs_of[(sp, ins.off)]
            t = raw.operands[0].imm & 0xFFFF
            addr = cs * 16 + t if sp == 'r' else t
            n = 1 if b[k] in REL8 else 2
            rel = (ins.off + ins.size - n, n, self.ref(sp, addr, cs if sp == 'r' else None, mod))
        lines = self.render_raw(sp, ins.off, ins.size, mod, rel)
        text = ('%s %s' % (raw.mnemonic, raw.op_str)).strip()
        out = ['    %-48s; %s %s' % (lines[0], where, text)]
        out += ['    %s' % x for x in lines[1:]]
        return out

    def variant_lines(self, var, txt, where, body):
        """The instruction of a release built from the same source (Y5), under its switch: the variant row's mnemonic
        with the original's operands. Its comment starts with the switch, so the round trip's listing ignores it."""
        ops = txt.split(None, 1)[1] if ' ' in txt else ''
        out = []
        for k, (name, mnem, why) in enumerate(var):
            out += ['%s %s' % ('IFDEF' if k == 0 else 'ELSEIFDEF', name),
                    '    %-48s; %s %s: %s' % (('%s %s' % (mnem, ops)).strip(), name, where, why)]
            self.report['variant switches'] += 1
        return out + ['ELSE'] + body + ['ENDIF']

    def data_lines(self, sp, a, b, uninit=False):
        """Plain bytes a..b: strings, zero runs, hex."""
        if uninit:
            return ['    db %s dup(?)' % num(b - a)]
        data = self.p.space_bytes(sp)
        out, k = [], a

        def text_run(i):
            t = i
            while t < b and 0x20 <= data[t] < 0x7F and data[t] != 0x27:
                t += 1
            return t - i
        while k < b:
            z = k
            while z < b and data[z] == 0:
                z += 1
            if z - k >= 8:
                out.append('    db %s dup(0)' % num(z - k))
                k = z
                continue
            n = text_run(k)
            if n >= 4:
                out.append("    db '%s'" % data[k:k + n].decode('ascii'))
                k += n
                continue
            line = []
            e = k
            while e < b and len(line) < 16:
                if e > k and (text_run(e) >= 4 or (e + 8 <= b and not any(data[e:e + 8]))):
                    break
                line.append(data[e])
                e += 1
            out.append('    db ' + ', '.join(num(x) for x in line))
            k = e
        return out

    def render_contrib(self, c):
        """Source lines of one contribution."""
        sp, mod = c.space, c.module
        code = c.kind in ('code', 'lib')
        out = []
        k = c.start
        while k < c.end:
            ins = self.insn_at.get((sp, k)) if code else None
            if ins is not None and k + ins.size <= c.end:
                out += [(k, x) for x in self.insn_lines(sp, ins, mod)]
                k += ins.size
                continue
            fv = self.fields.get((sp, k))
            if fv is not None and k + fv[1] <= c.end:
                out.append((k, '    %-48s; %s' % (self.data_field(fv, mod), self.p.fmt(sp, k))))
                k += fv[1]
                continue
            e = k + 1
            while e < c.end and (sp, e) not in self.fields and not (code and (sp, e) in self.insn_at) \
                    and e not in self.breaks[id(c)] and e != c.file_end:
                e += 1
            tail = c.file_end is not None and k >= c.file_end
            out += [(k, x) for x in self.data_lines(sp, k, e, c.uninit or tail)]
            k = e
        return out

    def label_lines(self, c, lines):
        """Insert the contribution's labels (known once every module has been written) before their lines."""
        labels = collections.defaultdict(list)
        for key, name in self.label_of.items():
            if self.label_c[key] is c:
                labels[key[1]].append(name)
        taken = set(self.label_of.values())
        for k, name in self.lib_aliases.get(id(c), ()):
            if name not in taken and labels.get(k):             # the object's other public at a label: the
                labels[k].append(name)                          # shifted builds' C links by it (LDIV@, F_LDIV@)
        notes = {k: t for (sp, k), t in self.comments.items() if sp == c.space and c.start <= k < c.end}
        out, seen = [], set()
        pad_at = self.driver_pad_at() if c.space == 'r' else None
        end_at = self.driver_end() if c.space == 'r' else None
        for k, line in lines:
            if k not in seen:
                seen.add(k)
                if k == pad_at and k != c.start:                # a driver's padding, after its slot table
                    out += self.pad_lines('PAD16', 16)
                if k == end_at:                                 # the timing twin's, before the driver's end
                    out += self.pad_lines('TWIN16', 16, '?')
                out += ['; ' + t for t in notes.pop(k, ())]     # comment rows (WP14)
                for name in sorted(labels.pop(k, ())):
                    code = c.kind in ('code', 'lib') and (c.space, k) in self.insn_at
                    out.append('%s:' % name if code else '%s label byte' % name)
            out.append(line)
        if c.end == end_at and c.end not in seen:
            out += self.pad_lines('TWIN16', 16, '?')
        for name in sorted(labels.pop(c.end, ())):
            out.append('%s label byte' % name)
        if labels or notes:
            return None, sorted(set(labels) | set(notes))
        return out, None

    # -- modules -----------------------------------------------------------------------------------------------
    def render(self):
        """{file name: text}. Data runs break at every label; labels created while writing (targets seen for the
        first time) may fall inside a run written before, so the bodies are written again until they are stable."""
        self.breaks = collections.defaultdict(set)
        pad_at = self.driver_pad_at()
        for c in (c for cs in self.modules.values() for c in cs):
            if pad_at is not None and c.space == 'r' and c.start < pad_at < c.end:
                self.breaks[id(c)].add(pad_at)             # a data run ends where the driver's padding goes
        lib_externs = {e for h in self.lib + getattr(self, 'lib_only', []) + ([self.c0] if self.c0 else [])
                       for e in h.mod.externs[1:]}
        for _ in range(4):
            self.externs = collections.defaultdict(dict)
            self.publics = {self.label_of[k] for keys in self.entry_labels.values() for k in keys}
            self.publics |= {n for n in self.label_of.values() if n in lib_externs}   # what library objects import
            self.need_group = collections.defaultdict(set)
            self.need_seg = collections.defaultdict(set)
            self.uses186 = set()
            self.uses_inc = set()
            self.equ_used = collections.defaultdict(dict)
            self.report['instructions as bytes'] = 0
            self.report.pop('variant switches', None)
            self.report.pop('references through a library public', None)
            bodies = {m: [(c, self.render_contrib(c)) for c in cs] for m, cs in self.modules.items()}
            missing = False
            self.bodies = {}
            for m, parts in bodies.items():
                out = []
                for c, lines in parts:
                    res, miss = self.label_lines(c, lines)
                    if miss:
                        self.breaks[id(c)].update(miss)
                        missing = True
                    out.append((c, res))
                self.bodies[m] = out
            if not missing:
                break
        else:
            raise EmitError('labels inside data runs could not be placed')
        return collections.OrderedDict((m + '.asm', self.module_text(m)) for m in self.modules)

    def module_text(self, m):
        p = self.p
        out = ['; %s, module %s' % (p.name, m),
               '; Generated by tools/build/emit.py from the analysis database (SHA-1 %s). Do not edit:' % self.sha1,
               '; change derived/re/%s/ (hints.tsv, names.tsv) and generate again.' % self.game_dir,
               '', '.186' if m in self.uses186 else '.8086', 'OPTION OFFSET:GROUP', 'OPTION NOLJMP']
        if m in self.uses_inc:
            out.append('INCLUDE eob86.inc')
        out.append('')
        equ = self.equ_used.get(m, {})
        for name in sorted(equ):                            # the immediates that equ rows name (WP14)
            out.append('%-24s equ %s' % (name, num(equ[name])))
        if equ:
            out.append('')
        own = [c.seg for c, _l in self.bodies[m]]
        declared = list(own)
        for g in sorted(self.need_group[m]):
            if not any(s in declared for s in self.groups[g]):
                declared.append(self.groups[g][0])
        for s in sorted(self.need_seg[m]):
            if s not in declared:
                declared.append(s)
        aligns = {c.seg: c.align for c, _l in self.bodies[m]}
        mi = self.objects.index(m)
        for s in declared:
            # a segment only referred to: an empty piece, which TLINK aligns too; linked before the segment's first
            # piece it takes that piece's alignment (the segment starts where it would), after it none
            if s not in aligns and s in self.seg_first:
                fi, fal = self.seg_first[s]
                aligns[s] = fal if mi < fi else 1
        for s in self.seg_order:
            if s in declared:
                cls, comb = self.segdefs[s]
                out.append("%s SEGMENT %s %s '%s'" % (s, ALIGN[aligns.get(s, 1)], COMBINE.get(comb, 'PUBLIC'), cls))
                out.append('%s ENDS' % s)
        for g, ms in self.groups.items():
            mine = [s for s in self.seg_order if s in ms and s in declared]
            if mine:
                out.append('%s GROUP %s' % (g, ', '.join(mine)))
        out.append('ASSUME NOTHING')
        out.append('')
        ext = self.externs.get(m, {})
        for name in sorted(ext):
            key = ext[name]
            c = self.label_c[key]
            typ = 'NEAR' if c.kind in ('code', 'lib') and (key[0], key[1]) in self.insn_at else 'BYTE'
            out.append('EXTRN %s:%s' % (name, typ))
        mine = sorted(n for key, n in self.label_of.items() if self.label_c[key].module == m and n in self.publics)
        taken = set(self.label_of.values())
        mine += sorted(n for c, _l in self.bodies[m] for k, n in self.lib_aliases.get(id(c), ())
                       if n not in taken and any(self.label_c[key] is c and key[1] == k for key in self.label_of))
        for name in mine:
            out.append('PUBLIC %s' % name)
        if ext or mine:
            out.append('')
        for c, lines in self.bodies[m]:
            out.append('%s SEGMENT' % c.seg)
            out.append('; %s, %d bytes' % (self.where(c), c.end - c.start))
            pad = self.pad_switch(c)
            if pad:
                out += self.pad_lines(*pad)
            out += lines
            out.append('%s ENDS' % c.seg)
            out.append('')
        entry = ''
        if self.entry is not None and self.label_c[self.entry[0]].module == m:
            entry = ' ' + self.label_of[self.entry[0]]
        out.append('END' + entry)
        return '\n'.join(out) + '\n'

    def pad_switch(self, c):
        """(switch, bytes) of the padding a shiftable build puts at the start of contribution c (docs/96 §4, WP7):
        PAD16 before every code module and overlay, PAD2 before the game's data in DGROUP (after C0's), or None.
        Padding is never executed. A driver keeps its entry jump and slot table at offset 0: its PAD16 follows the
        table (driver_pad_at), inside the contribution when the table does not end it."""
        if c.module.startswith('@') or c.start == c.end:
            return None
        if self.p.kind == 'driver':
            return ('PAD16', 16) if c.space == 'r' and c.start == self.driver_pad_at() else None
        if c.kind in ('code', 'lib') and c.cls.endswith('CODE'):
            return 'PAD16', 16
        first = min((d for d in self.contribs if getattr(d, 'origin', d.module) == 'dgroup' and d.group == 'DGROUP'
                     and d.kind == 'data' and d.start < d.end), key=lambda d: d.start, default=None)
        if c.group == 'DGROUP' and c.kind == 'data' and c is first:
            return 'PAD2', 2
        return None

    def driver_pad_at(self):
        """A driver's padding address: the end of its slot table (3 + 4 per slot), else None."""
        if self.p.kind != 'driver':
            return None
        for sp, site, base, count, tgts in self.a.tables:
            if sp == 'r' and site == 0 and base == 3 and tgts is None:
                return 3 + 4 * count
        return None

    def driver_end(self):
        """A driver's end, the label its init returns in BX as its size in paragraphs (offsets.py's driver init
        rule; the link routine it returns in AX lies below): the game loads the driver into a heap block of
        64,000 bytes and shrinks the block to that size. None outside a driver."""
        if self.p.kind != 'driver':
            return None
        vs = [v for kind, sp, _at, v, cls, rule in self.o.rows
              if kind == 'imm' and sp == 'r' and cls == 'offset' and rule.startswith('driver init')]
        return max(vs) if vs else None

    @staticmethod
    def pad_lines(name, size, fill='0'):
        what = 'padding (shiftable builds)' if name != 'TWIN16' else 'the timing twin: the end the init reports moves'
        return ['IFDEF %s' % name, '    %-48s; %s' % ('db %d dup(%s)' % (size, fill), what), 'ENDIF']

    def where(self, c):
        if c.space != 'r':
            return '%s:%04x-%04x' % (c.space, c.start, c.end)
        return '%04x:%04x-%04x' % (c.frame, c.start - c.frame * 16, c.end - c.frame * 16)

    def linkmap(self):
        p = self.p
        ovl_seg = set(self.overlay_segs.values())
        segs = []
        for s in self.seg_order:
            if s in ovl_seg:
                continue
            e = {'name': s, 'class': self.segdefs[s][0], 'start': self.seg_start[s]}
            if s in self.stub_segs:
                e['generated'] = 'stub'
            elif s == '_EXEINFO_' and p.kind == 'fbov':
                e['generated'] = 'exeinfo'
                e['group'] = '_OVRGROUP_'
            segs.append(e)
        relocs = []
        for off, seg in p.reloc_order:
            lin = seg * 16 + off
            c = self.containing('r', lin)
            if c is None or not c.start <= lin < c.end:
                raise EmitError('relocation %04x:%04x outside every module' % (seg, off))
            relocs.append([c.module, c.seg, lin - c.start])
        lfarlc = struct.unpack_from('<H', p.data, 0x18)[0]
        hdr = {'signature': p.data[0x1C:lfarlc].rstrip(b'\0').hex(), 'maxalloc': p.maxalloc}
        if lfarlc != 0x3E:
            hdr['lfarlc'] = lfarlc
        if p.hdr != align_up(lfarlc + 4 * len(p.relocs), 512):
            hdr['header_size'] = p.hdr
        out = {'output': p.name, 'kind': p.kind, 'objects': [m + '.obj' for m in self.objects if m in self.modules],
               'segments': segs, 'relocs': relocs, 'header': hdr, 'trim': p.kind != 'fbov'}
        if p.kind == 'fbov':
            out['overlays'] = self.overlay_map()
            out['exeinfo'] = self.exeinfo_trailer.hex()
        pad_at = self.driver_pad_at()
        c = self.containing('r', pad_at) if pad_at is not None else None
        if c is not None and c.start < pad_at:       # padding inside a piece, not at its start: for lockstep.py
            out['pads'] = [[c.module, c.seg, pad_at - c.start, 'PAD16', 16]]
        lo = self.lib_objects()
        if lo:
            out['libobjects'] = lo
        return out

    def lib_objects(self):
        """{module: [library path from the repository, module name, offset of its THEADR]} of every module that is one
        library object, segment for segment (Y6: build.py --lib original links that object in its place). A module
        is one when each of the object's segments with bytes is a contribution of the module of the same length and
        the module has no other: the matched modules, C0, the data-only ones; not a module whose code libmatch did
        not match (EOB2's OVRMAN) or whose data stayed in the game's module."""
        if not self.lib:
            return {}
        paths = {os.path.basename(x).upper(): x for x in libmatch.default_libs(self.p, libmatch.guess_compiler(self.p))}
        out = {}
        for h in self.lib + [h for h in self.lib_only if all(h is not x for x in self.lib)]:
            m = self._libname(h)
            path = paths.get(h.lib.upper())
            if m not in self.modules or path is None:
                continue
            have = collections.Counter((c.seg, c.end - c.start) for c in self.modules[m] if c.end > c.start)
            want = collections.Counter((sg.name, sg.length) for sg in h.mod.segments[1:] if sg.length)
            if have != want:
                if h in self.lib:
                    self.notes.append('library module %s kept as source: its object has %s, the module %s' % (
                        m, sorted(want - have), sorted(have - want)))
                continue
            out[m] = [os.path.relpath(path, ROOT).replace(os.sep, '/'), h.mod.name, h.mod.offset]
        return out

    def overlay_map(self):
        """Per overlay, in file order: its segment, its stub, the entry labels in stub order, the overlay fixups in
        the file's order (TLINK's, no rule known) and the paragraphs left free after it (no rule known either:
        TLINK reserves 0 to 10 more than the code and fixups need)."""
        p = self.p
        out = []
        ovls = self.ovls
        for k, o in enumerate(ovls):
            seg = self.overlay_segs[o.space]
            stub = next(s for s, sp in self.stub_segs.items() if sp == o.space)
            fix = []
            for at in o.fixups:                  # file order
                c = self.containing(o.space, at)
                fix.append([c.module, c.seg, at - c.start])
            end = o.code_off + len(o.code) + 2 * len(o.fixups)
            nxt = ovls[k + 1].code_off if k + 1 < len(ovls) else p.ovr_size
            pad = nxt - align_up(end, 16)
            if pad < 0 or pad % 16:
                raise EmitError('overlay %s: next at %x, its end %x' % (seg, nxt, end))
            out.append({'segment': seg, 'stub': stub,
                        'entries': [self.label_of[key] for key in self.entry_labels[o.space]],
                        'fixups': fix, 'pad': pad})
        return out

    # -- the game's modules (docs/97-phase3.md WP8) --------------------------------------------------------------
    def split_modules(self):
        """hints.tsv rows 'module<TAB>addr<TAB>name<TAB>evidence' cut the game's code and data into the modules the
        original was linked from. Each row starts a piece owned by module name at addr; it runs to the next row's
        address or to the end of the contribution it lies in. One module's pieces in several segments (its code,
        _DATA, _BSS) make one source file, linked where its first piece in link order was: TLINK puts a module's data
        after the data of the modules linked before it, so a module's data must follow theirs in the image, which
        place() checks. The rows only rename and cut: segments stay, and alignments, except that a piece of _DATA or
        _BSS at an even address is word aligned, as the compilers' modules are: a C module whose data is one byte
        shorter than its data file (the alignment gap the file ends with) then leaves the next module where it was."""
        rows = []
        for h in self.a.hints or ():
            if h[0] == 'module' and len(h) >= 3:
                key = self.addr(h[1])
                if key is None:
                    raise EmitError('module row %s: no such address' % h[1])
                rows.append((key, h[2]))
        if not rows:
            return
        libmods = {self._libname(h) for h in self.lib + getattr(self, 'lib_only', [])} | {'startup'}

        def game(c):
            return not c.module.startswith('@') and c.module not in libmods

        for (sp, at), name in sorted(rows):
            c = next((d for d in self.contribs if d.space == sp and d.start <= at < d.end and game(d)), None)
            if c is None:
                c = next((d for d in self.contribs if d.space == sp and d.start == at and game(d)), None)
            if c is None:
                raise EmitError('module row %s:%05x (%s): not in a game module' % (sp, at, name))
            origin = getattr(c, 'origin', c.module)
            if at > c.start:
                d = copy.copy(c)
                d.start, c.end = at, at
                if c.file_end is not None:
                    if c.file_end <= at:
                        d.uninit, d.file_end, c.file_end = True, None, None
                    else:
                        d.file_end = c.file_end
                        c.file_end = None
                self.contribs.insert(self.contribs.index(c) + 1, d)
                c = d
            c.origin = origin
            c.module = name
            if sp == 'r' and c.seg in ('_DATA', '_BSS') and not at & 1:
                c.align = 2                     # a C module's data and BSS are word aligned (place() checks)
        new = []
        for m in self.objects:
            pieces = sorted((c for c in self.contribs if getattr(c, 'origin', None) == m),
                            key=lambda c: (c.space != 'r', c.start))
            names = [c.module for c in pieces]
            if any(c.module == m for c in self.contribs):
                names.insert(0, m)
            for n in names or [m]:
                if n not in new:
                    new.append(n)
        self.objects = [m for m in new if any(c.module == m for c in self.contribs) or m not in self.modules]
        self._drop_gaps()
        self.objects = [m for m in self.objects if any(c.module == m for c in self.contribs) or m not in self.modules]
        self.objects = self._piece_order(self.objects)
        self.place()
        self.report['game modules from module rows'] = len({n for _k, n in rows})

    def _drop_gaps(self):
        """A piece the rows leave to a data module that is only the alignment gap before the next module's piece
        (one zero byte at an odd address): the linker writes it, as TLINK did when it aligned that module's data."""
        img = self.p.space_bytes('r')
        for c in list(self.contribs):
            if c.space != 'r' or c.kind == 'code' or c.start is None or c.end - c.start != 1 or not c.start & 1:
                continue
            if getattr(c, 'origin', c.module) != c.module or (not c.uninit and img[c.start]):
                continue
            if any(getattr(d, 'origin', None) == c.module and d.seg == c.seg and d.space == 'r' and d.start == c.end
                   for d in self.contribs):
                self.contribs.remove(c)

    def _piece_order(self, objects):
        """The object order with each module moved before the ones whose pieces follow its own in a segment: the
        overlays' code lies apart, so only their data says where TLINK had them (tools/dec/datapart.py). A module's
        data file <module>_d goes right after the module."""
        def base(m):
            return m[:-2] if m.endswith('_d') and m[:-2] in objects else m

        after = set()
        by_seg = collections.defaultdict(list)
        for c in self.contribs:
            if c.space == 'r' and c.start is not None and c.end >= c.start and c.module in objects:
                by_seg[c.seg].append(c)         # an empty piece too: OVRHALT's _DATA, before EOB2's library's
        for cs in by_seg.values():
            cs.sort(key=lambda c: (c.start, c.end > c.start))
            for a, b in zip(cs, cs[1:]):
                if base(a.module) != base(b.module):
                    after.add((base(a.module), base(b.module)))
        order = [m for m in objects if base(m) == m]
        for _round in range(len(order) ** 2):
            pos = {m: i for i, m in enumerate(order)}
            bad = sorted((pos[b], a) for a, b in after if pos[a] > pos[b])
            if not bad:
                data = {base(m): m for m in objects if base(m) != m}
                return [x for m in order for x in ([m, data[m]] if m in data else [m])]
            at, a = bad[0]
            order.remove(a)
            order.insert(at, a)
        raise EmitError('module rows: no object order puts every module piece where the image has it')

    def run(self):
        self.layout()
        self.prepare()
        self.split_modules()
        self.assign_labels()
        return self.render()

    # -- round trip --------------------------------------------------------------------------------------------
    def masks(self, sp, ins):
        """Byte positions of an instruction whose value the assembler or linker sets: symbolic fields and branch
        displacements."""
        m = set()
        for at, fv in self.fields_in(sp, ins.off, ins.off + ins.size):
            m.update(range(at - ins.off, at - ins.off + fv[1]))
        b = bytes(ins.raw.bytes)
        k = 0
        while b[k] in PREFIXES:
            k += 1
        if b[k] in REL8:
            m.add(ins.size - 1)
        elif b[k] in REL16:
            m.update((ins.size - 2, ins.size - 1))
        return m

    def compare(self, m, objpath, lst_text):
        """Round trip of module m: ([(space, off)] of instructions the assembler encoded otherwise, [errors]).

        The object's segment data is compared with the original bytes, symbolic fields and branch displacements
        masked. The listing gives each instruction's offset where its line carries one (macro lines do not): the
        first instruction found away from its place follows one whose length differs, the one before it."""
        segs = {s.name: s for s in omf.read(objpath)[0].segments[1:]}
        where = {self.p.fmt(sp, off): (sp, off) for (sp, off) in self.insn_at}
        lst_off = {}
        for line in lst_text.splitlines():
            mt = re.match(r'^([0-9A-F]{8})  [0-9A-F]*\s+(.*?);\s*(\S+)', line)
            if mt and mt.group(3) in where and (not re.match(r'\s*d[bwd]\s', mt.group(2))
                                                 or self.alt.get(where[mt.group(3)]) == 'raw'):
                lst_off.setdefault(where[mt.group(3)], int(mt.group(1), 16))
        bad, errors = [], []
        for c in self.modules[m]:
            if c.start == c.end or c.uninit:
                continue
            seg = segs.get(c.seg)
            if seg is None:
                errors.append('%s: no segment %s in the object' % (m, c.seg))
                continue
            got, orig = seg.data, self.p.space_bytes(c.space)
            mask = set()
            for at, fv in self.fields_in(c.space, c.start, c.end):
                mask.update(range(at, at + fv[1]))
            covered = set()
            prev, delta = None, 0
            for off in sorted(o for (sp, o) in self.insn_at if sp == c.space and c.start <= o < c.end):
                ins = self.insn_at[(c.space, off)]
                if off + ins.size > c.end:
                    continue
                rel = off - c.start
                lo = lst_off.get((c.space, off))
                if lo is not None and lo - rel != delta:
                    if prev is not None and (c.space, prev) not in bad:
                        bad.append((c.space, prev))
                    delta = lo - rel
                covered.update(range(off, off + ins.size))
                msk = self.masks(c.space, ins)
                if any(rel + delta + i >= len(got) or got[rel + delta + i] != orig[off + i]
                       for i in range(ins.size) if i not in msk) and (c.space, off) not in bad:
                    bad.append((c.space, off))
                prev = off
            if delta:
                continue
            if seg.length != c.end - c.start:
                if prev is not None and not bad:
                    bad.append((c.space, prev))
                errors.append('%s %s: %d bytes, the original %d' % (m, c.seg, seg.length, c.end - c.start))
                continue
            for k in range(c.start, c.end if c.file_end is None else c.file_end):
                if k not in covered and k not in mask and got[k - c.start] != orig[k]:
                    errors.append('%s %s: data differs at %s' % (m, c.seg, self.p.fmt(c.space, k)))
                    break
        return bad, errors


def assemble(src, objdir, defines=()):
    """Assemble one module, with the switches in defines set (PAD16, PAD2): (ok, object, listing text, messages)."""
    os.makedirs(objdir, exist_ok=True)
    name = os.path.splitext(os.path.basename(src))[0]
    obj = os.path.join(objdir, name + '.obj')
    lst = os.path.join(objdir, name + '.lst')
    for f in (obj, lst):
        if os.path.exists(f):
            os.remove(f)
    r = subprocess.run([UASM, '-nologo', '-omf', '-Cp', '-Zm', '-I' + HERE] + ['-D' + d for d in defines] +
                       ['-Fl=' + lst, '-Fo=' + obj, src], capture_output=True, text=True)
    msg = (r.stdout + r.stderr).strip()
    text = ''
    if os.path.exists(lst):
        with open(lst, encoding='latin-1') as fh:
            text = fh.read()
    return r.returncode == 0 and os.path.exists(obj), obj, text, msg


def next_form(e, key):
    """The next way to write an instruction the assembler encoded otherwise: swapped register operands, the
    16-bit immediate macro, the original bytes."""
    ins = e.insn_at[key]
    cur = e.alt.get(key)
    ops = ins.raw.operands
    b = bytes(ins.raw.bytes)
    k = 0
    while b[k] in PREFIXES:
        k += 1
    forms = []
    if len(ops) == 2 and all(o.type == X.X86_OP_REG for o in ops):
        forms.append('swap')
    if ins.raw.imm_size == 2 and (b[k] == 0x81 or b[k] in (0x05, 0x0D, 0x15, 0x1D, 0x25, 0x2D, 0x35, 0x3D)):
        forms.append('iw')
    forms.append('raw')
    if cur == 'raw':
        raise EmitError('%s: still differs written as its bytes (%s %s)' % (
            e.p.fmt(*key), ins.raw.mnemonic, ins.raw.op_str))
    return forms[forms.index(cur) + 1] if cur in forms else forms[0]


def write_files(files, outdir):
    os.makedirs(outdir, exist_ok=True)
    for old in glob.glob(os.path.join(outdir, '*.asm')):
        if os.path.basename(old) not in files:
            os.remove(old)
    for name, text in files.items():
        with open(os.path.join(outdir, name), 'w', encoding='utf-8', newline='\n') as fh:
            fh.write(text)


def generate(path, outdir=None, objdir=None, unsure='const', verify=True, rounds=8, log=print):
    """Emit one program, assemble it and repeat with the original bytes for what the assembler encodes otherwise.
    Returns the emitter (files, lmap, outdir, objdir)."""
    e = Emitter(path, unsure)
    e.outdir = outdir or os.path.join(ASM_DIR, *e.game_dir.split('/'))
    e.objdir = objdir or os.path.join(OBJ_DIR, *e.game_dir.split('/'))
    last = {}
    for rnd in range(rounds):
        files = e.run() if rnd == 0 else e.render()
        e.files = files
        write_files(files, e.outdir)
        if not verify:
            break
        bad_all, errors, data_errors = [], [], []
        for m in e.modules:
            if last.get(m, (None,))[0] != files[m + '.asm']:
                ok, obj, lst, msg = assemble(os.path.join(e.outdir, m + '.asm'), e.objdir)
                if not ok:
                    errors.append('%s: %s' % (m, msg))
                    continue
                last[m] = (files[m + '.asm'],) + e.compare(m, obj, lst)
            bad, derr = last[m][1:]
            bad_all += bad
            data_errors += derr
        if errors:
            raise EmitError('assembler errors:\n' + '\n'.join(errors))
        if not bad_all:
            if data_errors:
                raise EmitError('round trip:\n' + '\n'.join(data_errors))
            break
        for key in bad_all:
            e.alt[key] = next_form(e, key)
        log('%s: round %d, %d instructions encoded otherwise%s' % (e.p.name, rnd + 1, len(bad_all), ''.join(
            ' %s(%s)' % (e.p.fmt(*k), e.alt[k]) for k in bad_all[:8]) if rnd else ''))
    else:
        raise EmitError('round trip did not converge')
    e.lmap = e.linkmap()
    with open(os.path.join(e.outdir, 'linkmap.json'), 'w', encoding='utf-8', newline='\n') as fh:
        json.dump(e.lmap, fh, indent=1)
        fh.write('\n')
    with open(os.path.join(e.outdir, 'report.txt'), 'w', encoding='utf-8', newline='\n') as fh:
        fh.write(report_text(e))
    write_labels(e, os.path.join(e.objdir, 'labels.tsv'))
    return e


def write_labels(e, path):
    """Every label of the generated source with its place (tools/dec/objdiff.py reads it, docs/97-phase3.md WP2):
    name, module, segment, space, address in the space (linear in the load image, else in the overlay), offset in
    the module's piece, and whether an instruction starts there. The first line gives DGROUP's frame."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    rows = []
    for key, name in e.label_of.items():
        sp, addr = key[0], key[1]
        c = e.label_c[key]
        rows.append((sp != 'r', sp, addr, name, c.module, c.seg, addr - c.start, int((sp, addr) in e.insn_at)))
    rows.sort()
    with open(path, 'w', encoding='utf-8', newline='\n') as fh:
        fh.write('#dgroup\t%s\n' % ('%04x' % e.p.dgroup if e.p.dgroup is not None else '-'))
        for _o, sp, addr, name, mod, seg, off, insn in rows:
            fh.write('%s\t%s\t%s\t%s\t%x\t%x\t%d\n' % (name, mod, seg, sp, addr, off, insn))


def report_text(e):
    out = ['%s (SHA-1 %s): %d modules' % (e.p.name, e.sha1, len(e.modules))]
    for k, v in sorted(e.report.items()):
        out.append('  %-40s %d' % (k, v))
    if e.notes:
        out.append('notes:')
        out += ['  ' + n for n in e.notes]
    return '\n'.join(out) + '\n'


def main(argv):
    args = [x for x in argv if not x.startswith('--')]
    opt = lambda name: argv[argv.index(name) + 1] if name in argv else None
    for name in ('--out', '--obj', '--unsure'):
        if opt(name):
            args.remove(opt(name))
    for path in args:
        e = generate(path, opt('--out'), opt('--obj'), opt('--unsure') or 'const', '--no-verify' not in argv)
        print(report_text(e), end='')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
