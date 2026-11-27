# SPDX-License-Identifier: GPL-3.0-or-later
"""Target sets of indirect calls and jumps through code pointers kept in memory (docs/94-phase1.md WP3, X2).

A site 'call/jmp [m]' reads a code pointer from a location. Locations:
  ('lin', a)           a fixed address in the load image (DS, SS or CS tracked to a link segment; DGROUP or a code
                       segment's own data)
  ('ovl', space, a)    a fixed address in an overlay's code segment (cs:[a] in overlay code)
  ('local', key, d)    [bp+d] in function key (d >= 4 or 6: a parameter, from the callers' pushed arguments)
  ('table', a, n)      a table of n-byte entries at a fixed address, indexed ('[bx + a]', bx = index * n)
  ('field', d)         [reg + d] through a pointer: every structure that has a code pointer at offset d
The values a location can hold are its initial value (a relocated far pointer in the image, or a near offset) and
every value stored to it: an immediate pointer ('mov word ptr [m], offset' + 'mov word ptr [m+2], seg', or through a
register), a copy of another location, a parameter, or the vector INT 21h/35h or getvect returned (the previous
interrupt handler: outside the program, or one of the program's own handlers installed earlier, which chain the same
way). A site is resolved when every value reaching it is known; its targets are then code addresses of this program,
or 'outside'.

The analysis is linear inside a function (instructions in address order, registers forgotten after calls and at
jump targets), which suits compiler output and Westwood's assembler; the harness edges (runcov.py) check it.
"""
import collections, struct

from capstone import x86_const as X

SEGS = {X.X86_REG_CS: 'cs', X.X86_REG_DS: 'ds', X.X86_REG_ES: 'es', X.X86_REG_SS: 'ss'}
W16 = {X.X86_REG_AX, X.X86_REG_BX, X.X86_REG_CX, X.X86_REG_DX, X.X86_REG_SI, X.X86_REG_DI, X.X86_REG_BP,
       X.X86_REG_ES, X.X86_REG_DS}
CLOBBER = (X.X86_REG_AX, X.X86_REG_BX, X.X86_REG_CX, X.X86_REG_DX, X.X86_REG_ES)
UNKNOWN = ('?',)
ANYPTR = ('anyptr',)        # a structure field: static initialisers and block copies fill it as well as stores


