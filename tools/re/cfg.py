# SPDX-License-Identifier: GPL-3.0-or-later
"""Recursive-descent disassembly and control-flow recovery (docs/94-phase1.md WP2, WP3).

Usage: python -I tools/re/cfg.py <program> [--hints hints.tsv] [--gaps] [--unresolved] [--indirect] [--conflicts]
                                         [--functions]

Starts from the known entries (program entry, overlay stub entries, driver slot table, hints, the routines in the
C0 startup/exit tables) and follows every
direct jump and call. Far calls and jumps take their segment from the relocation or overlay fixup under the segment
word; calls through an overlay stub entry continue in the overlay's code. Borland switch tables are decoded (WP3).
Everything else indirect is listed as unresolved.

Trust: functions reached from the roots are *trusted* and always committed. Far pointers found in data (a fixup with
an offset in front of it) are *candidates*: each is decoded on trial and kept only when it decodes cleanly (8086
only, no overlap, stays in its segment); functions it calls are candidates too. When trusted code later needs bytes
a candidate holds, the candidate is evicted with the candidates only it called.

Non-returning functions: a call to one ends the flow. They are found by fixpoint: run, collect the functions none of
whose paths reaches a return, run again with that set, until it no longer grows. DOS exit (INT 21h with AH 4Ch or
00h) also ends the flow.

Byte classes per space: unknown, insn (first byte), body (other bytes of an instruction), table (switch or slot
table), pad (alignment filler), data (data inside code; why[space] keeps the evidence, DATA_WHY), lib (unreached
bytes of a matched library module: byte-identical with the original object, linked from it, not decoded further).

Gaps (docs/94-phase1.md WP5): when nothing else is left, unknown bytes are resolved by rules in this order:
  * code fragments: a gap right after an instruction that does not fall into it (jmp, ret, a call that never
    returns) whose bytes decode linearly into plausible 8086 code ending exactly at the gap end: dead compiler code
    ('break' after 'return') and functions nothing calls (assembler modules link whole);
  * plain 'cs:[disp]' operands mark their size; offsets loaded into a register and used through CS ('cs:[bx]',
    'xlat cs:', DS = CS for the call) mark the gap they start;
  * indexed 'cs:[bx+disp]' operands mark from disp up to the next classified byte (provisional: 'extent');
  * then fillers: 90h runs are padding, zero runs and terminated strings are data, a gap with data on both sides is
    data, and what lies inside a library module is lib.
"""
import collections, glob, hashlib, os, re, struct, sys
from capstone import Cs, CS_ARCH_X86, CS_MODE_16
from capstone import x86_const as X

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from image import Program
import libmatch
import drivers
import flow

HINTS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'derived', 're')

UNKNOWN, INSN, BODY, TABLE, PAD, DATA, LIB = range(7)
CLASS_NAMES = ('unknown', 'insn', 'body', 'table', 'pad', 'data', 'lib')
# evidence for a data byte: a cs: operand of its size; an indexed cs: operand up to the next classified byte; an
# offset loaded and used through CS; a gap between data; zero fill; a terminated string; a hint; a gap no flow
# enters that does not decode as plausible code
DATA_WHY = ('', 'ref', 'extent', 'offset', 'between', 'zero', 'string', 'hint', 'unreached')
# (a DS-relative operand where DS = CS counts as a cs: operand: 'ref' or 'extent')
PREFIXES = (0x26, 0x2E, 0x36, 0x3E)

COND = {X.X86_INS_JA, X.X86_INS_JAE, X.X86_INS_JB, X.X86_INS_JBE, X.X86_INS_JCXZ, X.X86_INS_JE, X.X86_INS_JG,
        X.X86_INS_JGE, X.X86_INS_JL, X.X86_INS_JLE, X.X86_INS_JNE, X.X86_INS_JNO, X.X86_INS_JNP, X.X86_INS_JNS,
        X.X86_INS_JO, X.X86_INS_JP, X.X86_INS_JS, X.X86_INS_LOOP, X.X86_INS_LOOPE, X.X86_INS_LOOPNE}
RETURNS = {X.X86_INS_RET, X.X86_INS_RETF, X.X86_INS_IRET}
WORD_REG = {X.X86_REG_AL: X.X86_REG_AX, X.X86_REG_BL: X.X86_REG_BX, X.X86_REG_CL: X.X86_REG_CX,
            X.X86_REG_DL: X.X86_REG_DX}
ROOTS = {'entry', 'stub', 'slot', 'hint', 'init'}


class Insn:
    __slots__ = ('off', 'size', 'id', 'text', 'raw')

    def __init__(self, off, size, iid, text, raw):
        self.off, self.size, self.id, self.text, self.raw = off, size, iid, text, raw


class Function:
    def __init__(self, space, entry, cs, trusted):
        self.space, self.entry, self.cs = space, entry, cs
        self.key = (space, entry)
        self.trusted = trusted                  # reached from a root through direct flow
        self.sources = set()                    # how it was found: entry, stub, slot, hint, dataptr, near, far
        self.callers = set()                    # keys of functions that call it directly
        self.insns = set()                      # instruction offsets it owns in its space
        self.calls = set()                      # (site, callee key)
        self.tables = []                        # (site, base, count, targets, kind)
        self.unresolved = []                    # (site, text)
        self.resolved = []                      # (site, kind, [target text]): indirect sites with a target set
        self.may_return = False
        self.done = False
        self.limit = None                       # gap fragments: (start, end) the code must stay in


# Borland RTL publics that never return although the code they share returns for other callers (__exit(code,
# quick, dontexit) returns to _cexit/_c_exit): exit, _exit, abort, _terminate.
LIB_NORETURN = {'_exit', '__exit', '_abort', '__terminate'}
# Publics in library code segments that are data words, not routines: C0's DGROUP@ (DGROUP's segment, read as
# cs:[DGROUP@]) and __MMODEL (the memory model word).
LIB_DATA = {'DGROUP@', '__MMODEL'}


def not_8086(raw):
    """True for an instruction encoding that needs a 186 or later (or an FPU)."""
    k = 0
    while k < len(raw) and raw[k] in (0x26, 0x2E, 0x36, 0x3E, 0xF0, 0xF2, 0xF3):
        k += 1
    op = raw[k] if k < len(raw) else 0
    return op in (0x0F, 0x60, 0x61, 0x62, 0x63, 0xC0, 0xC1, 0xC8, 0xC9, 0xD6, 0xF1) or 0x64 <= op <= 0x6F \
        or 0xD8 <= op <= 0xDF


class Prefix:
    """A segment prefix byte jumped over: code enters at the next byte from elsewhere and falls in here with the
    prefix (EOB1 1d8c:000f). Stands in for a capstone instruction of size 1."""
    id = X.X86_INS_INVALID
    operands = ()
    imm_offset = imm_size = 0

    def __init__(self, b):
        self.bytes = bytes([b])
        self.size = 1
        self.mnemonic, self.op_str = {0x26: 'es:', 0x2E: 'cs:', 0x36: 'ss:', 0x3E: 'ds:'}[b], '(prefix)'