class Flow:
    def __init__(self, a):
        self.a, self.p = a, a.p
        self.dg = ('seg', self.p.dgroup) if self.p.dgroup is not None else UNKNOWN
        self.labels = {sp: set() for sp in self.p.spaces()}        # jump targets: register state is forgotten
        self.jumps = {sp: collections.defaultdict(list) for sp in self.p.spaces()}   # jump target -> its sources
        for sp in self.p.spaces():
            for off, succ in a.succ[sp].items():
                ins = a.insn[sp].get(off)
                for s in succ:
                    if ins is not None and s != off + ins.size:
                        self.labels[sp].add(s)
                        self.jumps[sp][s].append(off)
        self._handlers = None
        self._taken = None
        self.copies = collections.defaultdict(list)     # frame key -> [(start, end)] locals filled by a struct copy
        self.field_seg = collections.defaultdict(set)   # displacement -> segment values of stores through pointers
        self.frame = {}                                 # function key -> key of the function whose bp frame it uses
        for f in a.funcs.values():
            self.frame[f.key] = self._frame_owner(f, set())
        self.states = {}                                # function key -> {insn off: (regs, ds, es) before it}
        self.pushes = {}                                # function key -> {insn off: abstract stack before it}
        self.known = None                               # first pass's stores: segments loaded from memory
        self.near_sites = collections.defaultdict(list)  # function key -> [(caller key, site)] of near calls
        self.other_calls = set()                         # keys of functions also called far
        for g in a.funcs.values():
            for site, k in g.calls:
                ins = a.insn[g.space][site]
                prev = a.insn[g.space].get(a.ends[g.space].get(site))
                if ins.id == X.X86_INS_CALL and not (prev is not None and prev.text == 'push cs'):
                    self.near_sites[k].append((g.key, site))
                else:
                    self.other_calls.add(k)
        self.entry_ds = {}
        self.fstores = {}                                # function key -> {location: [(value, key, site)]}
        for _pass in range(2):                          # pass 2: segments kept in memory, from pass 1's stores
            for f in a.funcs.values():
                self._scan(f)
            self._merge()
            self.known = self.stores
            self.entry_ds = {f.key: self._callers_ds(f) for f in a.funcs.values()}
        for _round in range(12):                        # entry DS down chains of near helpers, to a fixpoint
            self._pointer_edges()
            self.entry_ds = {f.key: self._callers_ds(f) for f in a.funcs.values()}
            todo = [f for f in a.funcs.values() if self._entry_changed(f)]
            if not todo:
                break
            for f in todo:
                self._scan(f)
            self._merge()
            self.known = self.stores
            self.entry_ds = {f.key: self._callers_ds(f) for f in a.funcs.values()}

    def _pointer_edges(self):
        """Near indirect calls through a fixed location whose values are all known offsets count as near calls of
        their targets for the entry DS ('call word ptr [80h]' to the overlay manager's __SwapOverlay), and so do
        near indirect calls with a resolved target set (EOB2's AdLib code: 'call word ptr [di+29h]' to the channel
        handlers, which run with DS = CS)."""
        a = self.a
        for f in a.funcs.values():
            for site, _kind, tgts in f.resolved:
                ins = a.insn[f.space][site]
                if ins.id != X.X86_INS_CALL or not ins.raw.operands or ins.raw.operands[0].type == X.X86_OP_IMM:
                    continue
                for t in tgts:
                    sp, off, _cs = a.parse_addr(t)
                    key = (sp, off)
                    if key in a.funcs and sp == f.space and (f.key, site) not in self.near_sites[key]:
                        self.near_sites[key].append((f.key, site))
        for f in a.funcs.values():
            for site in [s for s, _t in f.unresolved] + [s for s, _k, _t in f.resolved]:
                ins = a.insn[f.space][site]
                if ins.id != X.X86_INS_CALL:
                    continue
                loc, far = self.site_location(f, site)
                if far or loc is None or loc[0] not in ('lin', 'ovl'):
                    continue
                vals = self.word_values(loc, frozenset()) - {('imm', 0)}
                if not vals or any(v[0] != 'imm' for v in vals):
                    continue
                for v in vals:
                    key = (f.space, f.cs * 16 + v[1] if f.space == 'r' else v[1])
                    if key in a.funcs and (f.key, site) not in self.near_sites[key]:
                        self.near_sites[key].append((f.key, site))

    def _merge(self):
        self.stores = collections.defaultdict(list)     # location -> [(value, function key, site)]
        for st in self.fstores.values():
            for loc, lst in st.items():
                self.stores[loc].extend(lst)

    def _entry_changed(self, f):
        st = self.states.get(f.key)
        if not st or f.entry not in st:
            return False
        want = self.entry_ds.get(f.key)
        return want is not None and st[f.entry][1].get('ds') != want

    def _callers_ds(self, f):
        """DS at entry of a routine reached only by near calls, direct or through a resolved code pointer: the value
        its callers have there when they agree, else UNKNOWN (assembler helpers that run with their module's own
        data segment, like the overlay manager's; a code pointer's target then keeps the convention). None for other
        routines: DS = DGROUP at entry, the Borland C convention."""
        sites = self.near_sites.get(f.key)
        if not sites or f.key in self.other_calls or \
                f.sources - {'near', 'nearptr', 'lib', 'gap', 'prologue', 'dead', 'hint'}:
            return None
        vals = {self.states.get(g, {}).get(site, ({}, {}))[1].get('ds', UNKNOWN) for g, site in sites}
        v = vals.pop() if len(vals) == 1 else UNKNOWN
        if v == UNKNOWN and 'nearptr' in f.sources:
            return None                         # a code pointer's target: the C convention unless its callers agree
        return v

    def _frame_owner(self, f, seen):
        """A function that never sets BP ('mov bp, sp') uses the frame of its callers when they agree (the local
        procedures of Borland's assembler RTL, e.g. inside __VPRINTER)."""
        insn = self.a.insn[f.space]
        if any(insn[o].text == 'mov bp, sp' for o in f.insns) or f.key in seen:
            return f.key
        owners = {self._frame_owner(self.a.funcs[g], seen | {f.key}) for g in f.callers if g in self.a.funcs}
        return owners.pop() if len(owners) == 1 else f.key

    # -- per-function linear scan ------------------------------------------------------------------------------
    def _seg_of_fixup(self, space, at):
        s = self.p.resolve_fixup(space, at)
        return ('seg', s) if s is not None else None

    def _imm(self, f, ins, op_index):
        """Abstract value of an immediate operand: ('seg', s) when its word is a fixup, else ('imm', v)."""
        ops = ins.raw.operands
        v = ops[op_index].imm & 0xFFFF
        raw = ins.raw
        if raw.imm_size == 2:
            seg = self._seg_of_fixup(f.space, ins.off + raw.imm_offset)
            if seg:
                return seg
        return ('imm', v)

    def _cs(self, f):
        return ('seg', f.cs) if f.space == 'r' else ('ovlcs', f.space)

    def _loc(self, f, ins, o, regs, sregs):
        """Location of a memory operand, or None."""
        seg = SEGS.get(o.mem.segment)
        base, index, disp = o.mem.base, o.mem.index, o.mem.disp
        if seg is None:
            seg = 'ss' if base == X.X86_REG_BP else 'ds'
        if base == X.X86_REG_BP and not index:
            return ('local', self.frame.get(f.key, f.key), disp if disp < 0x8000 else disp - 0x10000)
        sv = self._resolve_seg(self._cs(f) if seg == 'cs' else self.dg if seg == 'ss' else sregs.get(seg, UNKNOWN))
        if not base and not index:
            loc = self._fixed(sv, disp & 0xFFFF)
            if loc is None and sv == UNKNOWN and seg == 'ds' and self.known is not None:
                dloc = self._fixed(self.dg, disp & 0xFFFF)      # DS not followed (an interrupt handler after
                if dloc and dloc in self.known:                  # 'pop ds'): the DGROUP variable stored to
                    loc = dloc
            return loc or ('field', disp & 0xFFFF)
        if base and not index and base in regs:
            rv = regs[base]
            if rv[0] == 'imm':
                return self._fixed(sv, (rv[1] + disp) & 0xFFFF)
            if rv[0] == 'idx' and sv[0] == 'seg':
                return ('table', sv[1] * 16 + (disp & 0xFFFF), rv[1])
            if rv[0] == 'lea' and seg == 'ss':
                return ('local', self.frame.get(f.key, f.key), rv[1] + disp)
            if rv[0] == 'lea+idx' and seg == 'ss':
                return ('localarr', self.frame.get(f.key, f.key), rv[1] + disp, 0)
        return ('field', disp & 0xFFFF)

    def _segval(self, f, o, sregs):
        """The segment value a memory operand uses (UNKNOWN when not followed)."""
        seg = SEGS.get(o.mem.segment) or ('ss' if o.mem.base == X.X86_REG_BP else 'ds')
        return self._cs(f) if seg == 'cs' else self.dg if seg == 'ss' else sregs.get(seg, UNKNOWN)

    def _resolve_seg(self, sv):
        """A segment kept in memory (C0's DGROUP@ at cs:[DGROUP@]) as its one non-null value, from the first
        pass's stores and the image."""
        if sv[0] == 'load' and self.known is not None:
            vals = self.word_values(sv[1], frozenset(), self.known) - {('imm', 0)}
            if len(vals) == 1:
                return vals.pop()
        return sv

    def _fixed(self, sv, a):
        sv = self._resolve_seg(sv)
        if sv[0] == 'seg':
            return ('lin', sv[1] * 16 + a)
        if sv[0] == 'ovlcs':
            return ('ovl', sv[1], a)
        return None

    def _scan(self, f):
        a, sp = self.a, f.space
        insn = a.insn[sp]
        self.cur = self.fstores[f.key] = collections.defaultdict(list)
        regs, sregs, stack = {}, {'ds': self.dg, 'es': UNKNOWN}, []
        if self.entry_ds.get(f.key) is not None:
            sregs['ds'] = self.entry_ds[f.key]
        if 'intvec' in f.sources:
            sregs['ds'] = UNKNOWN
        st = self.states[f.key] = {}
        stk = self.pushes[f.key] = {}
        callee = dict(f.calls)
        last_ah = last_ax = last_cl = None
        prev = None
        for off in sorted(f.insns):
            ins = insn[off]
            if off in self.labels[sp] and off != f.entry:
                # the stack as it falls through, as the segment registers: CHGEN's seg01 loops 'push ds / mov ds,
                # cs:[0e18h] / L: ... / pop ds', and DS = CS again after the pop
                if not (prev is not None and off in self.a.succ[sp].get(prev, ())):
                    stack = []
                regs = {}
                sregs = self._label_sregs(sp, off, prev, sregs, st)
            st[off] = (dict(regs), dict(sregs))
            prev = off
            stk[off] = list(stack)
            ops = ins.raw.operands
            iid = ins.id
            if iid == X.X86_INS_MOV and len(ops) == 2:
                d, s = ops
                val = UNKNOWN
                if s.type == X.X86_OP_IMM:
                    val = self._imm(f, ins, 1)
                elif s.type == X.X86_OP_REG:
                    val = self._reg(s.reg, regs, sregs, f)
                elif s.type == X.X86_OP_MEM:
                    loc = self._loc(f, ins, s, regs, sregs)
                    val = ('load', loc) if loc else UNKNOWN
                    if loc and loc[0] == 'lin' and s.size == 2:
                        w = self._static_word(loc[1])
                        if w is not None and loc[1] in self.p.relocs and s.mem.segment == X.X86_REG_CS:
                            val = ('seg', self.p.relocs[loc[1]])
                if d.type == X.X86_OP_REG:
                    self._set(d.reg, val, regs, sregs)
                elif d.type == X.X86_OP_MEM and d.size == 2:
                    loc = self._loc(f, ins, d, regs, sregs)
                    if loc:
                        self.cur[loc].append((val, f.key, off))
                        if loc[0] == 'field':
                            self.field_seg[loc[1]].add(self._segval(f, d, sregs))
            elif iid in (X.X86_INS_LES, X.X86_INS_LDS) and len(ops) == 2 and ops[1].type == X.X86_OP_MEM:
                loc = self._loc(f, ins, ops[1], regs, sregs)
                self._set(ops[0].reg, ('load', loc) if loc else UNKNOWN, regs, sregs)
                sr = 'es' if iid == X.X86_INS_LES else 'ds'
                sregs[sr] = ('load', self._plus(loc, 2)) if loc else UNKNOWN
            elif iid == X.X86_INS_LEA and len(ops) == 2 and ops[1].mem.base == X.X86_REG_BP and not ops[1].mem.index:
                regs[ops[0].reg] = ('lea', ops[1].mem.disp if ops[1].mem.disp < 0x8000 else ops[1].mem.disp - 0x10000)
            elif iid == X.X86_INS_PUSH and ops:
                o = ops[0]
                if o.type == X.X86_OP_REG:
                    stack.append(self._reg(o.reg, regs, sregs, f))
                elif o.type == X.X86_OP_IMM:
                    stack.append(self._imm(f, ins, 0))
                elif o.type == X.X86_OP_MEM:
                    loc = self._loc(f, ins, o, regs, sregs)
                    stack.append(('load', loc) if loc else UNKNOWN)
            elif iid == X.X86_INS_POP and ops:
                v = stack.pop() if stack else UNKNOWN
                o = ops[0]
                if o.type == X.X86_OP_REG:
                    self._set(o.reg, v, regs, sregs)
                elif o.type == X.X86_OP_MEM:
                    loc = self._loc(f, ins, o, regs, sregs)
                    if loc:
                        self.cur[loc].append((v if v != UNKNOWN or stack or off != min(f.insns)
                                                 else ('retaddr', f.key), f.key, off))
            elif iid in (X.X86_INS_XOR, X.X86_INS_SUB) and len(ops) == 2 and ops[0].type == X.X86_OP_REG \
                    and ops[1].type == X.X86_OP_REG and ops[0].reg == ops[1].reg:
                self._set(ops[0].reg, UNKNOWN, regs, sregs)
                if ops[0].reg in W16:
                    regs[ops[0].reg] = ('imm', 0)           # 'xor ax, ax': zero
            elif iid == X.X86_INS_SHL and len(ops) == 2 and ops[0].type == X.X86_OP_REG:
                r = ops[0].reg
                prev = regs.get(r, UNKNOWN)
                n = prev[1] if prev[0] == 'idx' else 1
                if ops[1].type == X.X86_OP_IMM:
                    k = ops[1].imm
                elif ops[1].type == X.X86_OP_REG and ops[1].reg == X.X86_REG_CL and last_cl is not None:
                    k = last_cl                         # 'mov cl, 2 / shl bx, cl'
                else:
                    k = None
                regs[r] = ('idx', n << k) if k is not None and k < 8 else UNKNOWN
            elif iid == X.X86_INS_IMUL and len(ops) == 1 and ops[0].type == X.X86_OP_REG \
                    and regs.get(ops[0].reg, UNKNOWN)[0] == 'imm':
                regs[X.X86_REG_AX] = ('idx', regs[ops[0].reg][1])
                regs.pop(X.X86_REG_DX, None)
            elif iid == X.X86_INS_ADD and len(ops) == 2 and ops[0].type == X.X86_OP_REG \
                    and ops[1].type == X.X86_OP_REG:
                x, y = regs.get(ops[0].reg, UNKNOWN), regs.get(ops[1].reg, UNKNOWN)
                lea = y if x[0] == 'idx' and y[0] == 'lea' else x if y[0] == 'idx' and x[0] == 'lea' else None
                regs[ops[0].reg] = ('lea+idx', lea[1]) if lea else UNKNOWN
            elif iid == X.X86_INS_INT and ops and (ops[0].imm == 0x21 and last_ah == 0x35 or
                                                   ops[0].imm == 0x2F and last_ax == 0x4310):
                v = ('vector',) if ops[0].imm == 0x21 else ('extern',)
                regs[X.X86_REG_BX] = v                  # INT 21h/35h: the vector's handler; INT 2Fh/4310h: the
                sregs['es'] = v                         # XMS driver's entry (outside the program)
            elif iid in (X.X86_INS_CALL, X.X86_INS_LCALL, X.X86_INS_INT):
                name = self.a.names.get(callee.get(off), '').upper()
                if 'SCOPY' in name:
                    self._scopy(f, off, regs, stack)
                for r in CLOBBER:
                    self._set(r, UNKNOWN, regs, sregs)
                if 'GETVECT' in name:                   # DX:AX = the vector's current handler
                    regs[X.X86_REG_AX] = regs[X.X86_REG_DX] = ('vector',)
            else:
                for o in ops:
                    if o.type == X.X86_OP_REG and o.access & 2:          # written
                        self._set(o.reg, UNKNOWN, regs, sregs)
            if iid == X.X86_INS_MOV and len(ops) == 2 and ops[0].type == X.X86_OP_REG \
                    and ops[0].reg in (X.X86_REG_AH, X.X86_REG_AX) and ops[1].type == X.X86_OP_IMM:
                last_ah = (ops[1].imm >> 8) & 0xFF if ops[0].reg == X.X86_REG_AX else ops[1].imm & 0xFF
                last_ax = ops[1].imm & 0xFFFF if ops[0].reg == X.X86_REG_AX else None
            if iid == X.X86_INS_MOV and len(ops) == 2 and ops[0].type == X.X86_OP_REG \
                    and ops[0].reg in (X.X86_REG_CL, X.X86_REG_CX):
                last_cl = ops[1].imm & 0xFF if ops[1].type == X.X86_OP_IMM else None
            elif any(o.type == X.X86_OP_REG and o.reg in (X.X86_REG_CL, X.X86_REG_CX, X.X86_REG_CH) and o.access & 2
                     for o in ops) or iid in (X.X86_INS_CALL, X.X86_INS_LCALL, X.X86_INS_LOOP):
                last_cl = None
            if iid == X.X86_INS_ADD and ops and ops[0].type == X.X86_OP_REG and ops[0].reg == X.X86_REG_SP:
                n = ops[1].imm // 2 if len(ops) == 2 and ops[1].type == X.X86_OP_IMM else 0
                stack = stack[:-n] if 0 < n <= len(stack) else []

    def _label_sregs(self, sp, off, prev, sregs, st):
        """The segment registers at a jump target: those of the instruction before when it falls through to it, as
        the scan has them. A target that nothing falls through to (after 'pop ds / jmp far [m]': EOB1's timer
        handler in seg22) takes them from the jumps to it instead, when all of them come from earlier in the function
        (a value where they agree, else unknown); otherwise it keeps the scan's, as before."""
        falls = prev is not None and off in self.a.succ[sp].get(prev, ())
        srcs = self.jumps[sp].get(off, ())
        if falls or not srcs or not all(s < off and s in st for s in srcs):
            return dict(sregs)
        states = [st[s][1] for s in srcs]
        keys = set().union(*states)
        return {k: states[0].get(k, UNKNOWN) if all(x.get(k, UNKNOWN) == states[0].get(k, UNKNOWN) for x in states)
                else UNKNOWN for k in keys}

    def _scopy(self, f, off, regs, stack):
        """Borland's struct copy (N_SCOPY@/F_SCOPY@): CX bytes from the far pointer pushed last to the one pushed
        before it. Each destination word takes the source word's values."""
        n = regs.get(X.X86_REG_CX, UNKNOWN)
        if n[0] != 'imm' or len(stack) < 4:
            return
        src_off, src_seg, dst_off, dst_seg = stack[-1], stack[-2], stack[-3], stack[-4]
        src = self._fixed(src_seg, src_off[1]) if src_off[0] == 'imm' else None
        if dst_off[0] == 'lea':
            dst = ('local', f.key, dst_off[1])
        elif dst_off[0] == 'imm':
            dst = self._fixed(dst_seg, dst_off[1])
        else:
            dst = None
        if src is None or dst is None:
            return
        if dst[0] == 'local':
            self.copies[dst[1]].append((dst[2], dst[2] + n[1]))
        for i in range(0, n[1], 2):
            self.cur[self._plus(dst, i)].append((('load', self._plus(src, i)), f.key, off))

    @staticmethod
    def _plus(loc, n):
        if loc is None:
            return None
        if loc[0] in ('lin', 'field'):
            return (loc[0], loc[1] + n)
        if loc[0] in ('ovl', 'local'):
            return loc[:2] + (loc[2] + n,)
        if loc[0] == 'localarr':
            return loc[:3] + ((loc[3] + n) % 4,)
        if loc[0] == 'table':
            return ('table', loc[1] + n, loc[2])
        return None

    def _reg(self, r, regs, sregs, f):
        if r == X.X86_REG_CS:
            return self._cs(f)
        if r == X.X86_REG_SS:
            return self.dg
        if r == X.X86_REG_DS:
            return sregs.get('ds', UNKNOWN)
        if r == X.X86_REG_ES:
            return sregs.get('es', UNKNOWN)
        return regs.get(r, UNKNOWN)

    @staticmethod
    def _set(r, v, regs, sregs):
        if r == X.X86_REG_DS:
            sregs['ds'] = v
        elif r == X.X86_REG_ES:
            sregs['es'] = v
        elif r in (X.X86_REG_AL, X.X86_REG_AH):
            regs.pop(X.X86_REG_AX, None)
        elif r in (X.X86_REG_BL, X.X86_REG_BH):
            regs.pop(X.X86_REG_BX, None)
        elif r in (X.X86_REG_CL, X.X86_REG_CH):
            regs.pop(X.X86_REG_CX, None)
        elif r in (X.X86_REG_DL, X.X86_REG_DH):
            regs.pop(X.X86_REG_DX, None)
        else:
            regs[r] = v

    def _static_word(self, lin):
        img = self.p.image
        return struct.unpack_from('<H', img, lin)[0] if 0 <= lin and lin + 2 <= len(img) else None

    # -- values --------------------------------------------------------------------------------------------------
    def word_values(self, loc, seen, stores=None):
        """{abstract word value} a location can hold, with UNKNOWN when some input is not known."""
        if stores is None:
            stores = self.stores
        if loc is None:
            return {UNKNOWN}
        if loc in seen:
            return set()
        seen = seen | {loc}
        out = set()
        if loc[0] == 'lin':
            w = self._static_word(loc[1])
            if w is not None:
                out.add(('seg', self.p.relocs[loc[1]]) if loc[1] in self.p.relocs else ('imm', w))
        elif loc[0] == 'ovl':
            code = self.p.space_bytes(loc[1])
            if loc[2] + 2 <= len(code):
                s = self.p.resolve_fixup(loc[1], loc[2])
                out.add(('seg', s) if s is not None else ('imm', struct.unpack_from('<H', code, loc[2])[0]))
        elif loc[0] == 'local' and loc[2] >= 4:
            out |= self.param_values(loc, seen)
        if loc[0] == 'localarr':                         # a local array: its elements stored in the function,
            starts = [k[2] for k in stores if k[0] == 'local' and k[1] == loc[1] and loc[2] <= k[2] < 0
                      and (k[2] - loc[2]) % 4 == 0]      # (indices may start at 1: the first stored element)
            d = min(starts) if starts else loc[2]
            first = d
            end = next((b for a, b in self.copies.get(loc[1], []) if a <= first < b), 0)
            while d < end and ('local', loc[1], d) in stores and ('local', loc[1], d + 2) in stores:
                for v, _k, _s in stores[('local', loc[1], d + loc[3])]:
                    out |= self.expand(v, seen, stores)
                d += 4
            if d == first:
                out.add(UNKNOWN)
            return out
        if loc[0] == 'field':
            out.add(ANYPTR)
        for v, _k, _s in stores.get(loc, ()):
            out |= self.expand(v, seen, stores)
        return out

    def expand(self, v, seen, stores=None):
        if v[0] == 'load':
            return self.word_values(v[1], seen, stores)
        return {v}

    def param_values(self, loc, seen):
        """Values of parameter [bp+d] of a function: the words its direct callers pushed."""
        f = self.a.funcs.get(loc[1])
        if f is None:
            return {UNKNOWN}
        far = None
        out = set()
        callers = [(g, site) for g in self.a.funcs.values() for site, k in g.calls if k == f.key]
        if f.sources - {'near', 'far', 'dead', 'gap', 'prologue', 'lib'}:
            out.add(UNKNOWN)                    # reached otherwise too (pointer, stub, entry): arguments unknown
        elif not callers and not f.sources & {'near', 'far'}:
            return out                          # a library routine nothing calls (atexit, harderr linked but
                                                # unused): its stores never run, so it adds no values
        elif not callers:
            out.add(UNKNOWN)
        for g, site in callers:
            ins = self.a.insn[g.space][site]
            far = ins.id == X.X86_INS_LCALL or (ins.id == X.X86_INS_CALL and self.a.insn[g.space].get(
                self.a.ends[g.space].get(site)) is not None and self.a.insn[g.space][
                self.a.ends[g.space][site]].text == 'push cs')
            first = 6 if far else 4
            k = (loc[2] - first) // 2
            stack = self.pushes[g.key].get(site, [])
            if far and ins.id == X.X86_INS_CALL:
                stack = stack[:-1]              # the 'push cs' of a near call to a far function
            if 0 <= k < len(stack) and (loc[2] - first) % 2 == 0:
                out |= self.expand(stack[-1 - k], seen)
            else:
                out.add(UNKNOWN)
        return out

    def far_values(self, loc):
        """{(segment value, offset value)} pairs a far pointer location can hold, paired per store site, plus the
        initial value; UNKNOWN members when not all inputs are known."""
        offs = self.word_values(loc, frozenset())
        segs = self.word_values(self._plus(loc, 2), frozenset())
        return offs, segs

    # -- sites ---------------------------------------------------------------------------------------------------
    def site_location(self, f, site):
        ins = self.a.insn[f.space][site]
        o = ins.raw.operands[0] if ins.raw.operands else None
        if o is None or o.type != X.X86_OP_MEM:
            return None, None
        regs, sregs = self.states[f.key].get(site, ({}, {}))
        return self._loc(f, ins, o, regs, sregs), ins.id in (X.X86_INS_LCALL, X.X86_INS_LJMP)

    def targets(self, f, site):
        """(sorted target texts, complete, approximate) for an indirect site, or None when its operand is not
        memory. approximate: a structure field reaches the site, and the set is every far code address the
        program takes (address_taken()), an over-approximation."""
        loc, far = self.site_location(f, site)
        if loc is None:
            return None
        p = self.p
        out, complete, approx = set(), True, False
        if far:
            offs, segs = self.far_values(loc)
            if ANYPTR in offs or ANYPTR in segs:
                out |= self.address_taken()
                approx = True
            elif UNKNOWN in offs or UNKNOWN in segs:
                complete = False
            if ('vector',) in offs or ('vector',) in segs:
                out.add('outside')
                out.update(self.handlers())
            if ('extern',) in offs or ('extern',) in segs:
                out.add('outside')
            if any(o[0] == 'lea' for o in offs) and self.dg in segs:
                out.add('outside')                       # code built on the stack (int86's 'int n / retf')
            for s in segs:
                if s[0] in ('seg', 'ovlcs'):
                    for o in offs:
                        if o[0] == 'imm':
                            t = self._far(s, o[1])
                            if t:
                                out.add(t)
                elif s not in (UNKNOWN, ANYPTR, ('vector',), ('extern',)) and s != ('imm', 0) and s != self.dg \
                        and not approx:
                    complete = False
            if loc[0] == 'table':                      # initial entries: relocated far pointers at the stride,
                k = loc[1]                              # null entries skipped, up to the first other entry
                while self._static_word(k + 2) is not None:
                    if (k + 2) in p.relocs:
                        t = self._far(('seg', p.relocs[k + 2]), self._static_word(k))
                        if t is None:
                            break
                        out.add(t)
                    elif self._static_word(k) or self._static_word(k + 2):
                        break
                    k += loc[2]
            if not out and complete and (loc[0] == 'field' or not self._evidence(loc, f, site, far)):
                complete = False                 # nothing stored: the pointers come from data not seen here
        else:
            vals = self.word_values(loc, frozenset())
            if UNKNOWN in vals or ANYPTR in vals:      # near pointers carry no relocation: a field's static
                complete = False                       # initialisers cannot be found, so no fallback set
            for v in vals:
                if v[0] == 'imm' and v[1]:
                    t = self._near(f, v[1])
                    if t:
                        out.add(t)
                elif v[0] == 'retaddr':
                    out.add('return')
                elif v not in (UNKNOWN, ANYPTR) and v != ('imm', 0):
                    complete = False
            if not out and (loc[0] == 'field' or not self._evidence(loc, f, site, far)):
                complete = False
        return sorted(out), complete, approx

    def address_taken(self):
        """Every far code address the program materialises: relocated far pointers in data ('dataptr'), far
        pointers built in code from a segment fixup and an offset ('codeptr'), and stub entries so referenced. A
        code pointer read from a structure is one of them unless the program computes code addresses, which
        Borland C and Westwood's assembler do not; the harness edges (runcov.py) check it."""
        if self._taken is None:
            self._taken = {self.p.fmt(g.space, g.entry, g.cs if g.space == 'r' else None)
                           for g in self.a.funcs.values() if g.sources & {'dataptr', 'codeptr'}}
        return self._taken

    def _c_ds(self, f, site):
        """True when DS = DGROUP at the site by the C convention: the routine is not from the library, DS is
        DGROUP there, and the routine never loads DS itself."""
        if 'lib' in f.sources or self.states[f.key].get(site, ({}, {}))[1].get('ds') != self.dg:
            return False
        insn = self.a.insn[f.space]
        for k in f.insns:
            t = insn[k].text
            if t == 'pop ds' or t.startswith('mov ds,') or t.startswith('lds '):
                return False
        return True

    def handlers(self):
        """The program's own interrupt handlers: functions whose address is taken (installed through INT 21h/25h,
        or a code pointer in data or code, as setvect's argument) that return with IRET or chain through a far jump
        in memory. A saved vector can be one of them when the program hooked that vector before."""
        if self._handlers is None:
            out = set()
            for f in self.a.funcs.values():
                if not f.sources & {'intvec', 'dataptr', 'codeptr'}:
                    continue
                insn = self.a.insn[f.space]
                if any(insn[o].text.startswith('iret') or insn[o].text.startswith('ljmp') and '[' in insn[o].text
                       for o in f.insns):
                    out.add(self.p.fmt(f.space, f.entry, f.cs if f.space == 'r' else None))
            self._handlers = out
        return self._handlers

    def _evidence(self, loc, f=None, site=None, far=False):
        """True when values reach the location from somewhere (stores, or a parameter's callers), so an empty
        target set means 'only null is ever stored' rather than 'not seen'. Also true for a fixed location that is
        null in the image and that nothing writes: no store by its address and no store through an unknown
        pointer at its displacement (the keyboard handler's chain pointer, tested for null before the call). Only
        where the segment is certain: cs: operands, and DGROUP operands in compiled game code (_c_ds); a
        DS-relative operand in assembler that switches DS may be misplaced by a wrong DS."""
        if self.stores.get(loc):
            return True
        if loc[0] == 'local' and loc[2] >= 4:
            return True
        o = self.a.insn[f.space][site].raw.operands[0] if f is not None else None
        if loc[0] in ('lin', 'ovl') and o is not None and (o.mem.segment == X.X86_REG_CS or self._c_ds(f, site)):
            d = o.mem.disp & 0xFFFF
            words = (0, 2) if far else (0,)
            if any(self.stores.get(self._plus(loc, k)) for k in words):
                return True
            mine = self._segval(f, o, self.states[f.key].get(site, ({}, {}))[1])
            for k in words:                             # a write through a pointer may reach it, unless its
                segs = self.field_seg.get((d + k) & 0xFFFF, set())        # segment is known and another one
                if UNKNOWN in segs or mine in segs or any(v[0] not in ('seg', 'ovlcs') for v in segs):
                    return False
            return all(self.word_values(self._plus(loc, k), frozenset()) == {('imm', 0)} for k in words)
        return False

    def _far(self, s, off):
        if s[0] == 'ovlcs':
            return '%s:%04x' % (s[1], off)
        t = self.a.far_target(s[1], off)
        if t is None:
            return None
        return self.p.fmt(t[0], t[1], t[2] if t[0] == 'r' else None)

    def _near(self, f, off):
        if f.space != 'r':
            return '%s:%04x' % (f.space, off)
        lin = f.cs * 16 + off
        lo, hi = self.a.region('r', f.cs)
        return self.p.fmt('r', lin, f.cs) if lo <= lin < hi else None