class Analysis:
    def __init__(self, prog, hints=None, noreturn=(), lib=()):
        self.p = prog
        self.lib = list(lib)                              # libmatch.Hit: library modules found in the program
        self.names = {}                                   # function key -> name (library publics)
        self.md = Cs(CS_ARCH_X86, CS_MODE_16)
        self.md.detail = True
        self.hints = hints or []
        self.noreturn = set(noreturn)
        self.cls = {sp: bytearray(len(prog.space_bytes(sp))) for sp in prog.spaces()}
        self.why = {sp: bytearray(len(prog.space_bytes(sp))) for sp in prog.spaces()}  # DATA_WHY index per byte
        self.insn = {sp: {} for sp in prog.spaces()}     # off -> Insn (committed)
        self.ends = {sp: {} for sp in prog.spaces()}     # insn end -> insn start (linear predecessor)
        self.owner = {sp: {} for sp in prog.spaces()}    # insn off -> function key
        self.succ = {sp: {} for sp in prog.spaces()}     # insn off -> [successor offsets in the same space]
        self.rets = {sp: set() for sp in prog.spaces()}  # insn offs that leave the function returning
        self.funcs = {}                                   # key -> Function
        self.queue = collections.deque()                  # trusted functions to decode
        self.trial_queue = collections.deque()            # candidates
        self.tried = set()                                # candidate keys already tried
        self.retry = set()                                # gap fragments given a second try
        self.jtabs = {}                                   # (space, base) -> targets of an unbounded cs: table
        self.rejected = []                                # (key, first problem)
        self.conflicts = []                               # (space, off, text) inside trusted code
        self.notes = []                                   # (space, off, text) 186+ instructions in trusted code
        self.externals = []                               # (space, site, text) far targets outside the program
        self.tables = []                                  # (space, site, base, count, targets) driver slot table
        self.init_targets = {0: [], 1: []}                # C0 _INIT_/_EXIT_ routines by call type (near, far)
        self.init_records = []                            # (start, end, C0's code segment) of the _INIT_/_EXIT_ tables
        self.init_walker = None                           # (space, start, end) of the C0 module
        self.cache = {}

    # -- decoding ----------------------------------------------------------------------------------------------
    def decode(self, space, off, cs):
        """The instruction at space:off, decoded at IP = off - cs * 16 (resident) or off (overlay)."""
        key = (space, off)
        ins = self.cache.get(key)
        if ins:
            return ins
        b = self.p.space_bytes(space)
        ip = off - cs * 16 if space == 'r' else off
        for i in self.md.disasm(b[off:off + 16], ip, count=1):
            ins = self.cache[key] = Insn(off, i.size, i.id, '%s %s' % (i.mnemonic, i.op_str), i)
            return ins
        return None

    # -- functions ---------------------------------------------------------------------------------------------
    def add_function(self, space, off, cs, source, trusted, caller=None):
        key = (space, off)
        f = self.funcs.get(key)
        if f is None:
            if not trusted and key in self.tried:
                return None
            f = self.funcs[key] = Function(space, off, cs, trusted)
            if not trusted:
                self.tried.add(key)
            (self.queue if trusted else self.trial_queue).append(f)
        elif trusted and not f.trusted:
            self.trust(f)
        f.sources.add(source)
        if caller is not None:
            f.callers.add(caller)
        return key

    def trust(self, f):
        """A candidate turned out to be reached from trusted code: so are its callees."""
        stack = [f]
        while stack:
            g = stack.pop()
            if g.trusted:
                continue
            g.trusted = True
            stack.extend(self.funcs[k] for _s, k in g.calls if k in self.funcs)

    def far_target(self, seg, off):
        """(space, offset, cs) for a far code address, or None when it is not code of this program."""
        p = self.p
        st = p.stub_target(seg, off)
        if st:
            return st[0], st[1], seg
        if seg in p.code_segments:
            a, b = p.code_segments[seg]
            lin = seg * 16 + off
            if a <= lin < b:
                return 'r', lin, seg
        return None

    def parse_addr(self, s):
        """(space, offset in the space, segment) of 'seg:off', 'oNNNN:off' (an overlay) or 'DGROUP:off'."""
        a, b = s.split(':')
        if a.startswith('o'):
            return a, int(b, 16), int(a[1:], 16)
        seg = self.p.dgroup if a.upper() == 'DGROUP' else int(a, 16)
        return 'r', seg * 16 + int(b, 16), seg

    def seed(self):
        p = self.p
        if p.kind == 'driver':
            self.add_function('r', 0, 0, 'entry', True)
            self.driver_slots()
        else:
            self.add_function('r', p.cs * 16 + p.ip, p.cs, 'entry', True)
        for ovl in p.overlays.values():
            for e in ovl.entries:
                self.add_function(ovl.space, e, ovl.stub, 'stub', True)
        for h in self.hints:
            if h[0] == 'entry':
                space, off, cs = self.parse_addr(h[1])
                self.add_function(space, off, cs, 'hint', True)
            elif h[0] == 'data':                        # data<TAB>addr<TAB>length<TAB>evidence
                space, off, _cs = self.parse_addr(h[1])
                self.mark_data(space, off, off + int(h[2], 0), 'hint')
        for h in self.lib:                              # library publics: candidates with names
            cs = p.code_seg_of(h.off) if h.space == 'r' else int(h.space[1:], 16)
            for off, name in h.seg.publics:
                key = (h.space, h.off + off)
                self.names.setdefault(key, name)
                if name in LIB_NORETURN:
                    self.noreturn.add(key)
                if name not in LIB_DATA:
                    self.add_function(h.space, h.off + off, cs, 'lib', False)
            if h.mod.name.upper().startswith('C0'):
                self.startup_tables(h)

    def startup_tables(self, h):
        """Routines C0 calls before main and after exit: the _INIT_ and _EXIT_ tables (#pragma startup/exit, RTL
        and overlay manager initialisation). C0 loads DS with the tables' group ('mov ax, seg': IGROUP/EGROUP in
        TC++ 1.00, DGROUP in BC++ 2.0) and walks 6-byte records {calltype 0 near / 1 far, priority, offset,
        segment} from table start to end; near routines are in C0's code segment. The addresses come from C0's
        own fixups: the group is the segment fixup nearest before the table start."""
        p, img = self.p, self.p.image
        word = lambda at: struct.unpack_from('<H', img, h.off + at)[0]
        fx = sorted((fat, loc, name) for fat, loc, _rel, (_kind, name, _disp) in h.seg.fixups)
        at = {name: fat for fat, loc, name in fx if loc == 1}
        cs = p.code_seg_of(h.off)
        for a, b in (('_INIT_', '_INITEND_'), ('_EXIT_', '_EXITEND_')):
            frame = [fat for fat, loc, _n in fx if loc == 2 and fat < at.get(a, -1)]
            if not frame or b not in at:
                continue
            base = word(frame[-1]) * 16
            lo, hi = base + word(at[a]), base + word(at[b])
            if hi <= len(img):
                self.cls['r'][lo:hi] = bytes([TABLE]) * (hi - lo)
                self.init_records.append((lo, hi, cs))
            for k in range(lo, hi, 6):
                kind, off = img[k], struct.unpack_from('<H', img, k + 2)[0]
                if kind == 0:
                    t = ('r', cs * 16 + off, cs)
                elif kind == 1 and k + 4 in p.relocs:
                    t = self.far_target(p.relocs[k + 4], off)
                else:
                    continue
                if t:
                    self.add_function(*t, 'init', True)
                    self.init_targets[kind].append(self.p.fmt(t[0], t[1], t[2] if t[0] == 'r' else None))
            self.init_walker = (h.space, h.off, h.end)

    def driver_slots(self):
        """Driver module: 'JMP init' then far pointers at offset 3 (docs/20 §4). Exported slots are relocated
        pointers to the driver's own code; imported slots are null until the game links them."""
        img = self.p.image
        k = 3
        while k + 4 <= len(img) and ((k + 2) in self.p.relocs or img[k:k + 4] == bytes(4)):
            if (k + 2) in self.p.relocs:
                self.add_function('r', struct.unpack_from('<H', img, k)[0], 0, 'slot', False)  # code or data
            self.cls['r'][k:k + 4] = bytes([TABLE]) * 4
            k += 4
        self.tables.append(('r', 0, 3, (k - 3) // 4, None))

    # -- descent -----------------------------------------------------------------------------------------------
    def run(self):
        self.seed()
        while True:
            while self.queue or self.trial_queue:
                fn = self.queue.popleft() if self.queue else self.trial_queue.popleft()
                if self.funcs.get(fn.key) is fn and not fn.done:
                    self.walk(fn)
            if self.data_pointers() or self.code_pointers() or self.int_vectors() or self.near_slots() \
                    or self.jump_tables() or self.offsets(data=False):
                continue
            if self.misplaced() or self.prologues():
                continue
            self.cs_data(indexed=False)
            self.offsets(data=True)
            if not self.gap_code():
                break
        self.slot_calls()
        self.pointer_calls()
        self.cs_data(indexed=True)
        self.fill()
        return self

    def slot_calls(self):
        """Far calls through the graphics driver link table (drivers.py, docs/20 §4). In a game: 'call far [m]' with
        m in the DGROUP table at slot k, DS = DGROUP, reaches export k of every driver next to it (or the game's own
        callback when slot k is an import). In a driver: 'call far cs:[3 + 4k]' on an import slot reaches the
        callback k of every game that links it."""
        p = self.p
        if p.kind == 'driver':
            games = drivers.games_near(p)
            dslots = drivers.slots(p)
            if not games:
                return
            lo, hi = 3, 3 + 4 * len(dslots)
            seg_ok = (X.X86_REG_CS,)
        else:
            lk = drivers.link(p)
            if lk is None:
                return
            base, drvs = lk
            lo, hi = base, base + 4 * len(drvs[0][2])
            seg_ok = (X.X86_REG_INVALID, X.X86_REG_DS, X.X86_REG_SS)
        dscs = {}
        for f in self.funcs.values():
            keep = []
            for site, text in f.unresolved:
                ins = self.insn[f.space].get(site)
                o = ins.raw.operands[0] if ins is not None and ins.raw.operands else None
                if o is None or ins.id not in (X.X86_INS_LCALL, X.X86_INS_LJMP) or o.type != X.X86_OP_MEM \
                        or o.mem.base or o.mem.index or o.mem.segment not in seg_ok:
                    keep.append((site, text))
                    continue
                m = o.mem.disp & 0xFFFF
                if p.kind != 'driver':
                    if f.space not in dscs:
                        dscs[f.space] = self.ds_cs(f.space)
                    if site in dscs[f.space]:
                        keep.append((site, text))
                        continue
                if not (lo <= m < hi) or (m - lo) % 4:
                    keep.append((site, text))
                    continue
                k = (m - lo) // 4
                tgts = []
                if p.kind == 'driver':
                    if dslots[k] is not None:                   # the driver's own export: never called so
                        keep.append((site, text))
                        continue
                    for name, g, gbase in games:
                        sp = drivers.game_slot(g, gbase, k)
                        if sp:
                            tgts.append('%s %04x:%04x' % (name, sp[0], sp[1]))
                else:
                    sp = drivers.game_slot(p, base, k)
                    if sp:
                        t = self.far_target(*sp)
                        tgts.append(p.fmt(t[0], t[1], t[2] if t[0] == 'r' else None) if t
                                    else '%04x:%04x' % sp)
                    else:
                        tgts = ['%s 0000:%04x' % (name, s[k]) for name, _d, s in drvs if s[k] is not None]
                if not tgts:
                    keep.append((site, text))
                    continue
                f.resolved.append((site, 'slot %d' % k, tgts))
            f.unresolved = keep

    def pointer_calls(self):
        """Indirect calls and jumps through code pointers in memory (flow.py), and C0's walk of the _INIT_/_EXIT_
        tables ('call far/near es:[bx+2]' inside C0: the table routines of that call type)."""
        if not any(f.unresolved for f in self.funcs.values()):
            return
        fl = flow.Flow(self)
        hinted = {}
        for h in self.hints:
            if h[0] == 'target':                        # target<TAB>site<TAB>t1,t2,...<TAB>evidence
                space, off, _cs = self.parse_addr(h[1])
                hinted[(space, off)] = [t.strip() for t in h[2].split(',')]
        for f in self.funcs.values():
            keep = []
            for site, text in f.unresolved:
                ins = self.insn[f.space][site]
                if (f.space, site) in hinted:
                    f.resolved.append((site, 'hint', hinted[(f.space, site)]))
                    continue
                w = self.init_walker
                if w and f.space == w[0] and w[1] <= site < w[2] and text.endswith('es:[bx + 2]'):
                    kind = 1 if ins.id == X.X86_INS_LCALL else 0
                    f.resolved.append((site, 'init table', list(self.init_targets[kind])))
                    continue
                r = fl.targets(f, site)
                if r and r[1]:
                    loc, _far = fl.site_location(f, site)
                    kind = 'pointer %s' % loc[0] + (' (address-taken)' if r[2] else '')
                    f.resolved.append((site, kind, r[0]))
                    continue
                keep.append((site, text))
            f.unresolved = keep

    def mark_data(self, space, a, b, why):
        c, w = self.cls[space], self.why[space]
        for k in range(a, b):
            if c[k] == UNKNOWN:
                c[k], w[k] = DATA, DATA_WHY.index(why)

    def ds_cs(self, space):
        """Instruction offsets where DS = CS: after 'push cs / pop ds' or 'mov reg, cs / mov ds, reg' in the same
        function, in address order, until DS is loaded otherwise (Westwood's assembler modules address their data
        in the code segment so); 'push ds ... pop ds' around another load restores it (a stack of the pushed
        words' DS = CS state). A function entered only by near calls, all made where DS = CS, starts with
        DS = CS (the sound driver's command routines, called from its dispatcher)."""
        insn = self.insn[space]
        funcs = [f for f in self.funcs.values() if f.space == space]
        sites = collections.defaultdict(list)           # callee key -> near call sites
        for f in funcs:
            for site, k in f.calls:
                sites[k].append(site)
        entry_on = set()
        while True:
            out = set()
            for f in funcs:
                on, prev, cs_regs, stack = f.key in entry_on, None, set(), []
                for off in sorted(f.insns):
                    ins = insn[off]
                    ops = ins.raw.operands
                    if on:
                        out.add(off)
                    if ins.id == X.X86_INS_PUSH:
                        stack.append(ins.text == 'push cs' or ins.text == 'push ds' and on)
                    elif ins.id == X.X86_INS_POP and ins.text != 'pop ds' and stack:
                        stack.pop()
                    elif ins.id == X.X86_INS_ADD and ins.text.startswith('add sp, ') and ops[1].type == X.X86_OP_IMM:
                        del stack[max(0, len(stack) - (ops[1].imm & 0xFFFF) // 2):]
                    if ins.id == X.X86_INS_MOV and len(ops) == 2 and ops[0].type == X.X86_OP_REG:
                        if ops[0].reg == X.X86_REG_DS:
                            on = ops[1].type == X.X86_OP_REG and ops[1].reg in cs_regs
                        elif ops[1].type == X.X86_OP_REG and ops[1].reg == X.X86_REG_CS:
                            cs_regs.add(ops[0].reg)
                        else:
                            cs_regs.discard(ops[0].reg)
                    elif ins.text == 'pop ds':
                        on = stack.pop() if stack else prev == 'push cs'
                    elif ins.id == X.X86_INS_LDS:
                        on = False
                    prev = ins.text
            new = {f.key for f in funcs if f.sources <= {'near', 'dead', 'gap'} and sites[f.key]
                   and all(s in out for s in sites[f.key])}
            if new <= entry_on:
                return out
            entry_on |= new

    def cs_data(self, indexed):
        """Data inside code: operands addressed through CS ('cs:[disp]', 'cs:[bx+disp]', or through DS where
        DS = CS). A plain operand marks its own size; an indexed one (indexed=True) marks from disp up to the next
        byte already classified."""
        self.data_refs = []
        for space in self.p.spaces():
            c = self.cls[space]
            dscs = self.ds_cs(space)
            for off, ins in sorted(self.insn[space].items()):
                for o in ins.raw.operands:
                    if o.type != X.X86_OP_MEM:
                        continue
                    if o.mem.segment != X.X86_REG_CS and not (
                            off in dscs and o.mem.segment in (X.X86_REG_INVALID, X.X86_REG_DS)
                            and o.mem.base != X.X86_REG_BP and (o.mem.disp or not (o.mem.base or o.mem.index))):
                        continue
                    f = self.funcs.get(self.owner[space][off])
                    cs = f.cs if f else 0
                    lo, hi = self.region(space, cs)
                    disp = o.mem.disp & 0xFFFF
                    at = cs * 16 + disp if space == 'r' else disp
                    if not (lo <= at < hi):
                        continue
                    self.data_refs.append((space, off, at))
                    if o.mem.base or o.mem.index:
                        if indexed:
                            end = at
                            while end < hi and c[end] == UNKNOWN:
                                end += 1
                            self.mark_data(space, at, end, 'extent')
                    else:
                        self.mark_data(space, at, min(at + max(o.size, 1), hi), 'ref')

    def region(self, space, cs):
        """(start, end) a near flow in this function may use: its code segment, or the whole overlay."""
        if space == 'r':
            return self.p.code_segments.get(cs, (0, 0))
        return 0, len(self.cls[space])

    def walk(self, fn):
        """Decode one function on trial; commit when clean or trusted, else drop it."""
        t = Trial(self, fn)
        t.run()
        if t.problems and not fn.trusted:
            self.drop(fn, t.problems[0])
            if fn.limit and t.problems[0][1] == 'flow leaves its gap' and fn.key not in self.retry:
                self.retry.add(fn.key)                  # may jump to a fragment decoded in the same round
                self.tried.discard(fn.key)
            return
        if fn.sources == {'dead'} and not fn.trusted and (len(t.insns) > 24 or not (t.joins or t.rets or t.dead)):
            self.drop(fn, 'dead code continuation does not rejoin its function')
            return
        self.commit(fn, t)

    def drop(self, fn, problem):
        del self.funcs[fn.key]
        self.rejected.append((fn.key, problem))
        for k in fn.callers:
            if k in self.funcs:
                self.funcs[k].calls = {(s, c) for s, c in self.funcs[k].calls if c != fn.key}

    def commit(self, fn, t):
        space = fn.space
        c = self.cls[space]
        fn.done = True
        if fn.trusted:                                  # make room: evict candidates in the way
            for off, ins in t.insns.items():
                for k in range(ins.size):
                    if c[off + k] in (INSN, BODY, TABLE):
                        self.evict_at(space, off + k)
            for _site, base, count, _tg, kind in t.tables:
                for k in range(2 * count if kind != 'search' else 4 * count):
                    if c[base + k] in (INSN, BODY):
                        self.evict_at(space, base + k)
        for off in sorted(t.insns):
            ins = t.insns[off]
            if any(c[off + k] != UNKNOWN for k in range(ins.size)):
                self.conflicts.append((space, off, '%s overlaps existing %s' % (
                    ins.text, CLASS_NAMES[max(c[off:off + ins.size])])))
                continue
            c[off] = INSN
            for k in range(1, ins.size):
                c[off + k] = BODY
            self.insn[space][off] = ins
            self.ends[space][off + ins.size] = off
            self.owner[space][off] = fn.key
            self.succ[space][off] = t.succ.get(off, [])
            if off in t.rets:
                self.rets[space].add(off)
            fn.insns.add(off)
        for tab in t.tables:
            site, base, count, tgts, kind = tab
            n = 2 * count if kind != 'search' else 4 * count
            if any(c[base + k] not in (UNKNOWN, TABLE) for k in range(n)):
                self.conflicts.append((space, base, 'table overlaps code'))
                continue
            c[base:base + n] = bytes([TABLE]) * n
            for k in range(n):
                self.owner[space][base + k] = fn.key
            fn.tables.append(tab)
        fn.unresolved.extend(t.unresolved)
        self.externals.extend((space, o, text) for o, text in t.externals)
        if fn.trusted:
            for o, text in t.problems:
                (self.notes if text.startswith('not 8086') else self.conflicts).append((space, o, text))
        for site, (sp, off, cs, source) in t.calls:
            fk = self.add_function(sp, off, cs, source, fn.trusted, caller=fn.key)
            if fk is not None:
                fn.calls.add((site, fk))
        for off in t.dead:                              # compiler code after a call that never returns
            if (space, off) not in self.funcs and self.cls[space][off] == UNKNOWN:
                self.add_function(space, off, fn.cs, 'dead', False)

    def evict_at(self, space, off):
        """Evict the candidate function owning the byte at space:off (and candidates only it called)."""
        k = off
        while k >= 0 and self.cls[space][k] == BODY:
            k -= 1
        key = self.owner[space].get(k) or self.owner[space].get(off)
        f = self.funcs.get(key)
        if f is None or f.trusted:
            return
        self.evict(f)

    def evict(self, f):
        if self.funcs.get(f.key) is not f:
            return
        space = f.space
        c = self.cls[space]
        for off in f.insns:
            ins = self.insn[space].pop(off)
            c[off:off + ins.size] = bytes(ins.size)
            self.ends[space].pop(off + ins.size, None)
            self.owner[space].pop(off, None)
            self.succ[space].pop(off, None)
            self.rets[space].discard(off)
        for _site, base, count, _tg, kind in f.tables:
            n = 2 * count if kind != 'search' else 4 * count
            c[base:base + n] = bytes(n)
            for k in range(n):
                self.owner[space].pop(base + k, None)
        self.drop(f, 'evicted by trusted code')
        for _site, k in f.calls:
            g = self.funcs.get(k)
            if g is None or g.trusted:
                continue
            g.callers.discard(f.key)
            if not g.callers and not (g.sources & (ROOTS | {'dataptr'})):
                self.evict(g)
                self.tried.discard(g.key)               # other code may still call it

    # -- far pointers in data ----------------------------------------------------------------------------------
    def data_pointers(self):
        """Far code pointers outside decoded code: a fixup whose word before it is an offset into a code
        segment or a stub entry. Returns the number of new candidates."""
        new = 0
        for space in self.p.spaces():
            c = self.cls[space]
            raw = self.p.space_bytes(space)
            for at in self.p.fixup_sites(space):
                if at < 2 or c[at] != UNKNOWN or c[at - 2] != UNKNOWN:
                    continue
                if space == 'r' and self.p.code_seg_of(at) is not None:
                    continue                                # inside a code segment: needs its instruction first
                t = self.far_target(self.p.resolve_fixup(space, at), struct.unpack_from('<H', raw, at - 2)[0])
                if t is not None and (t[0], t[1]) in self.funcs:
                    self.funcs[(t[0], t[1])].sources.add('dataptr')   # address taken (flow.address_taken)
                if t is None or (t[0], t[1]) in self.funcs:
                    continue
                if self.add_function(t[0], t[1], t[2], 'dataptr', False) is not None:
                    new += 1
        return new

    def int_vectors(self):
        """Handlers installed through a DOS or mouse call: 'mov dx, offset handler' in the instructions before
        INT 21h AH=25h (interrupt vector, DS:DX) or INT 33h AX=000Ch/0014h/0018h (mouse event handler, ES:DX).
        Trusted when that segment register is loaded from CS there ('mov reg,cs / mov sreg,reg' or 'push cs /
        pop sreg'), else a candidate (assembler routines that run with DS = CS throughout)."""
        new = 0
        for space in self.p.spaces():
            insn, ends = self.insn[space], self.ends[space]
            for off, ins in list(insn.items()):
                if ins.text not in ('int 0x21', 'int 0x33'):
                    continue
                f = self.funcs.get(self.owner[space].get(off))
                if f is None:
                    continue
                prev, k = [], off
                for _ in range(10):
                    k = ends.get(k)
                    if k is None:
                        break
                    prev.append(insn[k].text)
                if ins.text == 'int 0x21':
                    sreg = 'ds'
                    ok = any(t == 'mov ah, 0x25' or re.fullmatch(r'mov ax, 0x25[0-9a-f]{2}', t) for t in prev)
                else:
                    sreg = 'es'
                    ax = next((t for t in prev if t.startswith('mov ax, ')), None)
                    ok = ax in ('mov ax, 0xc', 'mov ax, 0x14', 'mov ax, 0x18')
                dx = next((t for t in prev if t.startswith('mov dx, ')), None)
                if not ok or dx is None or not dx[8:].startswith('0x') and not dx[8:].isdigit():
                    continue
                seg_cs = ('push cs' in prev and 'pop ' + sreg in prev) or any(
                    t.startswith('mov %s, ' % sreg) and ('mov %s, cs' % t[8:]) in prev for t in prev)
                v = int(dx[8:], 0) & 0xFFFF
                lo, hi = self.region(space, f.cs)
                at = f.cs * 16 + v if space == 'r' else v
                if lo <= at < hi and (space, at) not in self.funcs:
                    # segment = CS seen: trusted; otherwise (set earlier in the routine) a candidate
                    if self.add_function(space, at, f.cs, 'intvec', seg_cs) is not None:
                        new += 1
        return new

    def code_pointers(self):
        """Far code pointers built in code: 'mov reg/mem, seg f' (a fixup inside an instruction that is not a far
        call or jump) paired with the nearest 'mov reg/mem, offset f' within a few instructions before or after.
        Returns the number of new candidates."""
        new = 0
        for space in self.p.spaces():
            c, insn, ends = self.cls[space], self.insn[space], self.ends[space]
            raw = self.p.space_bytes(space)
            for at in self.p.fixup_sites(space):
                if c[at] != BODY:
                    continue
                k = at
                while c[k] == BODY:
                    k -= 1
                if raw[k] in (0x9A, 0xEA) or k not in insn:
                    continue
                seg = self.p.resolve_fixup(space, at)
                if seg not in self.p.code_segments and seg not in self.p.overlays:
                    continue
                for v in self._nearby_imms(insn, ends, k, 4):
                    t = self.far_target(seg, v)
                    if t is not None:
                        if (t[0], t[1]) in self.funcs:
                            self.funcs[(t[0], t[1])].sources.add('codeptr')   # address taken
                        elif self.add_function(t[0], t[1], t[2], 'codeptr', False) is not None:
                            new += 1
                        break
        return new

    @staticmethod
    def _mem_key(ins, o, prev):
        """Text key of a word memory operand, 'cs:[0x2c9]' for 'cs:[bx]' right after 'mov bx, 0x2c9'; ds: is the
        default and left out."""
        seg = '' if o.mem.segment in (X.X86_REG_INVALID, X.X86_REG_DS) else ins.raw.reg_name(o.mem.segment) + ':'
        if o.mem.base == X.X86_REG_BX and not o.mem.index and not o.mem.disp and prev is not None:
            po = prev.raw.operands
            if prev.id == X.X86_INS_MOV and len(po) == 2 and po[0].type == X.X86_OP_REG \
                    and po[0].reg == X.X86_REG_BX and po[1].type == X.X86_OP_IMM:
                return '%s[0x%x]' % (seg, po[1].imm & 0xFFFF)
        parts = [ins.raw.reg_name(r) for r in (o.mem.base, o.mem.index) if r]
        if o.mem.disp or not parts:
            parts.append('0x%x' % (o.mem.disp & 0xFFFF))
        return '%s[%s]' % (seg, ' + '.join(parts))

    def near_slots(self):
        """Near code pointers stored where an indirect call or jump reads them: the targets of 'call/jmp word ptr
        [m]' are the immediates stored to m ('mov word ptr [m], imm', or 'mov ax, imm / mov [m], ax') in the same
        code segment (in the same function when m is on the stack). Westwood's sound driver keeps its per-channel
        effect routines so, a decoder its next state ('jmp cs:[bx]' after 'mov bx, 2c9h'), and Borland's overlay
        manager its read routine in the overlay stub header (es:[18h]). Returns the number of new candidates."""
        reads = set()
        for f in self.funcs.values():
            for site, _text in f.unresolved:
                ins = self.insn[f.space].get(site)
                if ins is None or ins.id not in (X.X86_INS_CALL, X.X86_INS_JMP):
                    continue
                o = ins.raw.operands[0]
                if o.type != X.X86_OP_MEM or o.size != 2:
                    continue
                prev = self.insn[f.space].get(self.ends[f.space].get(site))
                k = self._mem_key(ins, o, prev)
                reads.add((f.space, f.cs, k, f.key if 'bp' in k else None))
        if not reads:
            return 0
        new = 0
        for space in self.p.spaces():
            insn, ends = self.insn[space], self.ends[space]
            for off, ins in insn.items():
                ops = ins.raw.operands
                if ins.id != X.X86_INS_MOV or len(ops) != 2 or ops[0].type != X.X86_OP_MEM or ops[0].size != 2:
                    continue
                prev = insn.get(ends.get(off))
                if ops[1].type == X.X86_OP_IMM:
                    v = ops[1].imm
                elif ops[1].type == X.X86_OP_REG and prev is not None and prev.id == X.X86_INS_MOV \
                        and prev.raw.operands[0].type == X.X86_OP_REG and prev.raw.operands[0].reg == ops[1].reg \
                        and prev.raw.operands[1].type == X.X86_OP_IMM:
                    v = prev.raw.operands[1].imm
                else:
                    continue
                f = self.funcs.get(self.owner[space].get(off))
                if f is None:
                    continue
                k = self._mem_key(ins, ops[0], None)
                if (space, f.cs, k, f.key if 'bp' in k else None) not in reads:
                    continue
                lo, hi = self.region(space, f.cs)
                t = (v & 0xFFFF) + (f.cs * 16 if space == 'r' else 0)
                if lo <= t < hi and (space, t) not in self.funcs and \
                        self.add_function(space, t, f.cs, 'nearptr', False) is not None:
                    new += 1
        return new

    def fragment(self, space, a, b, cs, falls):
        """Instructions of a plausible code fragment tiling [a, b) (plausible()) whose last instruction leaves the
        flow (jump, return, a call that never returns) or, with falls, runs into an instruction at b; else None."""
        run = self.plausible(space, a, b, cs)
        if not run:
            return None
        last = run[-1]
        ops = last.raw.operands
        if last.id in RETURNS or last.id in (X.X86_INS_JMP, X.X86_INS_LJMP) or falls and b in self.insn[space] \
                or last.id == X.X86_INS_CALL and ops and ops[0].type == X.X86_OP_IMM \
                and (space, (ops[0].imm & 0xFFFF) + (cs * 16 if space == 'r' else 0)) in self.noreturn:
            return run
        return None

    def jump_tables(self):
        """Tables of near targets in the code segment without a bound check: 'jmp/call word ptr cs:[si+table]', or
        through DS where DS = CS (the graphics drivers' line and pixel routines, indexed by a computed octant or
        mode; a key search 'mov di,keys / mov cx,N / repne scasb' then 'call [di+table]'). Entries are read from the
        table start while each lies on unknown bytes and points into the segment, at unknown bytes or an
        instruction start, outside the table, until the lowest target after it so far or, for a key search ('mov cx, N'
        before a 'repne scas' shortly before), N entries. The targets become candidates. Returns the number of new
        candidates."""
        new = 0
        dscs = {}
        for f in list(self.funcs.values()):
            if self.funcs.get(f.key) is not f or not f.unresolved:
                continue
            space, keep = f.space, []
            c, insn = self.cls[space], self.insn[space]
            raw = self.p.space_bytes(space)
            for site, text in f.unresolved:
                ins = insn.get(site)
                o = ins.raw.operands[0] if ins is not None and ins.raw.operands else None
                if ins is None or ins.id not in (X.X86_INS_JMP, X.X86_INS_CALL) or o.type != X.X86_OP_MEM \
                        or not (o.mem.base or o.mem.index) or o.mem.base == X.X86_REG_BP or o.size != 2:
                    keep.append((site, text))
                    continue
                if o.mem.segment != X.X86_REG_CS:
                    if space not in dscs:
                        dscs[space] = self.ds_cs(space)
                    if o.mem.segment not in (X.X86_REG_INVALID, X.X86_REG_DS) or site not in dscs[space]:
                        keep.append((site, text))
                        continue
                lo, hi = self.region(space, f.cs)
                base = (o.mem.disp & 0xFFFF) + (f.cs * 16 if space == 'r' else 0)
                tgts = self.jtabs.get((space, base))
                if tgts is None:
                    bound, k, scan = 64, site, False
                    for _ in range(8):
                        k = self.ends[space].get(k)
                        if k is None:
                            break
                        ops = insn[k].raw.operands
                        scan = scan or insn[k].text.startswith('repne scas')
                        if scan and insn[k].id == X.X86_INS_MOV and len(ops) == 2 and ops[0].type == X.X86_OP_REG \
                                and ops[0].reg == X.X86_REG_CX and ops[1].type == X.X86_OP_IMM:
                            bound = ops[1].imm & 0xFFFF
                            break
                    tgts = []
                    k = base
                    while k + 2 <= min([hi] + [t for t in tgts if t > base]) and len(tgts) < bound \
                            and c[k] == c[k + 1] == UNKNOWN:
                        t = struct.unpack_from('<H', raw, k)[0] + (f.cs * 16 if space == 'r' else 0)
                        if not (lo <= t < hi) or base <= t < k + 2 or c[t] not in (UNKNOWN, INSN):
                            break
                        tgts.append(t)
                        k += 2
                    if len(tgts) < 2:
                        keep.append((site, text))
                        continue
                    self.jtabs[(space, base)] = tgts
                    n = 2 * len(tgts)
                    c[base:base + n] = bytes([TABLE]) * n
                    for k in range(n):
                        self.owner[space][base + k] = f.key
                f.tables.append((site, base, len(tgts), tgts, 'cs'))
                for t in tgts:
                    if (space, t) not in self.funcs and t not in insn and \
                            self.add_function(space, t, f.cs, 'jtab', False) is not None:
                        new += 1
            f.unresolved = keep
        return new

    def plausible(self, space, a, b, cs, count=None):
        """Instructions decoded linearly from a that tile [a, b) exactly (or the first count of them) and look like
        compiled or assembled 8086 code: no 'add [bx+si],al' (00 00, zero fill), no 186+/FPU, far calls and jumps
        only with a fixup on their segment word, no hlt/int3/into/lock. Returns the instructions or None."""
        out, k = [], a
        while k < b and (count is None or len(out) < count):
            ins = self.decode(space, k, cs)
            if ins is None or k + ins.size > b or self.odd(space, ins, strict=True) \
                    or not_8086(self.p.space_bytes(space)[k:k + ins.size]):
                return None
            out.append(ins)
            k += ins.size
        return out

    def odd(self, space, ins, strict=False):
        """An instruction compiled or assembled DOS code does not contain: 'add [bx+si],al' (00 00, zero fill),
        a far call or jump without a fixup on its segment word, hlt, int3, into, lock, or I/O to an immediate port
        the PC does not have there (DMA 00h-0Fh, PIC 20h/21h, A0h/A1h, PIT 40h-43h, keyboard 60h-64h, CMOS 70h/71h,
        DMA pages 80h-8Fh, DMA 2 C0h-DFh), or a relocated segment word anywhere but in its immediate or far
        target. strict (linear decoding of gaps): nor an ALU operation on [bx+si]
        without displacement (ModRM 00h, 'or [bx+si],al'): one each in the decoded code of EOB1 and CHGEN, but what
        a table of small words decodes to."""
        raw = ins.raw.bytes
        k = 0
        while k < len(raw) - 1 and raw[k] in PREFIXES:
            k += 1
        op = raw[k]
        if raw[:2] == b'\x00\x00' or op in (0xF4, 0xCC, 0xCE, 0xF0):
            return True
        if strict and op < 0x40 and not op & 0xC4 and raw[k + 1:k + 2] == b'\x00':
            return True
        if op in (0x9A, 0xEA) and self.p.resolve_fixup(space, ins.off + k + 3) is None:
            return True
        for j in range(len(raw)):                       # a segment word may only be an immediate or a far target
            if self.p.resolve_fixup(space, ins.off + j) is not None and not (
                    j == ins.raw.imm_offset and (ins.raw.imm_size == 2 or op in (0x9A, 0xEA))):
                return True
        if op in (0xE4, 0xE5, 0xE6, 0xE7):
            port = raw[k + 1]
            return not (port < 0x10 or port in (0x20, 0x21, 0xA0, 0xA1, 0x70, 0x71) or 0x40 <= port <= 0x43
                        or 0x60 <= port <= 0x64 or 0x80 <= port <= 0x8F or 0xC0 <= port <= 0xDF)
        return False

    def offsets(self, data):
        """Near offsets into the own code segment loaded into a register: 'push cs / mov ax, off / push ax' (a far
        pointer cs:off passed on: an INT 24h handler for harderr(), or a buffer) is a code candidate when the bytes
        there decode plausibly, else data; 'mov bx/si/di/dx, off' is data when the register is used through CS
        within the next instructions ('cs:[bx]', 'xlat cs:', 'cs: lodsb') or DS is loaded from CS around it
        ('push cs / pop ds'). Only offsets into unknown bytes count; data runs to the next classified byte, and is
        marked (data=True) only once the code rules are done. Returns the number of new code candidates."""
        new = 0
        for space in self.p.spaces():
            c, insn, ends = self.cls[space], self.insn[space], self.ends[space]
            dscs = None
            for off, ins in list(insn.items()):
                ops = ins.raw.operands
                if ins.id != X.X86_INS_MOV or len(ops) != 2 or ops[0].type != X.X86_OP_REG \
                        or ops[1].type != X.X86_OP_IMM or ops[0].size != 2:
                    continue
                f = self.funcs.get(self.owner[space].get(off))
                if f is None:
                    continue
                lo, hi = self.region(space, f.cs)
                t = (ops[1].imm & 0xFFFF) + (f.cs * 16 if space == 'r' else 0)
                if not (lo <= t < hi) or c[t] != UNKNOWN:
                    continue
                reg = ops[0].reg
                before, k = [], off
                for _ in range(3):
                    k = ends.get(k)
                    if k is None:
                        break
                    before.append(insn[k])
                after, k = [], off + ins.size
                for _ in range(6):
                    if k not in insn:
                        break
                    after.append(insn[k])
                    k += insn[k].size
                texts = [i.text for i in before + after]
                if before and before[0].text == 'push cs' and after and after[0].id == X.X86_INS_PUSH \
                        and after[0].raw.operands[0].type == X.X86_OP_REG and after[0].raw.operands[0].reg == reg:
                    e = t
                    while e < hi and c[e] == UNKNOWN:
                        e += 1
                    if self.plausible(space, t, e, f.cs, count=4):
                        if not data and (space, t) not in self.funcs and \
                                self.add_function(space, t, f.cs, 'csptr', False) is not None:
                            new += 1
                    elif data:
                        self.mark_data(space, t, e, 'offset')
                    continue
                if not data or reg not in (X.X86_REG_BX, X.X86_REG_SI, X.X86_REG_DI, X.X86_REG_DX):
                    continue
                name = ins.raw.reg_name(reg)
                if dscs is None:
                    dscs = self.ds_cs(space)
                used = any(i.raw.bytes[:1] == b'\x2e' and (name in i.text or 'xlat' in i.text or 'lods' in i.text)
                           for i in after) or ('push cs' in texts and 'pop ds' in texts) or (
                    off in dscs and any(any(o.type == X.X86_OP_MEM and o.mem.base == reg
                                            and o.mem.segment in (X.X86_REG_INVALID, X.X86_REG_DS)
                                            for o in i.raw.operands) for i in after))
                if used:
                    e = t
                    while e < hi and c[e] == UNKNOWN:
                        e += 1
                    self.mark_data(space, t, e, 'offset')
        return new

    def gap_code(self):
        """Code fragments in gaps: a gap entered from no instruction (the one before it does not fall through:
        jmp, ret, a call that never returns; or data before it) whose bytes decode linearly and plausibly up to the
        gap end, the last instruction leaving the flow or falling into the code after the gap. Dead compiler code
        ('break' after 'return') and functions nothing calls. When the whole gap is not code, the pieces after its
        zero runs (two or more 00h, not a relocated word) are tried the same way, a piece that ends at a zero run
        ending with a jump or return. Returns the number of new candidates."""
        new = 0
        for space, a, b in self.code_ranges():
            c, ends, succ, insn = self.cls[space], self.ends[space], self.succ[space], self.insn[space]
            raw, fx = self.p.space_bytes(space), None
            for sp, s, e in self.gaps(space, a, b):
                prev = ends.get(s)
                pieces = []
                if not (prev is None and not (s > a and c[s - 1] in (DATA, TABLE)) or prev is not None
                        and s in succ.get(prev, ())):
                    pieces.append((s, e))
                if fx is None:
                    fx = set(self.p.fixup_sites(space))
                zeros = [(s + m.start(), s + m.end()) for m in re.finditer(rb'\x00{2,}', raw[s:e])
                         if not any(k in fx for k in range(s + m.start() - 1, s + m.end()))]
                for (_z0, z1), nxt in zip(zeros, zeros[1:] + [(e, e)]):
                    if z1 < nxt[0]:
                        pieces.append((z1, nxt[0]))
                cs = self.p.code_seg_of(s) if space == 'r' else int(space[1:], 16)
                for ps, pe in pieces:
                    if (space, ps) in self.tried or (space, ps) in self.funcs or set(raw[ps:pe]) == {0x90}:
                        continue                            # (90h runs are alignment: fill() makes them pad)
                    if not self.fragment(space, ps, pe, cs, falls=pe == e):
                        continue
                    k = self.add_function(space, ps, cs, 'gap', False)
                    if k is not None:
                        self.funcs[k].limit = (ps, pe)
                        new += 1
                        break
        return new

    def zero_runs(self):
        """Runs of two or more zero bytes in gaps are data ('add [bx+si],al' is never code here). A relocated
        segment word (a far call's segment 0000) is not part of a run."""
        for space, a, b in self.code_ranges():
            raw, fx = self.p.space_bytes(space), set(self.p.fixup_sites(space))
            for _sp, s, e in self.gaps(space, a, b):
                for m in re.finditer(rb'\x00{2,}', raw[s:e]):
                    k, end = s + m.start(), s + m.end()
                    while k < end:
                        if k in fx or k + 1 in fx:
                            k += 1
                            continue
                        j = k
                        while j < end and j not in fx:
                            j += 1
                        if j - k >= 2:
                            self.mark_data(space, k, j, 'zero')
                        k = j

    def fill(self):
        """Gaps nothing else explains: 90h runs are padding; strings (printable text ended by 00h, '$' or CR LF)
        and zero runs are data. A gap whose bytes do not decode as plausible code is data when it has data or a
        table on both sides ('between') or no flow enters it (data or a jump, return or non-returning call before
        it, nothing jumps into it: 'unreached'). Inside a library module a gap is lib first. Gaps that decode as
        code stay unknown, for a hint."""
        for space, a, b in self.code_ranges():
            c, raw = self.cls[space], self.p.space_bytes(space)
            for _sp, s, e in self.gaps(space, a, b):
                g = raw[s:e]
                if set(g) == {0x90}:
                    c[s:e] = bytes([PAD]) * (e - s)
                elif re.fullmatch(rb'(?:[\t\n\r\x20-\x7e]+(?:\x00+|\$))+', g) \
                        and sum(1 for x in g if 0x20 <= x < 0x7F) >= max(4, len(g) * 2 // 3):
                    self.mark_data(space, s, e, 'string')
        self.zero_runs()
        for space, a, b in self.code_ranges():
            c, ends, succ = self.cls[space], self.ends[space], self.succ[space]
            for _sp, s, e in self.gaps(space, a, b):
                prev = ends.get(s)
                cs = self.p.code_seg_of(s) if space == 'r' else int(space[1:], 16)
                if any(h.space == space and h.off <= s and e <= h.end for h in self.lib):
                    c[s:e] = bytes([LIB]) * (e - s)
                elif self.fragment(space, s, e, cs, falls=True):
                    pass                                    # could be code: left for a hint
                elif s > a and e < b and c[s - 1] in (DATA, TABLE) and c[e] in (DATA, TABLE):
                    self.mark_data(space, s, e, 'between')
                elif s > a and c[s - 1] in (DATA, TABLE) or prev is not None and s not in succ.get(prev, ()):
                    self.mark_data(space, s, e, 'unreached')

    @staticmethod
    def _nearby_imms(insn, ends, k, n):
        """16-bit immediates of 'mov' instructions around the one at k, nearest first."""
        before, after = [], []
        o = k
        for _ in range(n):
            o = ends.get(o)
            if o is None:
                break
            before.append(insn[o])
        o = k
        for _ in range(n):
            o = o + insn[o].size
            if o not in insn:
                break
            after.append(insn[o])
        out = []
        for pair in zip(before + [None] * n, after + [None] * n):
            for i in pair:
                if i is not None and i.id == X.X86_INS_MOV and len(i.raw.operands) == 2 \
                        and i.raw.operands[1].type == X.X86_OP_IMM and i.raw.operands[1].size == 2:
                    out.append(i.raw.operands[1].imm & 0xFFFF)
        return out

    def misplaced(self):
        """Far pointers are not always code entries: a 'dataptr' or 'codeptr' candidate whose entry falls inside an
        instruction of the short unknown run just before it (decoded linearly and plausibly from the run's start,
        which is a 'push bp / mov bp,sp' prologue or follows data) sits in the middle of a real function. It is
        evicted, and the run's start may be tried again (as a prologue or a gap fragment). Returns the number
        evicted."""
        n = 0
        for f in list(self.funcs.values()):
            if f.trusted or not f.sources <= {'dataptr', 'codeptr'} or self.funcs.get(f.key) is not f:
                continue
            space, e = f.key
            c = self.cls[space]
            s = e
            while s > 0 and e - s <= 32 and c[s - 1] == UNKNOWN:
                s -= 1
            if s == e or e - s > 32 or s == 0 or not (self.p.space_bytes(space)[s:s + 3] == b'\x55\x8b\xec'
                                                     or c[s - 1] in (DATA, TABLE)):
                continue
            run = self.plausible(space, s, e + 64, f.cs, count=16)
            if run and any(i.off < e < i.off + i.size for i in run):
                self.evict(f)
                self.tried.discard((space, s))
                n += 1
        return n

    def prologues(self):
        """Last resort: unknown bytes starting with 'push bp; mov bp,sp' become candidates ('prologue')."""
        new = 0
        for space, a, b in self.code_ranges():
            raw, c = self.p.space_bytes(space), self.cls[space]
            k = raw.find(b'\x55\x8b\xec', a, b)
            while k >= 0:
                if c[k] == UNKNOWN and (space, k) not in self.tried:
                    cs = self.p.code_seg_of(k) if space == 'r' else int(space[1:], 16)
                    if self.add_function(space, k, cs, 'prologue', False) is not None:
                        new += 1
                k = raw.find(b'\x55\x8b\xec', k + 1, b)
        return new

    # -- reports -----------------------------------------------------------------------------------------------
    def code_ranges(self):
        """[(space, start, end)] the bytes that must be classified (resident code segments, overlay code)."""
        out = [('r', a, b) for a, b in sorted(self.p.code_segments.values())]
        for ovl in self.p.overlays.values():
            out.append((ovl.space, 0, len(ovl.code)))
        return out

    def coverage(self):
        tot = collections.Counter()
        for space, a, b in self.code_ranges():
            tot.update(self.cls[space][a:b])
        return tot

    def gaps(self, *rng):
        """[(space, start, end)] unknown runs inside code ranges (or inside the one range given)."""
        out = []
        for space, a, b in (rng,) if rng else self.code_ranges():
            c = self.cls[space]
            k = a
            while k < b:
                if c[k] == UNKNOWN:
                    s = k
                    while k < b and c[k] == UNKNOWN:
                        k += 1
                    out.append((space, s, k))
                else:
                    k += 1
        return out

    def unresolved(self):
        return sorted((f.space, site, text) for f in self.funcs.values() for site, text in f.unresolved)

    def resolved(self):
        return sorted((f.space, site, kind, tgts) for f in self.funcs.values() for site, kind, tgts in f.resolved)

    def all_tables(self):
        """(space, site, address of the first target word, count, targets) of every switch and jump table. A search
        switch's case values come before its target words (case_values)."""
        return self.tables + [(f.space, site, base + 2 * count if kind == 'search' else base, count, tgts)
                              for f in self.funcs.values() for site, base, count, tgts, kind in f.tables]

    def case_values(self):
        """{(space, address)} of the case value words of the search switches."""
        return {(f.space, base + 2 * k) for f in self.funcs.values() for _site, base, count, _t, kind in f.tables
                if kind == 'search' for k in range(count)}


class Trial:
    """One function decoded tentatively: instructions, calls, tables and problems; nothing is committed."""

    def __init__(self, a, fn):
        self.a, self.fn = a, fn
        self.insns, self.ends = {}, {}
        self.calls, self.tables, self.unresolved, self.externals, self.problems = [], [], [], [], []
        self.succ, self.rets = {}, set()
        self.dead = []                                  # fall-through offsets after calls that do not return
        self.joins = 0                                  # paths that ended by joining committed code

    def get(self, off):
        return self.insns.get(off) or self.a.insn[self.fn.space].get(off)

    def back(self, off, n):
        """Up to n instructions decoded linearly before off (nearest first)."""
        out = []
        gends = self.a.ends[self.fn.space]
        while len(out) < n:
            prev = self.ends.get(off, gends.get(off))
            if prev is None:
                break
            off = prev
            out.append(self.get(off))
        return out

    def dos_exit(self, ins):
        """INT 21h with AH = 4Ch or 00h loaded just before it."""
        for pr in self.back(ins.off, 4):
            ops = pr.raw.operands
            if pr.id == X.X86_INS_MOV and len(ops) == 2 and ops[0].type == X.X86_OP_REG \
                    and ops[1].type == X.X86_OP_IMM:
                if ops[0].reg == X.X86_REG_AH:
                    return ops[1].imm & 0xFF in (0x4C, 0x00)
                if ops[0].reg == X.X86_REG_AX:
                    return (ops[1].imm >> 8) & 0xFF in (0x4C, 0x00)
            if pr.id in RETURNS or pr.id in COND or pr.id in (X.X86_INS_JMP, X.X86_INS_CALL, X.X86_INS_LCALL):
                break
        return False

    def run(self):
        a, fn = self.a, self.fn
        space, cs = fn.space, fn.cs
        raw = a.p.space_bytes(space)
        c = a.cls[space]
        lo, hi = a.region(space, cs)
        local = set()
        work = [fn.entry]
        lin = (lambda t: t) if space != 'r' else (lambda t: cs * 16 + t)
        while work:
            off = work.pop()
            while True:
                if off in self.insns:
                    break
                if off in a.insn[space]:                    # joins code already decoded
                    self.joins += 1
                    break
                if not (lo <= off < hi):
                    self.problems.append((off, 'flow leaves its segment'))
                    break
                if fn.limit and not (fn.limit[0] <= off < fn.limit[1]):
                    self.problems.append((off, 'flow leaves its gap'))
                    break
                if raw[off] in PREFIXES and (off + 1 in a.insn[space] or off + 1 in self.insns) \
                        and a.cls[space][off] == UNKNOWN and off not in local:
                    ins = Insn(off, 1, X.X86_INS_INVALID, '%s (prefix)' % Prefix(raw[off]).mnemonic,
                               Prefix(raw[off]))
                    local.add(off)
                    self.insns[off] = ins
                    self.ends[off + 1] = off
                    self.succ[off] = [off + 1]
                    self.joins += 1
                    break
                ins = a.decode(space, off, cs)
                if ins is None:
                    self.problems.append((off, 'undecodable'))
                    break
                n = ins.size
                if off + n > hi:
                    self.problems.append((off, 'instruction runs past its segment'))
                    break
                if any((c[off + k] != UNKNOWN and not fn.trusted) or (off + k) in local for k in range(n)):
                    self.problems.append((off, '%s overlaps' % ins.text))
                    break
                if not_8086(raw[off:off + n]):
                    self.problems.append((off, 'not 8086: ' + ins.text))
                elif not fn.trusted and a.odd(space, ins):
                    self.problems.append((off, 'implausible: ' + ins.text))
                local.update(range(off, off + n))
                self.insns[off] = ins
                self.ends[off + n] = off
                nxt = off + n
                succ = self.succ[off] = []
                op = raw[off]
                iid = ins.id
                if iid in RETURNS:
                    self.rets.add(off)
                    break
                if iid == X.X86_INS_HLT:
                    break
                if iid == X.X86_INS_INT and raw[off + 1] == 0x21 and self.dos_exit(ins):
                    break
                if op in (0x9A, 0xEA):                     # far call / far jump
                    t_off = struct.unpack_from('<H', raw, off + 1)[0]
                    seg = a.p.resolve_fixup(space, off + 3)
                    nr = False
                    if seg is None:
                        self.externals.append((off, ins.text))
                    else:
                        t = a.far_target(seg, t_off)
                        if t is None:
                            self.problems.append((off, 'far target %04x:%04x not code' % (seg, t_off)))
                        else:
                            self.calls.append((off, (t[0], t[1], t[2], 'far')))
                            nr = (t[0], t[1]) in a.noreturn
                    if nr:
                        if op == 0x9A:
                            self.dead.append(nxt)
                        break
                    if op == 0xEA:
                        self.rets.add(off)                  # far tail jump: returns when its target does
                        break
                    succ.append(nxt)
                    off = nxt
                    continue
                if iid == X.X86_INS_CALL:
                    o = ins.raw.operands[0]
                    if o.type == X.X86_OP_IMM:
                        tgt = lin(o.imm & 0xFFFF)
                        if not (lo <= tgt < hi):
                            self.problems.append((off, 'near call leaves its segment'))
                        else:
                            self.calls.append((off, (space, tgt, cs, 'near')))
                            if (space, tgt) in a.noreturn:
                                self.dead.append(nxt)
                                break
                    else:
                        self.unresolved.append((off, ins.text))
                    succ.append(nxt)
                    off = nxt
                    continue
                if iid == X.X86_INS_LCALL:                 # FF /3 indirect far call
                    self.unresolved.append((off, ins.text))
                    succ.append(nxt)
                    off = nxt
                    continue
                if iid in (X.X86_INS_JMP, X.X86_INS_LJMP) and ins.raw.operands[0].type != X.X86_OP_IMM:
                    tgts = self.switch(ins) if iid == X.X86_INS_JMP else None
                    if tgts is None:
                        self.unresolved.append((off, ins.text))
                        self.rets.add(off)                  # unknown: assume it returns
                    else:
                        succ.extend(tgts)
                        work.extend(tgts)
                    break
                if iid == X.X86_INS_JMP or iid in COND:
                    tgt = lin(ins.raw.operands[0].imm & 0xFFFF)
                    succ.append(tgt)
                    work.append(tgt)
                    if iid == X.X86_INS_JMP:
                        break
                succ.append(nxt)
                off = nxt

    # -- switch tables (WP3) -----------------------------------------------------------------------------------
    def switch(self, ins):
        """Targets of a Borland switch 'jmp cs:[bx+disp]', or None.

        index form:  cmp reg,N-1 / ja default / mov bx,reg / shl bx,1 / jmp cs:[bx+table]  (N near targets)
        search form: mov cx,N / mov bx,table / L: cmp cs:[bx],v / je J / inc bx / inc bx / loop L / jmp default
                     J: jmp cs:[bx+2N]                    (N values at table, then N near targets)
        ds form:     cmp al,N-1 / jle ok / jmp default / ok: mov bl,al / sub bh,bh / shl bl,1 / mov bx,[bx+table] /
                     jmp bx                               (Westwood assembler with DS = CS, assumed; the bound can
                     exceed the table, so entries are kept while they point into the module's own code)"""
        a, space, cs = self.a, self.fn.space, self.fn.cs
        o = ins.raw.operands[0]
        start, ds = ins.off, False
        if o.type == X.X86_OP_REG:
            ld = self.back(ins.off, 1)
            ops = ld[0].raw.operands if ld else ()
            if not (ld and ld[0].raw.id == X.X86_INS_MOV and len(ops) == 2 and ops[0].type == X.X86_OP_REG
                    and ops[0].reg == o.reg and ops[1].type == X.X86_OP_MEM and ops[1].size == 2
                    and ops[1].mem.segment in (X.X86_REG_INVALID, X.X86_REG_DS)):
                return None
            o, start, ds = ops[1], ld[0].off, True
        elif o.type != X.X86_OP_MEM or o.mem.segment != X.X86_REG_CS:
            return None
        if o.mem.base != X.X86_REG_BX or o.mem.index != 0:
            return None
        disp = o.mem.disp & 0xFFFF
        count = kind = cx = bx = None
        reg = X.X86_REG_BX
        for pr in (p.raw for p in self.back(start, 12)):
            ops = pr.operands
            two = len(ops) == 2
            if pr.id == X.X86_INS_MOV and two and ops[0].type == X.X86_OP_REG and ops[1].type == X.X86_OP_IMM:
                if ops[0].reg == X.X86_REG_CX and cx is None:
                    cx = ops[1].imm & 0xFFFF
                if ops[0].reg == X.X86_REG_BX and bx is None:
                    bx = ops[1].imm & 0xFFFF
            if kind is None and pr.id == X.X86_INS_CMP and two and ops[0].type == X.X86_OP_REG \
                    and WORD_REG.get(ops[0].reg, ops[0].reg) == reg and ops[1].type == X.X86_OP_IMM:
                count, kind = (ops[1].imm & (0xFF if ops[0].size == 1 else 0xFFFF)) + 1, 'ds' if ds else 'index'
            if pr.id == X.X86_INS_MOV and two and ops[0].type == X.X86_OP_REG \
                    and WORD_REG.get(ops[0].reg, ops[0].reg) == reg and ops[1].type == X.X86_OP_REG:
                reg = WORD_REG.get(ops[1].reg, ops[1].reg)
        if kind is None and cx is not None and bx is not None and disp == 2 * cx:
            count, kind, base, tbase = cx, 'search', bx, bx + 2 * cx
        elif kind in ('index', 'ds'):
            base = tbase = disp
        else:
            return None
        if not 0 < count <= 256:
            return None
        lo, hi = a.region(space, cs)
        if space == 'r':
            base, tbase = cs * 16 + base, cs * 16 + tbase
        raw = a.p.space_bytes(space)
        if kind == 'ds':
            count = min(count, (hi - tbase) // 2)
        if not (lo <= base and tbase + 2 * count <= hi):
            return None
        tgts = [struct.unpack_from('<H', raw, tbase + 2 * k)[0] for k in range(count)]
        if space == 'r':
            tgts = [cs * 16 + t for t in tgts]
        if kind == 'ds':
            n = 0
            while n < count and lo <= tgts[n] < hi and not (tbase <= tgts[n] < tbase + 2 * count) \
                    and not any(h.space == space and h.off <= tgts[n] < h.end for h in a.lib):
                n += 1
            if not n:
                return None
            count, tgts = n, tgts[:n]
        if not all(lo <= t < hi for t in tgts):
            return None
        self.tables.append((ins.off, base, count, tgts, kind))
        return tgts


def may_return(a, key):
    """True when a return is reachable from the function entry over the decoded flow (shared code included)."""
    space, entry = key
    succ, rets = a.succ[space], a.rets[space]
    seen, stack = set(), [entry]
    while stack:
        off = stack.pop()
        if off in seen:
            continue
        seen.add(off)
        if off in rets or off not in succ:
            return True                                     # a return, or flow into undecoded bytes
        stack.extend(succ[off])
    return False


def analyse(prog, hints=None, rounds=10, lib=None):
    """Run to a fixpoint of the non-returning function set. hints: rows (default: find_hints); lib: library hits
    (default: libmatch.find)."""
    if hints is None:
        hints = find_hints(prog)
    if lib is None:
        lib = libmatch.find(prog)[0] if prog.kind != 'driver' else []
    noreturn = set()
    for _ in range(rounds):
        a = Analysis(prog, hints, noreturn, lib).run()
        for k, f in a.funcs.items():
            f.may_return = may_return(a, k)
        nr = {k for k, f in a.funcs.items() if not f.may_return and f.trusted} | noreturn
        if nr == noreturn:
            return a
        noreturn = nr
    return a


def load_hints(path):
    rows = []
    if path:
        with open(path, encoding='utf-8') as fh:
            for line in fh:
                line = line.split('#', 1)[0].strip()
                if line:
                    rows.append(line.split('\t'))
    return rows


def find_hints(prog):
    """The hand-made hints for this exact program: derived/re/<game>/<program>/hints.tsv whose 'sha1' row matches."""
    sha1 = hashlib.sha1(prog.data).hexdigest()
    for path in glob.glob(os.path.join(HINTS_DIR, '*', '*', 'hints.tsv')):
        rows = load_hints(path)
        if ['sha1', sha1] in rows:
            return rows
    return []


def main(argv):
    args = [a for a in argv if not a.startswith('--')]
    hints = None
    if '--hints' in argv:
        hints = argv[argv.index('--hints') + 1]
        args.remove(hints)
    p = Program(args[0])
    a = analyse(p, load_hints(hints) if hints else None)
    cov = a.coverage()
    total = sum(cov.values())
    print(p.summary())
    print('functions %d (%s), non-returning %d, candidates rejected %d' % (
        len(a.funcs), ', '.join('%s %d' % kv for kv in sorted(collections.Counter(
            s for f in a.funcs.values() for s in f.sources).items())), len(a.noreturn), len(a.rejected)))
    print('code bytes %d: %s' % (total, ', '.join('%s %d (%.1f%%)' % (CLASS_NAMES[k], v, 100.0 * v / total)
                                                   for k, v in sorted(cov.items()))))
    print('switch tables %d, resolved indirect %d, unresolved indirect %d, conflicts %d, 186+ instructions %d, '
          'external far %d' % (len(a.all_tables()) - len(a.tables), len(a.resolved()), len(a.unresolved()),
                               len(a.conflicts), len(a.notes),
        len(a.externals)))
    raw = lambda sp, o, n: p.space_bytes(sp)[o:o + n].hex()
    if '--gaps' in argv:
        for sp, s, e in a.gaps():
            print('gap %s len %d: %s' % (p.fmt(sp, s), e - s, raw(sp, s, 16)))
    if '--unresolved' in argv:
        for sp, site, text in a.unresolved():
            print('unresolved %s %s' % (p.fmt(sp, site), text))
    if '--indirect' in argv:
        for sp, site, kind, tgts in a.resolved():
            print('indirect %s %s: %s' % (p.fmt(sp, site), kind, ', '.join(tgts)))
    if '--conflicts' in argv:
        for sp, site, text in a.conflicts + a.notes:
            print('conflict %s %s' % (p.fmt(sp, site), text))
    if '--functions' in argv:
        for (sp, e), f in sorted(a.funcs.items()):
            print('fn %s %s%s insns=%d %s' % (p.fmt(sp, e, f.cs if sp == 'r' else None),
                                              '/'.join(sorted(f.sources)), '' if f.trusted else ' candidate',
                                              len(f.insns), a.names.get((sp, e), '')))


if __name__ == '__main__':
    main(sys.argv[1:])
