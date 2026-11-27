# SPDX-License-Identifier: GPL-3.0-or-later
"""Offset candidates: which words are offsets (docs/94-phase1.md WP7, exit criterion X6).

Usage: python -I tools/re/offsets.py <program>... [--list offset|constant|unsure] [--tsv]

A rebuild that moves code or data (Phase 2's shiftable build) must rewrite every word that holds an offset into a
code segment or DGROUP. Segment words are known from the relocations (X5); offsets carry no relocation. This tool
classifies every 16-bit word that could be one as 'offset', 'constant' or 'unsure', with the rule that decided it:

  imm   immediate operands (mov r16/m16, imm16; arithmetic and compare immediates; the offset word of a direct far
        call or jump);
  disp  memory operand displacements (absolute operands, [reg+disp]);
  data  words in DGROUP's initialised data and in data inside code segments.

Rules, first match wins:
  imm   relative branch displacement, segment word (a fixup on it) -> not a candidate (the assembler computes the first,
        X5 covers the second); far call/jump target -> offset; 0 -> constant, unless it is the offset half of a far
        pointer whose segment half is a relocated code segment that starts there (an interrupt handler at seg:0000) ->
        offset; operand of a logic, shift or compare instruction, or of 'add/sub sp' -> constant; 'mov r16, imm'
        followed by 'mov sreg, r16' -> constant (a segment such as A000h); stored to memory as the offset word of a far
        pointer (the next word gets a segment: a fixup, DS, CS or SS; or the word is the offset half of a far pointer
        the function builds in its frame, as below: CHGEN's 'mov [bp-2], ds / mov word ptr [bp-4], 3DEh') or loaded next
        to such a segment ('mov ax, offset / mov dx, seg', 'push ds / mov ax, offset / push ax'; not a register next
        used as a count) -> offset; stored where an indirect call reads it (flow.py: the value reaches a resolved site;
        for a site only the address-taken fallback resolved, only an entry offset of its targets) -> offset; 'mov r16,
        T' followed by 'add/sub [reg+T], r16' through CS (a table made absolute: its own address added to its entries)
        -> offset; 'mov r16, imm' whose register is next used as an address (base or index, SI/DI
        of a string instruction, BX of xlat, 'call/jmp r'; the run follows direct jumps and register copies, 'mov bp,
        bx / add bp, ax / mov al, cs:[bp]', and AX of a one-operand 'mul/imul/div' or of 'cwd/cbw' is an arithmetic
        use) -> offset (constant when the address goes through a segment
        register holding a plain number: 'mov si, 20h / xor ax, ax / mov ds, ax / mov [si], dx', the timer vector, and
        when a value below 100h indexes a table at a displacement of 100h or more: CHGEN's 'mov bx, 0FFh / L: mov al,
        [bx+16A6h] / ... / dec bx / jge L'), or DX of an INT 21h function that takes a DS:DX buffer -> offset, or DX
        of an INT 33h function that takes an ES:DX event handler with ES = CS -> offset in the code segment, or stored
        to the offset half of a far pointer that the
        function builds in its frame ('mov [bp-2], ds / mov [bp-4], ax / les bx, [bp-4]', or the pair pushed: 'push
        [bp-2] / push [bp-4]') or of one in memory ('mov [m], ax' with a segment stored to [m+2] next) -> offset, or
        as a count, port, interrupt function or arithmetic operand -> constant (but
        XORed or compared with SI, DI, BX or BP while the function addresses the same value elsewhere -> offset, a
        pointer comparison: the EGA drivers' 'mov cx, 0C1h / xor cx, si'); pushed as an argument of a direct call (the
        call's cleanup, 'add sp, n', 'pop cx' or 'inc sp / inc sp', removes it): by how the callee uses that parameter
        (loaded and used as an address, or 'les/lds' -> offset; compared, masked, counted or computed with -> constant;
        'push [bp+d]' passing it on to another direct call -> as that callee uses it: int86 hands its REGS pointers to
        int86x; SI and DI, which Borland C's callees keep, by their first use after the calls in between, and pushed
        again -> as the next callee uses them: SETUP's centred-text routine passes its string to strlen); the start
        address of a DGROUP string (below) -> offset; 'add/sub r16, imm' with the register next used as an address
        (following jumps only to a push: the CGA driver's 'add di, 1FB0h / jmp short top' steps to the next scan line)
        -> offset, or, just scaled ('shl', 'mul'), stored to the offset half of such a far pointer -> offset (a record
        of a DGROUP table: CHGEN's 'shl ax, cl / add ax, 7CCh'; EOB1's 'mov dx, 9 / imul dx / add ax, 0B894h / ... / mov
        [bx+0EF6Ah], ax / mov [bx+0EF6Ch], ds', pointers to blocks of the maze), or, just scaled, pushed as the
        offset half of a far pointer argument (DS or SS pushed before it) or as an argument the callee uses as an
        address -> offset (EOB1's 'push ds / mov ax, [d] / mov dx, 0F3h / imul dx / add ax, 0F582h / push ax': a party
        member's name), else -> constant; ahead of the string-start test, 'add/sub r16, imm' on a register just
        loaded as the offset half of a far pointer ('mov ax, [m+2] / mov dx, [m] / add dx, 1770h': a step within the
        block) or last stepped by another constant of 100h or more (the CGA interlace 'add di, 1FFEh / ... / sub di,
        1FB2h') -> constant; a value larger than both DGROUP's extent and the code segment -> constant;
        otherwise unsure. A stored code pointer, an address register or an address argument whose value lies outside
        both DGROUP and the code segment is a sentinel such as FFFFh -> constant. In a driver, AX or BX loaded in the
        init routine behind the entry jump with a value inside the driver (its link routine, its end) -> offset. A
        register loaded with 100h or more and not used before a conditional jump, then used as an address along the
        jump's fall-through path (a displacement of 100h or more makes it an index), -> offset: the register keeps its
        value on both paths (the TGA driver's 'mov bx, 30Ah / ... / or al, al / je N / mov ah, al / xlat cs:[bx]').
  disp  absolute operand ([disp]) through a segment register that holds a plain number (F000h, 40h: BIOS, video) ->
        constant, through CS past the end of the code segment -> offset when the address lands in DGROUP (INTRO's 'mov
        ax, cs:[8084h]' in seg05 reads DGROUP:28C4), else unsure (no symbol can name it: Y4), through any other ->
        offset; [bp+disp] through SS -> constant (frame; through another segment BP is an index, as in the rules below);
        the CS displacement of an indirect jump that reads a jump table the analysis decoded, equal to the table's start
        -> offset; [reg+disp] whose base the value flow knows as a table index -> offset, unless the value lies outside
        both DGROUP and the code segment ([bx-2]) -> constant; [reg+disp] through CS, or through DS or ES that the flow
        knows holds CS, with 100h <= disp < the segment's size -> offset into the code segment (a driver's size includes
        its uninitialised tail, MZ minalloc: EOB2 MGA's buffers at cs:250Ah and cs:260Ah), or below 100h where the bytes
        there are data (INTRO's keyboard tables at the start of its seg19: 'mov ax, cs:[si+70h]'); [reg+disp] through a
        segment register that holds the frame of an assembler module's own data segment inside DGROUP -> offset, small
        displacements too (the timer modules: 'mov ax, seg / mov ds, ax / mov [di+12h], bp'); a field displacement below
        100h -> constant; otherwise unsure, and then offset when another displacement of the same value in the same
        code segment is an offset (by a rule above or by run time, below: the same table, EOB1 seg06's [bx+175Ah]).
  data  relocated word -> not a candidate; the word before a relocated segment word (far pointer) -> offset; the words
        of C0's startup and exit records (6 bytes: call type and priority -> constant; a near routine -> offset in C0's
        code segment, and the padding after it -> constant; a far routine is a far pointer); the case values of a search
        switch -> constant; a null slot in a driver's slot table (an import the game fills when it links the driver) ->
        constant; switch and jump table entries -> offset (constant when the word lies past the end of the code segment:
        data after a table whose length was overestimated); inside a string (printable text up to a NUL, 4 bytes or
        more) or 0 -> constant; the start address of such a string in DGROUP past C0's _DATA -> offset (unsure next to
        an unsure word 100h or more away or to the same value, across zeros: a coincidence in a table of numbers, as
        in EOB1's maze coordinates read at the other alignment, string_neighbours); a value outside
        both DGROUP's extent and the code segments -> constant; an entry of a near pointer table (indexed by 'shl bx,
        1', the loaded word then used as an address or stored to a word variable that is loaded as one; the table runs
        while its words point at data in the same frame, up to the next address anything else names or its own entries
        point at), and of each list of pointers such a table points at when the loaded word is next loaded through ('mov
        bp, cs:[bp+T] / ... / mov bp, cs:[bp]': every graphics driver's glyph masks) -> offset; otherwise unsure. Data
        words are taken at even offsets, at every address a 16-bit absolute operand reads, at every address a hint row
        names, at every pointer table entry and at every switch's case values and targets (first, so that the words
        around them give way: EOB1 ovl01's key switch at cs:0d33h has its 20 words at odd addresses).

A hint row 'offset<TAB>addr<TAB>evidence' or 'const<TAB>addr<TAB>evidence' (hints.tsv, addr: the word's address,
'seg:off', 'oNNNN:off' or 'DGROUP:off') decides a word against every rule (rule 'hint'; docs/96-phase2.md §4).
An 'offset' row may name the address the word points to before the evidence, 'offset<TAB>addr<TAB>target<TAB>
evidence': the target's segment is the frame the emitter writes the offset in (a near code pointer in DGROUP).

A row of runtime.tsv beside hints.tsv (the same forms, written by tools/re/unsure.py from the run-time traces of
tools/oracle/optrace.py) decides a word that the rules leave unsure, or that only the field rule calls a constant
(SETUP's 'mov al, [bx+0AAh]', a table in DGROUP indexed by the video type; rule 'run time'; docs/96-phase2.md WP8).

Two ranges bound the candidates. DGROUP's extent runs from DGROUP to the stack segment (SS in the MZ header). And
C0's own _DATA (143 bytes in TC++ 1.00, the copyright banner and the RTL messages) comes first in DGROUP: an offset
below its end cannot move when the game's data does, so a value under it that no rule calls an offset is a
'constant' with the rule 'fixed (C0 _DATA)'. It could still be a near code pointer to the first routine of a code
segment; those are rare in the large model (code pointers are far, paired with a segment).

X6 is best effort (docs/94 §3): the unsure words are the input to Phase 2's padding tests.
"""
import collections, glob, hashlib, os, re, struct, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from capstone import x86_const as X  # noqa: E402
from image import Program  # noqa: E402
import cfg  # noqa: E402
import flow  # noqa: E402

CLASSES = ('offset', 'constant', 'unsure')
LOGIC = {X.X86_INS_AND, X.X86_INS_OR, X.X86_INS_XOR, X.X86_INS_TEST, X.X86_INS_CMP, X.X86_INS_SHL, X.X86_INS_SHR,
         X.X86_INS_SAR, X.X86_INS_ROL, X.X86_INS_ROR, X.X86_INS_RCL, X.X86_INS_RCR, X.X86_INS_IMUL, X.X86_INS_ENTER,
         X.X86_INS_RET, X.X86_INS_RETF, X.X86_INS_INT, X.X86_INS_IN, X.X86_INS_OUT}
ARITH = {X.X86_INS_ADD, X.X86_INS_SUB, X.X86_INS_ADC, X.X86_INS_SBB, X.X86_INS_MUL, X.X86_INS_DIV, X.X86_INS_IDIV,
         X.X86_INS_IMUL, X.X86_INS_NEG, X.X86_INS_INC, X.X86_INS_DEC}
STRING = {X.X86_INS_MOVSB, X.X86_INS_MOVSW, X.X86_INS_LODSB, X.X86_INS_LODSW, X.X86_INS_STOSB, X.X86_INS_STOSW,
          X.X86_INS_SCASB, X.X86_INS_SCASW, X.X86_INS_CMPSB, X.X86_INS_CMPSW}
REG16 = {X.X86_REG_AX: 'ax', X.X86_REG_BX: 'bx', X.X86_REG_CX: 'cx', X.X86_REG_DX: 'dx', X.X86_REG_SI: 'si',
         X.X86_REG_DI: 'di', X.X86_REG_BP: 'bp'}
PARTS = {X.X86_REG_AL: X.X86_REG_AX, X.X86_REG_AH: X.X86_REG_AX, X.X86_REG_BL: X.X86_REG_BX,
         X.X86_REG_BH: X.X86_REG_BX, X.X86_REG_CL: X.X86_REG_CX, X.X86_REG_CH: X.X86_REG_CX,
         X.X86_REG_DL: X.X86_REG_DX, X.X86_REG_DH: X.X86_REG_DX}
ADDR = re.compile(r'^(?:[0-9a-fA-F]{4}|o[0-9a-fA-F]{4}|DGROUP):[0-9a-fA-F]{4}$')   # a hint's target column
SEGREGS = {X.X86_REG_DS, X.X86_REG_CS, X.X86_REG_SS, X.X86_REG_ES}
# INT 21h functions with a DS:DX buffer or name: print string, buffered input, set DTA, set vector, mkdir, rmdir,
# chdir, create, open, read, write, delete, attributes, exec, find first, rename, create temp, create new.
DOS_DX = {0x09, 0x0A, 0x1A, 0x25, 0x39, 0x3A, 0x3B, 0x3C, 0x3D, 0x3F, 0x40, 0x41, 0x43, 0x4B, 0x4E, 0x56, 0x5A,
          0x5B}
# INT 33h functions with an ES:DX handler: set the user event routine, swap it, set an alternate one.
MOUSE_DX = {0x0C, 0x14, 0x18}
BRANCH = {X.X86_INS_CALL, X.X86_INS_JMP, X.X86_INS_LOOP, X.X86_INS_JCXZ}
KEPT = {X.X86_REG_SI, X.X86_REG_DI}                    # Borland C callees keep SI and DI (register variables)
IMPLICIT_AX = {X.X86_INS_MUL, X.X86_INS_IMUL, X.X86_INS_DIV, X.X86_INS_IDIV}   # one operand: AX (DX:AX) implicit


def full(r):
    return PARTS.get(r, r)


def find_runtime(prog):
    """The rows of derived/re/<game>/<program>/runtime.tsv whose 'sha1' row matches this program."""
    sha1 = hashlib.sha1(prog.data).hexdigest()
    for path in glob.glob(os.path.join(cfg.HINTS_DIR, '*', '*', 'runtime.tsv')):
        rows = cfg.load_hints(path)
        if ['sha1', sha1] in rows:
            return rows
    return []


class Offsets:
    def __init__(self, path, a=None):
        self.p = p = a.p if a else Program(path)
        self.a = a or cfg.analyse(p)
        self.fl = flow.Flow(self.a)
        self.rows = []                                    # (kind, space, at, value, class, rule)
        self.dg_lo = p.dgroup * 16 if p.dgroup is not None and p.kind != 'driver' else None
        if self.dg_lo is not None and p.ss > p.dgroup:
            self.dg_size = min(0x10000, (p.ss - p.dgroup) * 16)
        elif self.dg_lo is not None:
            self.dg_size = min(0x10000, len(p.image) - self.dg_lo + p.minalloc * 16)
        else:
            self.dg_size = 0
        self.floor = 0                                    # end of C0's _DATA at the start of DGROUP
        for h in self.a.lib:
            if h.mod.name.upper().startswith('C0') and self.dg_lo is not None:
                self.floor = sum(s.length for s in h.mod.segments[1:] if s.name == '_DATA')
        self.hint_class = {}                              # (space, at) -> class from hints.tsv 'offset'/'const' rows
        self.targets = {}                                 # (space, at) -> (space, address, segment) the offset names:
        #                                                   a hint row's target, or a startup record's routine
        for h in self.a.hints:
            if h[0] in ('offset', 'const') and len(h) >= 2:
                space, at, _cs = self.a.parse_addr(h[1])
                self.hint_class[(space, at)] = 'offset' if h[0] == 'offset' else 'constant'
                if h[0] == 'offset' and len(h) >= 4 and ADDR.match(h[2]):
                    self.targets[(space, at)] = self.a.parse_addr(h[2])
        self.runtime = {}                                 # (space, at) -> class from runtime.tsv (unsure words only)
        self.field_runtime = set()                        # of them, those the field rule had called constants
        for h in find_runtime(p):
            if h[0] in ('offset', 'const') and len(h) >= 2:
                space, at, _cs = self.a.parse_addr(h[1])
                self.runtime[(space, at)] = 'offset' if h[0] == 'offset' else 'constant'
        self.fixups = {sp: set(p.fixup_sites(sp)) for sp in p.spaces()}
        self.far_local_stores = self._far_local_stores()
        self.pointer_stores = self._pointer_stores()
        self.ptr_vars = self._pointer_vars()              # locations of word variables loaded as near pointers
        self.ptr_tables = {}                              # (space, linear base) -> frame: near pointer tables (X6)
        self.ptr_lists = set()                            # those of them whose entries point at pointer lists
        # (space, site) -> address of the first target word: the jump table an indirect jump at site reads
        self.table_at = {(sp, site): base for sp, site, base, _n, _t in self.a.all_tables()}
        self.param_use = {}                               # (function key, bp displacement) -> 'address'/'value'/None
        self.find_strings()
        self.code_words()
        self.same_tables()
        self.data_words()
        self.string_neighbours()

    def string_neighbours(self):
        """A data word that equals a string start is a pointer when its neighbours look like a pointer table's: other
        offsets, other words near its value, or zeros. Next to an unsure word 100h or more away, or to the same
        value, it is a coincidence and stays unsure; across a zero, the word after that decides. EOB1's maze
        coordinates at DGROUP:1E75h, words such as 0FFFCh and 26h, read at the other alignment give 26FFh, a
        string's start: pad2 moved it to 2701h, the coordinate became 1FCh, and an item was drawn 512 lines lower
        (tick 13507 in eob1-combat). The frequency tables (7121h, 6AC7h, 64C6h ...) had such words too."""
        data = {(r[1], r[2]): i for i, r in enumerate(self.rows) if r[0] == 'data'}

        def near(sp, at, v):
            k = data.get((sp, at))
            if k is None:
                return 'ok'
            w, cls = self.rows[k][3], self.rows[k][4]
            if w == v:
                return 'bad'
            if cls == 'unsure':
                return 'ok' if abs(w - v) < 0x100 else 'bad'
            return 'zero' if w == 0 else 'ok'

        for i, (kind, sp, at, v, cls, rule) in enumerate(self.rows):
            if kind != 'data' or rule != 'string start':
                continue
            for step in (-2, 2):
                n = near(sp, at + step, v)
                if n == 'zero':
                    n = near(sp, at + 2 * step, v)
                if n == 'bad':
                    self.rows[i] = (kind, sp, at, v, 'unsure', '')
                    break

    def same_tables(self):
        """An unsure displacement equal to one decided as an offset in the same code segment (or overlay) names the
        same table: EOB1's seg06 reads 'ds:[bx+175Ah]' eight times, two of them executed in the replays (run time:
        a table base), and pad2 broke at the six others (tick 9645 in eob1-camp, a wrong number to sprintf)."""
        def seg(sp, at):
            return (sp, self.p.code_seg_of(at)) if sp == 'r' else (sp, None)
        known = {(seg(sp, at), v) for kind, sp, at, v, cls, _r in self.rows if kind == 'disp' and cls == 'offset'}
        for i, (kind, sp, at, v, cls, rule) in enumerate(self.rows):
            # not the CS-relative ones past the end of the code segment, which no symbol can name
            if kind == 'disp' and cls == 'unsure' and not rule and (seg(sp, at), v) in known:
                self.rows[i] = (kind, sp, at, v, 'offset', 'same displacement as a table base in this segment')

    # -- helpers -----------------------------------------------------------------------------------------------
    def seg_size(self, space, cs):
        lo, hi = self.a.region(space, cs)
        if space == 'r' and self.p.kind == 'driver':
            hi += self.p.minalloc * 16                    # the driver's uninitialised tail (MZ minalloc): buffers
        return hi - lo if space == 'r' else hi

    def _code_data(self, space, cs, v):
        """The byte at offset v of code segment cs (or of the overlay) is data or a table, not code."""
        lo, hi = self.a.region(space, cs)
        k = (cs * 16 if space == 'r' else 0) + v
        return lo <= k < hi and self.a.cls[space][k] in (cfg.DATA, cfg.TABLE)

    def _module_frame(self, seg):
        """seg is a frame inside DGROUP other than DGROUP's own: an assembler module's data segment."""
        return self.dg_lo is not None and seg != self.p.dgroup and self.dg_lo <= seg * 16 < self.dg_lo + self.dg_size

    def in_range(self, v, space, cs):
        return v < self.dg_size or v < self.seg_size(space, cs)

    def add(self, kind, space, at, value, cls, rule):
        if (space, at) in self.hint_class:
            cls, rule = self.hint_class[(space, at)], 'hint'
        elif (cls == 'unsure' or rule == 'field displacement') and (space, at) in self.runtime:
            if rule == 'field displacement':
                self.field_runtime.add((space, at))
            cls, rule = self.runtime[(space, at)], 'run time'
        self.rows.append((kind, space, at, value, cls, rule))

    def _pointer_stores(self):
        """Store sites whose immediate reaches a resolved indirect call or jump: (space, site). A site that only the
        address-taken fallback resolved (every function whose address the program takes, cfg.py) says little about
        the words stored to its location, a field at an offset behind any pointer: there only the entry offsets of
        its targets count. EOB1's 'les bx, [bp+0Ch] / mov word ptr es:[bx], 16h' stores a limit through a pointer
        argument, and a far call through field 0 of some other pointer had made the 16h a label in ovl05 (pad16
        compared with 26h and parted at tick 26080 in eob1-newparty)."""
        out = set()
        fl = self.fl
        for f in self.a.funcs.values():
            for site, kind, t in f.resolved:
                loc, far = fl.site_location(f, site)
                if loc is None:
                    continue
                entries = {int(x.rsplit(':', 1)[1], 16) for x in t} if kind.endswith('(address-taken)') else None
                for v, fk, s in fl.stores.get(loc, ()):
                    if v[0] == 'imm' and v[1] and (entries is None or v[1] in entries):
                        out.add((fk[0], s))
        return out

    def _abs_loc(self, f, ins, o):
        """The location of an absolute word operand, ('lin', a) or ('ovl', space, a), or None."""
        if o.type != X.X86_OP_MEM or o.size != 2 or o.mem.base or o.mem.index:
            return None
        regs, sregs = self.fl.states.get(f.key, {}).get(ins.off, ({}, {}))
        loc = self.fl._loc(f, ins, o, regs, sregs)
        return loc if loc and loc[0] in ('lin', 'ovl') else None

    def _far_local_stores(self):
        """Stores 'mov [bp+d], r16' or 'mov word ptr [bp+d], imm' to the offset half of a far pointer the function
        builds in its frame: it also stores DS or SS to [bp+d+2] and loads the pair with LES or LDS, or pushes it
        ('mov [bp-2], ds / mov [bp-4], ax / les bx, [bp-4]': CHGEN's window records; 'mov [bp-2], ds / mov word ptr
        [bp-4], 3DEh / ... / push [bp-2] / push [bp-4]': a format string of CHGEN's). (space, store offset)."""
        out = set()
        for f in self.a.funcs.values():
            insn = self.a.insn[f.space]
            loads, segs, stores = set(), set(), []
            prev = None                                   # the last 'push [bp+d]': (offset after it, d)
            for off in sorted(f.insns):
                ins = insn[off]
                ops = ins.raw.operands
                if ins.id == X.X86_INS_PUSH and len(ops) == 1 and ops[0].type == X.X86_OP_MEM and \
                        ops[0].mem.base == X.X86_REG_BP and not ops[0].mem.index:
                    d = ops[0].mem.disp & 0xFFFF
                    if prev is not None and prev[0] == off and (prev[1] - d) & 0xFFFF == 2:
                        loads.add(d)                      # 'push [bp+d+2] / push [bp+d]': the pair as an argument
                    prev = (off + ins.size, d)
                    continue
                if len(ops) != 2:
                    continue
                m = ops[1] if ops[1].type == X.X86_OP_MEM else ops[0] if ops[0].type == X.X86_OP_MEM else None
                if m is None or m.mem.base != X.X86_REG_BP or m.mem.index or \
                        m.mem.segment not in (X.X86_REG_INVALID, X.X86_REG_SS):
                    continue
                d = m.mem.disp & 0xFFFF
                if ins.id in (X.X86_INS_LES, X.X86_INS_LDS) and m is ops[1]:
                    loads.add(d)
                elif ins.id == X.X86_INS_MOV and m is ops[0] and ops[1].type == X.X86_OP_REG:
                    if ops[1].reg in (X.X86_REG_DS, X.X86_REG_SS):
                        segs.add(d)
                    elif ops[1].reg in REG16:
                        stores.append((off, d))
                elif ins.id == X.X86_INS_MOV and m is ops[0] and ops[1].type == X.X86_OP_IMM and m.size == 2:
                    stores.append((off, d))
            for off, d in stores:
                if d in loads and (d + 2) & 0xFFFF in segs:
                    out.add((f.space, off))
        return out

    def _scaled_before(self, sp, ins, r):
        """Register r was scaled just before ins: 'shl r, n' or 'shl r, cl', or 'mul'/'imul' for AX (an index into
        an array of records); or a register added to r just before was ('shl ax, 1 / shl ax, 1 / pop dx / add dx, ax /
        add dx, 30E6h': EOB2's seg05 picks a row of EoB2MonsterProximityTable)."""
        regs = {full(r)}
        for o in self._prev_insns(sp, ins.off, 3):
            ops = o.raw.operands
            if o.id in (X.X86_INS_SHL, X.X86_INS_SAL) and ops and ops[0].type == X.X86_OP_REG and \
                    full(ops[0].reg) in regs:
                return True
            if o.id in (X.X86_INS_MUL, X.X86_INS_IMUL) and len(ops) == 1 and X.X86_REG_AX in regs:
                return True
            if o.id in cfg.RETURNS or o.id in BRANCH or X.X86_GRP_JUMP in o.raw.groups:
                return False
            if o.id == X.X86_INS_ADD and len(ops) == 2 and ops[0].type == X.X86_OP_REG and \
                    ops[1].type == X.X86_OP_REG and full(ops[0].reg) in regs and full(ops[1].reg) not in SEGREGS:
                regs.add(full(ops[1].reg))
                continue
            if o.id == X.X86_INS_POP and ops and ops[0].type == X.X86_OP_REG and full(ops[0].reg) in regs \
                    and len(regs) > 1:
                regs.discard(full(ops[0].reg))       # pushed earlier: the other addend may still be scaled
                continue
            if any(op.type == X.X86_OP_REG and full(op.reg) in regs for op in ops[:1]) and \
                    o.id not in (X.X86_INS_SHL, X.X86_INS_SAL):
                return False                         # loaded ('mov dx, [bp+6] / add dx, ax / add dx, 0DDh': a field)
        return False

    def _pointer_vars(self):
        """Word variables that hold a near pointer: 'mov r16, [M]' with the register next used as an address, or
        'add r16, [M]' on a register next used as one ('mov si, [3f47h] / mov al, [bx+si]' and 'add bx, [3f4bh] /
        mov si, [bx]' in EOB1's AdLib code, DS = CS): the locations of M."""
        out = set()
        for f in self.a.funcs.values():
            for off in f.insns:
                ins = self.a.insn[f.space][off]
                ops = ins.raw.operands
                if ins.id in (X.X86_INS_MOV, X.X86_INS_ADD) and len(ops) == 2 and ops[0].type == X.X86_OP_REG \
                        and ops[0].reg in REG16 and ops[1].type == X.X86_OP_MEM:
                    loc = self._abs_loc(f, ins, ops[1])
                    if loc is not None and self._first_use(f.space, ins, ops[0].reg) == 'address':
                        out.add(loc)
        return out

    def _to_pointer_var(self, f, ins, r):
        """The instruction after ins stores register r to a pointer variable (_pointer_vars)."""
        nxt = self._next_insns(f.space, ins.off, 1)
        if not nxt:
            return False
        ops = nxt[0].raw.operands
        return nxt[0].id == X.X86_INS_MOV and len(ops) == 2 and ops[1].type == X.X86_OP_REG and ops[1].reg == r \
            and self._abs_loc(f, nxt[0], ops[0]) in self.ptr_vars

    def _fixed_seg_use(self, sp, ins, o):
        """The memory operand o of ins goes through a segment register that holds a plain number (0: the
        interrupt vector table, 40h, A000h)."""
        f = self.a.funcs.get(self.a.owner[sp].get(ins.off))
        if f is None:
            return False
        _regs, sregs = self.fl.states.get(f.key, {}).get(ins.off, ({}, {}))
        return self.fl._resolve_seg(self.fl._segval(f, o, sregs))[0] == 'imm'

    def _ptr_load(self, f, ins, o, indexed):
        """ins loads a near pointer from a table: 'mov r16, word [b+T]' with the index doubled (indexed: the flow
        knows b as a table index of step 2, else 'shl b, 1' among the three instructions before), and r16 is next
        used as an address or stored to a pointer variable. Returns None, 'table', or 'lists' when r16 is next
        dereferenced as a word ('mov r, [r16]'): the table's entries point at lists of pointers (each graphics
        driver's glyph masks: 'shl bp, 1 / mov bp, cs:[bp+T] / ... / mov bp, cs:[bp]')."""
        sp, ops = f.space, ins.raw.operands
        if ins.id != X.X86_INS_MOV or len(ops) != 2 or ops[0].type != X.X86_OP_REG or full(ops[0].reg) != ops[0].reg \
                or o.size != 2:
            return None
        r, b = ops[0].reg, o.mem.base
        if not indexed:
            if not b or o.mem.index:
                return None
            shl = [q for q in self._prev_insns(sp, ins.off, 3) if q.id == X.X86_INS_SHL and len(q.raw.operands) == 2
                   and q.raw.operands[0].type == X.X86_OP_REG and q.raw.operands[0].reg == b
                   and q.raw.operands[1].type == X.X86_OP_IMM and q.raw.operands[1].imm == 1]
            if not shl:
                return None
        if self._first_use(sp, ins, r) != 'address' and not self._to_pointer_var(f, ins, r):
            return None
        for nxt in self._next_insns(sp, ins.off, 12):
            mem = [q for q in nxt.raw.operands if q.type == X.X86_OP_MEM and r in (q.mem.base, q.mem.index)]
            if not mem:
                continue
            q, nops = mem[0], nxt.raw.operands
            if nxt.id == X.X86_INS_MOV and len(nops) == 2 and nops[0].type == X.X86_OP_REG \
                    and full(nops[0].reg) == nops[0].reg and nops[1].type == X.X86_OP_MEM and q.size == 2 \
                    and q.mem.base == r and not q.mem.index and not q.mem.disp:
                return 'lists'
            break
        return 'table'

    def _next_insns(self, space, off, n):
        insn, out = self.a.insn[space], []
        k = off + insn[off].size
        while len(out) < n and k in insn:
            out.append(insn[k])
            k += insn[k].size
        return out

    def _flow_insns(self, space, off, n):
        """Up to n instructions that run after the one at off, following direct unconditional jumps ('mov si,
        [bp+4] / jmp short test': SETUP's string printer tests [si] at the loop's end)."""
        insn, out, seen = self.a.insn[space], [], set()
        k = off + insn[off].size
        while len(out) < n and k in insn and k not in seen:
            seen.add(k)
            i = insn[k]
            b = bytes(i.raw.bytes)
            if i.id == X.X86_INS_JMP and b[0] in (0xEB, 0xE9):
                k += i.size + (struct.unpack_from('<b', b, 1)[0] if b[0] == 0xEB else struct.unpack_from('<h', b, 1)[0])
                continue
            out.append(i)
            k += i.size
        return out

    def _prev_insns(self, space, off, n):
        insn, ends, out = self.a.insn[space], self.a.ends[space], []
        k = off
        while len(out) < n:
            k = ends.get(k)
            if k is None:
                break
            out.append(insn[k])
        return out

    def _is_seg_value(self, space, ins, op_index):
        """The operand is a segment value: a segment register or an immediate with a fixup."""
        o = ins.raw.operands[op_index]
        if o.type == X.X86_OP_REG:
            return o.reg in SEGREGS
        if o.type == X.X86_OP_IMM:
            return (ins.off + ins.raw.imm_offset) in self.fixups[space]
        return False

    # -- instructions -------------------------------------------------------------------------------------------
    def code_words(self):
        p, a = self.p, self.a
        for f in a.funcs.values():
            sp = f.space
            insn = a.insn[sp]
            for off in sorted(f.insns):
                ins = insn[off]
                if a.owner[sp].get(off) != f.key:
                    continue
                raw = ins.raw
                if raw.imm_size == 2 or (ins.id in (X.X86_INS_LCALL, X.X86_INS_LJMP)
                                         and raw.operands and raw.operands[0].type == X.X86_OP_IMM):
                    self.imm(f, ins)                     # ptr16:16 has imm_size 0 in Capstone
                if raw.disp_size == 2:
                    self.disp(f, ins)

    def imm(self, f, ins):
        sp, raw = f.space, ins.raw
        at = ins.off + raw.imm_offset
        ops = raw.operands
        if ins.id in (X.X86_INS_LCALL, X.X86_INS_LJMP) and ops and ops[0].type == X.X86_OP_IMM:
            # ptr16:16: Capstone's imm_offset is the segment word's (X5); the offset word comes before it
            v = struct.unpack_from('<H', bytes(raw.bytes), raw.imm_offset - 2)[0]
            if at in self.fixups[sp]:
                return self.add('imm', sp, at - 2, v, 'offset', 'far call target')
            return self.add('imm', sp, at - 2, v, 'constant', 'far call to a fixed segment')
        if at in self.fixups[sp]:
            return                                       # a segment word (X5)
        v = struct.unpack_from('<H', bytes(raw.bytes), raw.imm_offset)[0]
        if (ins.id in BRANCH or X.X86_GRP_JUMP in raw.groups) and ops and ops[0].type == X.X86_OP_IMM \
                and ins.id not in (X.X86_INS_LCALL, X.X86_INS_LJMP):
            return                                       # relative displacement
        if v == 0:
            seg = self._zero_code_start(sp, ins)
            if seg is not None:
                # setvect(3Fh, MK_FP(seg16_TEXT, 0)) in EOB1's INTRO.EXE: the handler is the segment's first byte,
                # which the padding moves
                self.targets.setdefault((sp, at), ('r', seg * 16, seg))
                return self.add('imm', sp, at, v, 'offset', 'far pointer to the start of a code segment')
            return self.add('imm', sp, at, v, 'constant', 'zero')
        if ins.id in LOGIC:
            return self.add('imm', sp, at, v, 'constant', 'logic or compare operand')
        if ins.id in (X.X86_INS_ADD, X.X86_INS_SUB) and ops[0].type == X.X86_OP_REG and ops[0].reg == X.X86_REG_SP:
            return self.add('imm', sp, at, v, 'constant', 'stack adjustment')
        if ins.id == X.X86_INS_MOV and ops[0].type == X.X86_OP_MEM:
            if (sp, ins.off) in self.pointer_stores:
                if not self.in_range(v, sp, f.cs):
                    return self.add('imm', sp, at, v, 'constant', 'code pointer sentinel, outside the program')
                return self.add('imm', sp, at, v, 'offset', 'code pointer stored')
            if self._far_store(sp, ins):
                return self.add('imm', sp, at, v, 'offset', 'far pointer stored')
            if (sp, ins.off) in self.far_local_stores and self.in_range(v, sp, f.cs) and v >= self.floor:
                return self.add('imm', sp, at, v, 'offset', 'offset of a far pointer built in the frame (DS:v)')
        if ins.id == X.X86_INS_MOV and ops[0].type == X.X86_OP_REG:
            nxt = self._next_insns(sp, ins.off, 1)
            o2 = nxt[0].raw.operands if nxt else ()
            if nxt and nxt[0].id == X.X86_INS_MOV and len(o2) == 2 and o2[0].type == X.X86_OP_REG \
                    and o2[0].reg in SEGREGS and o2[1].type == X.X86_OP_REG and o2[1].reg == ops[0].reg:
                return self.add('imm', sp, at, v, 'constant', 'segment value (moved to a segment register)')
            if self._far_pair(sp, ins):
                return self.add('imm', sp, at, v, 'offset', 'far pointer pair')
            if self.p.kind == 'driver' and f.key == ('r', 0) and ops[0].reg in (X.X86_REG_AX, X.X86_REG_BX) \
                    and v <= self.seg_size(sp, f.cs):
                # the init routine behind the entry jump returns AX = its link routine (the game calls it, EOB1
                # EOB.EXE's hints) and BX = its end, shifted into paragraphs: both move with the code
                return self.add('imm', sp, at, v, 'offset', 'driver init: link routine or end')
            if self._base_added(sp, f, ins, v):
                self.targets.setdefault((sp, at), ('r', f.cs * 16 + v, f.cs) if sp == 'r' else (sp, v, None))
                return self.add('imm', sp, at, v, 'offset', 'table base added to its own entries')
            use = self._first_use(sp, ins, ops[0].reg, index=True)
            if use == 'absolute':
                return self.add('imm', sp, at, v, 'constant', 'address register in a fixed segment')
            if use == 'indexed' and v <= 0x100:
                # 'mov bx, 0FFh / L: mov al, [bx+16A6h] / ... / dec bx / jge L': CHGEN counts the colours down
                # through a table of 256 flags; the table is the displacement, the register its index ('mov bx, 100h
                # / L: mov al, cs:[bx+322Ah] / ... / mov al, bl / dec al': the same from 256 in EOB2's XGA.OVL)
                return self.add('imm', sp, at, v, 'constant', 'index of a table at the displacement')
            if use in ('address', 'indexed'):
                if not self.in_range(v, sp, f.cs):
                    return self.add('imm', sp, at, v, 'constant', 'address register, value outside the program')
                return self.add('imm', sp, at, v, 'offset', 'register used as address')
            if use == 'stored':
                if not self.in_range(v, sp, f.cs):
                    return self.add('imm', sp, at, v, 'constant', 'code pointer sentinel, outside the program')
                return self.add('imm', sp, at, v, 'offset', 'code pointer stored')
            if use == 'dos buffer':
                return self.add('imm', sp, at, v, 'offset', 'DOS DS:DX buffer')
            if use == 'far local' and self.in_range(v, sp, f.cs) and v >= self.floor:
                return self.add('imm', sp, at, v, 'offset', 'offset of a far pointer built in the frame (DS:v)')
            if use == 'far stored' and self.in_range(v, sp, f.cs) and v >= self.floor:
                return self.add('imm', sp, at, v, 'offset', 'far pointer stored')
            if use == 'mouse handler' and sp == 'r' and v < self.seg_size(sp, f.cs):
                self.targets.setdefault((sp, at), ('r', f.cs * 16 + v, f.cs))
                return self.add('imm', sp, at, v, 'offset', 'mouse event handler (INT 33h ES:DX, ES = CS)')
            if use == 'pushed':
                arg = self._pushed_arg(f, ins, ops[0].reg)
                if arg == 'address':
                    if not self.in_range(v, sp, f.cs):
                        return self.add('imm', sp, at, v, 'constant', 'address argument, value outside the program')
                    return self.add('imm', sp, at, v, 'offset', 'argument used as address')
                if arg == 'value':
                    return self.add('imm', sp, at, v, 'constant', 'argument used as value')
            if use == 'arith' and self._pointer_compare(sp, ins, ops[0].reg) and self._named_in(f, ins, v):
                # 'mov cx, 0C1h / xor cx, si / or ax, cx / ... / je': the EGA driver's test whether the caller
                # passed back its own state block at cs:00c1h, which the function also addresses
                self.targets.setdefault((sp, at), ('r', f.cs * 16 + v, f.cs) if sp == 'r' else (sp, v, None))
                return self.add('imm', sp, at, v, 'offset', 'pointer compared')
            if use in ('count', 'port', 'function', 'arith'):
                return self.add('imm', sp, at, v, 'constant', 'register used as ' + use)
            if use is None and v >= 0x100 and self.in_range(v, sp, f.cs) and \
                    self._first_use(sp, ins, ops[0].reg, index=True, through=True, limit=64) == 'address':
                # 'mov bx, 30Ah / L: mov cx, [bp-0Ah] / M: lodsb / or al, al / je N / mov ah, al / xlat cs:[bx]': the
                # TGA driver's mask table; a conditional jump keeps the register on both of its paths. Further
                # away in EOB1's MCGA.OVL: 'mov bx, 30Ch' sets up a sprite blit, its xlat comes 35 instructions on
                return self.add('imm', sp, at, v, 'offset', 'register used as address past a conditional jump')
            if use is None and v >= 0x100 and self.in_range(v, sp, f.cs):
                uses = self._uses_on_paths(sp, ins, ops[0].reg, index=True)
                if 'address' in uses and uses <= {'address', None}:
                    # 'mov dx, 1F9h / cmp [bp-16h], 0 / je L / mov dx, [bp-14h] / ... / L: ... / xchg bx, dx / xlat
                    # cs:[bx]' in EOB1's CGA.OVL: the table is used on the jump's path, the fall-through overwrites DX
                    return self.add('imm', sp, at, v, 'offset', 'register used as address on a later path')
        if ins.id in ARITH and ops[0].type == X.X86_OP_REG and self._far_offset_before(sp, ins, ops[0].reg):
            # 'mov ax, [d_e4d0] / mov dx, [d_e4ce] / add dx, 1770h / mov [d_eee6], ax / mov [d_eee4], dx': EOB2's
            # seg03 carves buffers out of a far block, 6000 bytes on; 1770h is also a string's start in DGROUP. Found
            # by pad2's eob2-ega (a portrait copied 2 bytes off at tick 11,963, drawn at tick 32,278)
            return self.add('imm', sp, at, v, 'constant', 'step within the block a far pointer names')
        if ins.id in (X.X86_INS_ADD, X.X86_INS_SUB) and ops[0].type == X.X86_OP_REG and \
                self._stepped_before(sp, ins, ops[0].reg):
            # 'add di, 1FFEh / call near ptr blit / sub di, 1FB2h / call near ptr blit': EOB1's seg21 walks the CGA
            # screen's interlaced lines; 1FB2h is also a string's start in EOB1's DGROUP. Found by pad2's eob1-cga (a
            # wall drawn 2 bytes off at tick 16,764)
            return self.add('imm', sp, at, v, 'constant', 'step of a pointer stepped before')
        if self.dg_lo is not None and v in self.starts:
            return self.add('imm', sp, at, v, 'offset', 'string start')
        if ins.id in ARITH and ops[0].type == X.X86_OP_REG:
            # without following jumps: 'add di, 1FB0h / jmp short top' steps a pointer to the next scan line (the
            # CGA driver's interlace), and the loop's top uses DI as an address
            use = self._first_use(sp, ins, ops[0].reg, follow=False, index=True)
            # but a push behind a jump counts: 'push ds / ... / add ax, 0F597h / jmp short L / ... L: push ax', EOB1
            # ovl01's far pointers into a party member's record
            if use is None and self._first_use(sp, ins, ops[0].reg) in ('pushed', 'far local', 'far stored'):
                use = self._first_use(sp, ins, ops[0].reg)  # and a far pointer stored there: 'imul dx / add ax,
                #                                             0E691h / jmp short L / ... L: mov [d_cc2c], ds / mov
                #                                             [d_cc2a], ax', EOB2's seg12
            if use in ('address', 'indexed') and self._address_before(sp, ins, ops[0].reg):
                # 'stosb / ... / add si, 6 / add di, 1FFEh / ... / stosb': a pointer in use stepped to the next scan
                # line of the CGA screen (EOB1's seg21 and EOB2's seg23 blit the CGA screen this way)
                return self.add('imm', sp, at, v, 'constant', 'step of a pointer in use')
            if use == 'address':
                return self.add('imm', sp, at, v, 'offset', 'added to an address register')
            if use == 'indexed' and v <= 0x100:
                # 'neg bx / add bx, 100h / ... / mov cs:[bx+2F2Bh], al': 256 less a count, the index of a table at
                # the displacement (EOB2's XGA.OVL fills its colour table)
                return self.add('imm', sp, at, v, 'constant', 'added to the index of a table at the displacement')
            if use == 'indexed':
                return self.add('imm', sp, at, v, 'offset', 'added to an address register')
            if use in ('far local', 'far stored') and ins.id == X.X86_INS_ADD and \
                    self._scaled_before(sp, ins, ops[0].reg) and self.in_range(v, sp, f.cs) and v >= self.floor:
                # 'shl ax, cl / add ax, 7CCh / mov [bp-2], ds / mov [bp-4], ax / les bx, [bp-4]': the address of a
                # record in a table in DGROUP (CHGEN's windows, 16 bytes each); 'mov dx, 9 / imul dx / add ax,
                # 0B894h / ... / mov [bx+0EF6Ah], ax / mov [bx+0EF6Ch], ds', EOB1's pointers to blocks of the maze
                return self.add('imm', sp, at, v, 'offset', 'table base added to a scaled index (far pointer)')
            seg = use == 'pushed' and self._seg_pushed_before(f, ins, ops[0].reg)
            if use == 'pushed' and ins.id == X.X86_INS_ADD and self._scaled_before(sp, ins, ops[0].reg) and \
                    self.in_range(v, sp, f.cs) and v >= self.floor and \
                    (seg or self._pushed_arg(f, ins, ops[0].reg) == 'address'):
                # 'push ds / mov ax, [d_dcb0] / mov dx, 0F3h / imul dx / add ax, 0F582h / push ax / call far': the
                # name of a party member (EOB1's records of 0F3h bytes at DGROUP:F580h) passed as a far pointer
                return self.add('imm', sp, at, v, 'offset', 'table base added to a scaled index (pointer argument)')
            if seg and ins.id == X.X86_INS_ADD and self.in_range(v, sp, f.cs) and v >= self.floor and \
                    self._indexed_base_in(f, v):
                # the index is not scaled, but the function reads the table through DS too: 'push ds / mov ax, si /
                # add ax, 0F1ECh / push ax / ... / call far _strcpy' next to 'mov al, [si+0F1ECh]', EOB2's word wrap
                # (not 'mov ax, [bp-4] / add ax, 97h / push [bp-2] / push ax', a field of a record far away)
                return self.add('imm', sp, at, v, 'offset', 'table base added to an index (far pointer argument)')
            return self.add('imm', sp, at, v, 'constant', 'arithmetic operand')
        if not self.in_range(v, sp, f.cs):
            return self.add('imm', sp, at, v, 'constant', 'out of range')
        if v < self.floor:
            return self.add('imm', sp, at, v, 'constant', 'fixed (C0 _DATA)')
        self.add('imm', sp, at, v, 'unsure', '')

    def _address_before(self, sp, ins, r):
        """Register r is used as an address in the run before the instruction (up to 12 instructions back along the
        straight line, through arithmetic on r itself), so ins steps a pointer that is already in use."""
        r = full(r)
        for o in self._prev_insns(sp, ins.off, 12):
            ops = o.raw.operands
            if any(x.type == X.X86_OP_MEM and r in (x.mem.base, x.mem.index) for x in ops) or \
                    o.id in STRING and r in (X.X86_REG_SI, X.X86_REG_DI):
                return True
            if any(x.type == X.X86_OP_REG and full(x.reg) == r for x in ops) and \
                    not (o.id in ARITH and ops[0].type == X.X86_OP_REG and full(ops[0].reg) == r):
                return False                         # loaded or read some other way: not known to be a pointer
            if o.id in cfg.RETURNS or o.id in BRANCH or X.X86_GRP_JUMP in o.raw.groups:
                return False
        return False

    def _stepped_before(self, sp, ins, r):
        """Register r was last changed, up to 12 instructions back along the straight line, by adding or subtracting
        a constant of 100h or more that is not a string's start, with string instructions and direct near calls in
        between: ins steps the same pointer again."""
        r = full(r)
        for o in self._prev_insns(sp, ins.off, 12):
            ops = o.raw.operands
            if o.id in (X.X86_INS_ADD, X.X86_INS_SUB) and len(ops) == 2 and ops[0].type == X.X86_OP_REG \
                    and full(ops[0].reg) == r:
                if ops[1].type != X.X86_OP_IMM:
                    return False
                w = ops[1].imm & 0xFFFF
                return w >= 0x100 and w not in self.starts and (o.off + o.raw.imm_offset) not in self.fixups[sp]
            if o.id in STRING or o.id == X.X86_INS_CALL and ops and ops[0].type == X.X86_OP_IMM:
                continue
            if o.id in cfg.RETURNS or o.id in BRANCH or X.X86_GRP_JUMP in o.raw.groups:
                return False
            if any(full(x) == r for x in o.raw.regs_access()[1]):
                return False                         # r is set some other way
        return False

    def _far_offset_before(self, sp, ins, r):
        """Register r holds the offset word of a far pointer that the instructions just before read in two halves
        ('mov ax, [m+2] / mov r, [m]', either order, up to 4 instructions back, r untouched since)."""
        r = full(r)
        loads, mine = {}, None
        for o in self._prev_insns(sp, ins.off, 4):
            ops = o.raw.operands
            if o.id in cfg.RETURNS or o.id in BRANCH or X.X86_GRP_JUMP in o.raw.groups:
                break
            if o.id == X.X86_INS_MOV and len(ops) == 2 and ops[0].type == X.X86_OP_REG and ops[0].size == 2 \
                    and ops[1].type == X.X86_OP_MEM and ops[0].reg not in SEGREGS:
                m = ops[1].mem
                key = (m.segment, m.base, m.index)
                if full(ops[0].reg) == r:
                    if mine is None:
                        mine = (key, m.disp & 0xFFFF)
                    continue
                loads.setdefault(full(ops[0].reg), (key, m.disp & 0xFFFF))
                continue
            if mine is None and any(full(x) == r for x in sum(o.raw.regs_access(), [])):
                return False                         # r is set or read some other way first ('imul dx' too)
        if mine is None:
            return False
        return any(k == mine[0] and d == (mine[1] + 2) & 0xFFFF for k, d in loads.values())

    def _indexed_base_in(self, f, v):
        """Function f has an indexed operand in DS with displacement v ('mov al, [si+0F1ECh]')."""
        insn = self.a.insn[f.space]
        return any(o.type == X.X86_OP_MEM and (o.mem.base or o.mem.index) and o.mem.disp & 0xFFFF == v and
                   o.mem.segment in (X.X86_REG_INVALID, X.X86_REG_DS) and X.X86_REG_BP not in (o.mem.base, o.mem.index)
                   for off in f.insns for o in insn[off].raw.operands)

    def _pointer_compare(self, sp, ins, r):
        """Register r, just loaded, is first read by 'xor/cmp r, a' or 'cmp a, r' with a an address register."""
        r = full(r)
        for nxt in self._next_insns(sp, ins.off, 12):
            ops = nxt.raw.operands
            regs = [full(o.reg) for o in ops if o.type == X.X86_OP_REG]
            if r not in regs and not any(o.type == X.X86_OP_MEM and r in (o.mem.base, o.mem.index) for o in ops):
                if nxt.id in BRANCH or X.X86_GRP_JUMP in nxt.raw.groups or nxt.id in cfg.RETURNS:
                    return False
                continue
            return nxt.id in (X.X86_INS_XOR, X.X86_INS_CMP) and len(regs) == 2 and \
                any(x in (X.X86_REG_SI, X.X86_REG_DI, X.X86_REG_BX, X.X86_REG_BP) for x in regs if x != r)
        return False

    def _named_in(self, f, ins, v):
        """Another instruction of function f addresses v: an absolute operand [v], or 'mov r16, v' with the register
        next used as an address."""
        sp = f.space
        for off in f.insns:
            o2 = self.a.insn[sp][off]
            if off == ins.off:
                continue
            ops = o2.raw.operands
            if any(o.type == X.X86_OP_MEM and not o.mem.base and not o.mem.index and o.mem.disp & 0xFFFF == v
                   for o in ops):
                return True
            if o2.id == X.X86_INS_MOV and len(ops) == 2 and ops[0].type == X.X86_OP_REG and ops[0].reg in REG16 \
                    and ops[1].type == X.X86_OP_IMM and ops[1].imm & 0xFFFF == v \
                    and self._first_use(sp, o2, ops[0].reg) == 'address':
                return True
        return False

    def _zero_code_start(self, sp, ins):
        """For 'mov r, 0' (or 'mov word ptr [m], 0') that is the offset half of a far pointer whose segment half is a
        relocated code segment whose code starts at its offset 0: that segment, else None."""
        ops = ins.raw.operands
        cands = []
        if ins.id == X.X86_INS_MOV and ops and ops[0].type == X.X86_OP_REG and ops[0].reg not in SEGREGS:
            r = ops[0].reg
            for o in self._prev_insns(sp, ins.off, 2) + self._next_insns(sp, ins.off, 2):
                oo = o.raw.operands
                if o.id == X.X86_INS_MOV and len(oo) == 2 and oo[0].type == X.X86_OP_REG and oo[0].reg != r \
                        and oo[1].type == X.X86_OP_IMM:
                    cands.append(o)
            prev = self._prev_insns(sp, ins.off, 2)
            nxt = self._next_insns(sp, ins.off, 1)
            if len(prev) == 2 and nxt and nxt[0].id == X.X86_INS_PUSH and prev[0].id == X.X86_INS_PUSH \
                    and prev[1].id == X.X86_INS_MOV and prev[1].raw.operands[1].type == X.X86_OP_IMM:
                cands.append(prev[1])
        elif ins.id == X.X86_INS_MOV and ops and ops[0].type == X.X86_OP_MEM:
            o = ops[0]
            for nxt in self._next_insns(sp, ins.off, 3):
                no = nxt.raw.operands
                if nxt.id == X.X86_INS_MOV and len(no) == 2 and no[0].type == X.X86_OP_MEM \
                        and no[0].mem.base == o.mem.base and no[0].mem.index == o.mem.index \
                        and no[0].mem.segment == o.mem.segment and (no[0].mem.disp - o.mem.disp) & 0xFFFF == 2 \
                        and no[1].type == X.X86_OP_IMM:
                    cands.append(nxt)
        for o in cands:
            site = o.off + o.raw.imm_offset
            if site not in self.fixups[sp]:
                continue
            seg = self.p.resolve_fixup(sp, site)
            ext = self.p.code_segments.get(seg)
            if seg is not None and ext is not None and ext[0] == seg * 16:
                return seg
        return None

    def _far_store(self, sp, ins):
        """'mov word ptr [m], imm' (or a register) with a segment stored to [m+2] within 3 instructions after it, or
        before it ('mov [bx+0DEDEh], ds / mov [bx+0DEDCh], ax' in EOB2's ovl01; not ES there, which holds a heap
        block in 'mov [di+2], es / mov word ptr [di], 4', farheapcheck)."""
        o = ins.raw.operands[0]
        after = self._next_insns(sp, ins.off, 3)
        for nxt in after + self._prev_insns(sp, ins.off, 3):
            no = nxt.raw.operands
            if nxt.id == X.X86_INS_MOV and len(no) == 2 and no[0].type == X.X86_OP_MEM \
                    and no[0].mem.base == o.mem.base and no[0].mem.index == o.mem.index \
                    and no[0].mem.segment == o.mem.segment and (no[0].mem.disp - o.mem.disp) & 0xFFFF == 2:
                if nxt not in after and no[1].type == X.X86_OP_REG and no[1].reg == X.X86_REG_ES:
                    return False
                return self._is_seg_value(sp, nxt, 1)
        return False

    def _base_added(self, sp, f, ins, v):
        """'mov r, T' and, within 6 instructions, 'add/sub [reg+T], r' through CS (or DS/ES holding CS): a table
        that turns its entries from offsets relative to itself into offsets ('mov ax, 416h / l: add [di+416h], ax'
        in EOB1's INTRO.EXE, the table at cs:0416h that the game fills from a file)."""
        r = ins.raw.operands[0].reg
        if v < 0x100 or not self.in_range(v, sp, f.cs):
            return False
        for o in self._next_insns(sp, ins.off, 6):
            ops = o.raw.operands
            if o.id in (X.X86_INS_ADD, X.X86_INS_SUB) and len(ops) == 2 and ops[0].type == X.X86_OP_MEM \
                    and (ops[0].mem.base or ops[0].mem.index) and ops[0].mem.disp & 0xFFFF == v \
                    and ops[1].type == X.X86_OP_REG and ops[1].reg == r:
                _regs, sregs = self.fl.states.get(f.key, {}).get(o.off, ({}, {}))
                return self.fl._resolve_seg(self.fl._segval(f, ops[0], sregs)) == self.fl._cs(f)
            if o.id in (X.X86_INS_CALL, X.X86_INS_LCALL, X.X86_INS_RET, X.X86_INS_RETF, X.X86_INS_JMP):
                return False
        return False

    def _far_pair(self, sp, ins):
        """'mov r, offset' next to a segment: 'mov r2, seg' (fixup) or 'mov r2, ds/cs/ss'; or a far pointer
        argument, 'push r' after it and a segment pushed just before: 'push sreg', or 'mov r2, seg / push r2' (r2
        may be r itself: 'mov bx, seg X / push bx / mov bx, 23h / push bx' in EOB1's INTRO.EXE). Not a count:
        'mov cx, 12Ch / mov ax, cs / mov ds, ax / ... loop' (INTRO.EXE again)."""
        r = ins.raw.operands[0].reg
        if self._first_use(sp, ins, r) == 'count':
            return False
        near = self._prev_insns(sp, ins.off, 2) + self._flow_insns(sp, ins.off, 2)
        for o in near:
            ops = o.raw.operands
            if o.id == X.X86_INS_MOV and len(ops) == 2 and ops[0].type == X.X86_OP_REG and ops[0].reg != r \
                    and ops[0].reg not in SEGREGS and self._is_seg_value(sp, o, 1):
                return True
        # the segment copied through the stack, 'push cs / pop dx / mov ax, 312Bh / ... retf': EOB2's XGA.OVL
        # returns a far pointer to a colour table in DX:AX that way
        for run in (self._prev_insns(sp, ins.off, 3)[::-1], self._flow_insns(sp, ins.off, 3)):
            for a, b in zip(run, run[1:]):
                oa, ob = a.raw.operands, b.raw.operands
                if a.id == X.X86_INS_PUSH and b.id == X.X86_INS_POP and oa and ob and oa[0].type == X.X86_OP_REG \
                        and oa[0].reg in SEGREGS and ob[0].type == X.X86_OP_REG and ob[0].reg not in SEGREGS \
                        and full(ob[0].reg) != full(r):
                    return True
        prev = self._prev_insns(sp, ins.off, 2)          # nearest first
        nxt = self._flow_insns(sp, ins.off, 1)          # 'push ds / mov ax, 37E1h / jmp short L / ... L: push ax'

        def reg_op(o):
            ops = o.raw.operands
            return ops[0].reg if ops and ops[0].type == X.X86_OP_REG else None
        two = self._flow_insns(sp, ins.off, 2)
        if len(two) == 2 and two[0].id == X.X86_INS_PUSH and reg_op(two[0]) in SEGREGS \
                and two[1].id == X.X86_INS_PUSH and reg_op(two[1]) == r:
            return True                                  # 'mov si, 322Bh / push ds / push si' (EOB2's XGA.OVL)
        if not (prev and nxt and nxt[0].id == X.X86_INS_PUSH and reg_op(nxt[0]) == r
                and prev[0].id == X.X86_INS_PUSH and reg_op(prev[0]) is not None):
            return False
        pr = reg_op(prev[0])
        if pr in SEGREGS:
            return True
        return len(prev) == 2 and prev[1].id == X.X86_INS_MOV and reg_op(prev[1]) == pr \
            and len(prev[1].raw.operands) == 2 and self._is_seg_value(sp, prev[1], 1)

    def _first_use(self, sp, ins, r, follow=True, index=False, through=False, limit=12):
        """How register r, just loaded, is used first in the run after the instruction (up to limit instructions,
        following direct jumps unless follow is false, stopping at other control flow): 'address', 'absolute' (an
        address through a segment register that holds a plain number), 'stored' (to a location an indirect call
        reads), 'far local' or 'far stored' (to the offset half of a far pointer in the frame or in memory), 'count',
        'port', 'function', 'arith', or None. With index, an address with a displacement of 100h or more ('[bx+16A6h]')
        is 'indexed'. With through, the run goes on past conditional jumps along their fall-through path."""
        r = full(r)
        run = self._flow_insns(sp, ins.off, limit) if follow else self._next_insns(sp, ins.off, limit)
        for nxt in run:
            what, r = self._use_step(sp, nxt, r, index)
            if what == 'go':
                continue
            if what == 'flow' and through and X.X86_GRP_JUMP in nxt.raw.groups \
                    and nxt.id not in (X.X86_INS_JMP, X.X86_INS_LJMP):
                continue                             # a conditional jump: on along its fall-through path
            return None if what == 'flow' else what
        return None

    def _uses_on_paths(self, sp, ins, r, index=False, limit=200):
        """The first uses of register r, just loaded, on all the paths from the instruction (both ways at a
        conditional jump, direct jumps followed; at most limit instructions in all), as _first_use names them: a
        set, with None for a path on which r is overwritten or that meets other control flow, and for a search cut
        off at the limit."""
        insn, succ = self.a.insn[sp], self.a.succ[sp]
        out, seen, todo = set(), set(), [(ins.off, full(r))]
        while todo:
            off, r = todo.pop()
            for k in succ.get(off, ()):
                if (k, r) in seen or k not in insn:
                    continue
                if len(seen) >= limit:
                    out.add(None)
                    return out
                seen.add((k, r))
                nxt = insn[k]
                what, r2 = self._use_step(sp, nxt, r, index)
                ops = nxt.raw.operands
                if what == 'flow' and X.X86_GRP_JUMP in nxt.raw.groups and nxt.id != X.X86_INS_LJMP \
                        and ops and ops[0].type == X.X86_OP_IMM:
                    what = 'go'                      # a direct jump: on along its successors
                if what == 'go':
                    todo.append((k, r2))
                else:
                    out.add(None if what == 'flow' else what)
        return out

    def _use_step(self, sp, nxt, r, index):
        """One instruction of the run _first_use reads: (what, r), with what the use it names, None (r overwritten
        or read in some other way), 'go' (read on; r is the register that holds the value now, after a copy or an
        exchange) or 'flow' (a jump, call or return that ends the run)."""
        iid, ops = nxt.id, nxt.raw.operands
        for o in ops:
            if o.type == X.X86_OP_MEM and r in (o.mem.base, o.mem.index):
                if self._fixed_seg_use(sp, nxt, o):
                    return 'absolute', r
                return ('indexed' if index and 0x100 <= o.mem.disp & 0xFFFF < 0xFF00 else 'address'), r
        if iid in STRING and r in (X.X86_REG_SI, X.X86_REG_DI):
            return 'address', r
        if iid == X.X86_INS_XLATB and r == X.X86_REG_BX:
            return 'address', r
        if iid in (X.X86_INS_CALL, X.X86_INS_JMP) and ops and ops[0].type == X.X86_OP_REG and full(ops[0].reg) == r:
            return 'address', r
        if r == X.X86_REG_CX and (nxt.text.startswith('rep') or iid in (X.X86_INS_LOOP, X.X86_INS_JCXZ)):
            return 'count', r
        if r == X.X86_REG_DX and iid in (X.X86_INS_IN, X.X86_INS_OUT):
            return 'port', r
        if r == X.X86_REG_AX and iid == X.X86_INS_INT:
            return 'function', r
        if r == X.X86_REG_DX and iid == X.X86_INS_INT and ops and ops[0].imm == 0x21:
            return ('dos buffer' if self._dos_ah(sp, nxt) in DOS_DX else None), r
        if r == X.X86_REG_DX and iid == X.X86_INS_INT and ops and ops[0].imm == 0x33:
            return ('mouse handler' if self._mouse_ax(sp, nxt) in MOUSE_DX else None), r
        if r == X.X86_REG_AX and (iid in IMPLICIT_AX and len(ops) == 1 or iid in (X.X86_INS_CWD, X.X86_INS_CBW)):
            return 'arith', r                        # 'imul dx', 'cwd / idiv bx': AX is an operand
        reads = [o for o in ops if o.type == X.X86_OP_REG and full(o.reg) == r]
        if reads and iid == X.X86_INS_PUSH:
            return 'pushed', r
        if reads:
            if iid == X.X86_INS_MOV and len(ops) == 2 and ops[0].type == X.X86_OP_REG and ops[0].size == 2 and \
                    full(ops[0].reg) != r and ops[0].reg not in SEGREGS and ops[1].type == X.X86_OP_REG:
                return 'go', full(ops[0].reg)        # a copy: 'mov bx, 4B1h / ... / mov bp, bx / add bp, ax / mov
                #                                      al, cs:[bp]', the CGA driver's dither tables
            if iid == X.X86_INS_XCHG and len(ops) == 2 and all(o.type == X.X86_OP_REG and o.size == 2 and
                                                               o.reg not in SEGREGS for o in ops):
                # 'xchg bx, dx / mov al, cs:[bx+0F6h] / xchg bx, dx / ... / xlat cs:[bx]' (EOB1's MCGA.OVL)
                return 'go', (full(ops[1].reg) if full(ops[0].reg) == r else full(ops[0].reg))
            if iid in LOGIC or iid in ARITH and not (ops[0].type == X.X86_OP_REG and full(ops[0].reg) == r):
                return 'arith', r
            if iid == X.X86_INS_MOV and ops[0].type == X.X86_OP_MEM and (sp, nxt.off) in self.pointer_stores:
                return 'stored', r
            if iid == X.X86_INS_MOV and ops[0].type == X.X86_OP_MEM and (sp, nxt.off) in self.far_local_stores:
                return 'far local', r
            if iid == X.X86_INS_MOV and ops[0].type == X.X86_OP_MEM and self._far_store(sp, nxt):
                return 'far stored', r               # 'mov [bx+0EF6Ah], ax / mov [bx+0EF6Ch], ds'
            if iid == X.X86_INS_MOV and ops[0].type == X.X86_OP_REG and full(ops[0].reg) == r:
                return None, r                       # overwritten
            if iid in ARITH:
                return 'go', r                       # 'add bx, ...' on the register itself: keep following
            return None, r
        if iid in (X.X86_INS_CALL, X.X86_INS_LCALL) and r in KEPT and ops and ops[0].type == X.X86_OP_IMM:
            return 'go', r                           # a direct call keeps SI and DI
        if iid in cfg.RETURNS or iid in (X.X86_INS_JMP, X.X86_INS_LJMP, X.X86_INS_CALL, X.X86_INS_LCALL) \
                or X.X86_GRP_JUMP in nxt.raw.groups:
            return 'flow', r
        return 'go', r

    def _seg_pushed_before(self, f, ins, r):
        """Register r, loaded or computed by ins, is pushed next, and the push before that one, with nothing between
        but register arithmetic, pushed DS or SS: the two words are a far pointer argument."""
        r = full(r)
        run = self._flow_insns(f.space, ins.off, 12)
        k = next((i for i, n in enumerate(run) if n.id == X.X86_INS_PUSH and n.raw.operands
                  and n.raw.operands[0].type == X.X86_OP_REG and full(n.raw.operands[0].reg) == r), None)
        if k is None:
            return False
        # back from r's push along the run that reached it (a followed jump's target has another path's code before
        # it: EOB1 177d:001a 'mov ax, 5E2Ch / jmp short L'), then back from ins
        for o in run[:k][::-1] + [ins] + self._prev_insns(f.space, ins.off, 12):
            ops = o.raw.operands
            if o.id == X.X86_INS_PUSH:
                return bool(ops) and ops[0].type == X.X86_OP_REG and ops[0].reg in (X.X86_REG_DS, X.X86_REG_SS)
            if o.id in (X.X86_INS_POP, X.X86_INS_CALL, X.X86_INS_LCALL, X.X86_INS_JMP, X.X86_INS_LJMP) or \
                    o.id in cfg.RETURNS or X.X86_GRP_JUMP in o.raw.groups:
                return False
        return False

    def _pushed_arg(self, f, ins, r):
        """Register r, loaded by ins, is pushed before anything else uses it (_first_use 'pushed'): how the callee
        that takes that push as an argument uses it ('address', 'value' or None)."""
        r = full(r)
        for nxt in self._flow_insns(f.space, ins.off, 12):        # 'mov ax, 5E2Ch / jmp short L': the push is at L
            ops = nxt.raw.operands
            if nxt.id == X.X86_INS_PUSH and ops and ops[0].type == X.X86_OP_REG and full(ops[0].reg) == r:
                return self._argument(f, nxt, 0)
        return None

    def _argument(self, f, ins, depth=-1):
        """The register loaded by ins is pushed next: find the direct call that takes it (pushes after it, until a
        call whose cleanup 'add sp, n' / 'pop cx' / 'inc sp / inc sp' removes it) and return how the callee uses
        that parameter. With depth 0, ins is the push itself."""
        sp, insn = f.space, self.a.insn[f.space]
        callee = dict(f.calls)
        k, seen = ins.off, 0
        while seen < 40:
            k = k + insn[k].size
            if k not in insn:
                return None
            nxt = insn[k]
            seen += 1
            if nxt.id == X.X86_INS_PUSH:
                depth += 1
            elif nxt.id == X.X86_INS_POP:
                depth -= 1
                if depth < 0:
                    return None
            elif nxt.id in (X.X86_INS_CALL, X.X86_INS_LCALL):
                after = self._next_insns(sp, k, 4)
                removed = incs = 0
                for o in after:
                    if o.text.startswith('add sp, ') and o.raw.operands[1].type == X.X86_OP_IMM:
                        removed += (o.raw.operands[1].imm & 0xFFFF) // 2
                        break
                    if o.id == X.X86_INS_POP and o.text in ('pop cx', 'pop bx', 'pop dx'):
                        removed += 1
                        continue
                    if o.text == 'inc sp':                    # TC++ removes one word so: 'inc sp / inc sp'
                        incs += 1
                        continue
                    break
                removed += incs // 2
                prev = self._prev_insns(sp, k, 1)
                push_cs = nxt.id == X.X86_INS_CALL and bool(prev) and prev[0].text == 'push cs'
                if push_cs:
                    depth -= 1                                # 'push cs / call near': the return segment
                if removed > depth:                           # our word is an argument of this call
                    key = callee.get(k)
                    if key is None or key not in self.a.funcs:
                        return None
                    far = nxt.id == X.X86_INS_LCALL or push_cs
                    return self._param(key, (6 if far else 4) + 2 * depth)
                depth -= removed
                if depth < -1:
                    return None
            elif nxt.text.startswith('add sp, '):
                return None
            elif nxt.id in cfg.RETURNS or nxt.id in (X.X86_INS_JMP, X.X86_INS_LJMP) or X.X86_GRP_JUMP in nxt.raw.groups:
                return None
        return None

    def _param(self, key, d):
        """How function key uses its parameter [bp+d]: 'address' when it is loaded into a register used as an
        address or with les/lds; 'value' when every use is a comparison, mask, count or computation; else None."""
        if (key, d) in self.param_use:
            return self.param_use[(key, d)]
        self.param_use[(key, d)] = None
        f = self.a.funcs[key]
        sp, insn = f.space, self.a.insn[f.space]
        uses = []
        for off in sorted(f.insns):
            ins = insn[off]
            ops = ins.raw.operands
            m = next((o for o in ops if o.type == X.X86_OP_MEM and o.mem.base == X.X86_REG_BP and not o.mem.index
                      and (o.mem.disp & 0xFFFF) == d), None)
            if m is None:
                continue
            if ins.id in (X.X86_INS_LES, X.X86_INS_LDS):
                uses.append('address')
            elif ins.id == X.X86_INS_MOV and ops[0].type == X.X86_OP_REG and ops[1].type == X.X86_OP_MEM:
                u = self._first_use(sp, ins, ops[0].reg)
                if u == 'pushed':
                    u = self._pushed_arg(f, ins, ops[0].reg)     # passed on to another call
                uses.append('address' if u in ('address', 'dos buffer') else
                            'value' if u in ('count', 'port', 'function', 'arith', 'value') else None)
            elif ins.id == X.X86_INS_MOV and ops[0].type == X.X86_OP_MEM:
                continue                                      # written
            elif ins.id == X.X86_INS_PUSH:
                uses.append(self._argument(f, ins, 0))       # passed on to another call
            elif ins.id in LOGIC or ins.id in ARITH:
                uses.append('value')
            else:
                uses.append(None)
        r = 'address' if 'address' in uses else 'value' if uses and all(u == 'value' for u in uses) else None
        self.param_use[(key, d)] = r
        return r

    def _mouse_ax(self, sp, ins):
        """AX before an INT 33h whose ES is CS ('push cs; pop es' or 'mov ax, cs; mov es, ax' within 8
        instructions): the last 'mov ax, n' there, else None."""
        ax = es_cs = None
        prev = list(self._prev_insns(sp, ins.off, 8))
        for k, o in enumerate(prev):
            ops = o.raw.operands
            if o.id in (X.X86_INS_CALL, X.X86_INS_LCALL, X.X86_INS_INT):
                break
            if ax is None and o.id == X.X86_INS_MOV and len(ops) == 2 and ops[0].type == X.X86_OP_REG and \
                    ops[0].reg == X.X86_REG_AX and ops[1].type == X.X86_OP_IMM:
                ax = ops[1].imm & 0xFFFF
            if o.id == X.X86_INS_POP and ops and ops[0].type == X.X86_OP_REG and ops[0].reg == X.X86_REG_ES and \
                    k + 1 < len(prev) and prev[k + 1].id == X.X86_INS_PUSH and prev[k + 1].raw.operands and \
                    prev[k + 1].raw.operands[0].type == X.X86_OP_REG and \
                    prev[k + 1].raw.operands[0].reg == X.X86_REG_CS:
                es_cs = True
        return ax if es_cs else None

    def _dos_ah(self, sp, ins):
        """AH before an INT 21h: the last 'mov ah, n' or 'mov ax, nnnn' within 8 instructions, else None."""
        for o in self._prev_insns(sp, ins.off, 8):
            ops = o.raw.operands
            if o.id == X.X86_INS_MOV and len(ops) == 2 and ops[0].type == X.X86_OP_REG and ops[1].type == X.X86_OP_IMM:
                if ops[0].reg == X.X86_REG_AH:
                    return ops[1].imm & 0xFF
                if ops[0].reg == X.X86_REG_AX:
                    return (ops[1].imm >> 8) & 0xFF
            if o.id in (X.X86_INS_CALL, X.X86_INS_LCALL, X.X86_INS_INT):
                return None
        return None

    def disp(self, f, ins):
        sp, raw = f.space, ins.raw
        at = ins.off + raw.disp_offset
        if at in self.fixups[sp]:
            return
        o = next((o for o in raw.operands if o.type == X.X86_OP_MEM), None)
        if o is None:
            return
        v = o.mem.disp & 0xFFFF
        regs, sregs = self.fl.states.get(f.key, {}).get(ins.off, ({}, {}))
        if not o.mem.base and not o.mem.index:
            sv = self.fl._resolve_seg(self.fl._segval(f, o, sregs))
            if sv[0] == 'imm':
                return self.add('disp', sp, at, v, 'constant', 'absolute operand in a fixed segment')
            if sv[0] in ('seg', 'ovlcs') and o.mem.segment == X.X86_REG_CS and v >= self.seg_size(sp, f.cs):
                if sp == 'r' and self.dg_lo is not None and self.dg_lo <= f.cs * 16 + v < self.dg_lo + self.dg_size:
                    # 'mov cs:[8084h], ax' in EOB1 INTRO's seg05 stores to DGROUP:28C4 through its own frame: the
                    # assembler took an external through CS so (frame F0, the current segment)
                    self.targets.setdefault((sp, at), ('r', f.cs * 16 + v, f.cs))
                    return self.add('disp', sp, at, v, 'offset', 'CS-relative, into DGROUP')
                return self.add('disp', sp, at, v, 'unsure', 'CS-relative, past the end of the code segment')
            return self.add('disp', sp, at, v, 'offset', 'absolute operand')
        # BP addresses the stack frame through SS; with another segment it is an index ('mov ah, cs:[bp+20Ch]', the
        # MCGA driver's colour map at cs:020ch)
        frame = o.mem.base == X.X86_REG_BP and o.mem.segment in (X.X86_REG_INVALID, X.X86_REG_SS)
        if frame and not o.mem.index:
            return self.add('disp', sp, at, v, 'constant', 'frame offset')
        tb = self.table_at.get((sp, ins.off))
        if tb is not None and o.mem.segment == X.X86_REG_CS and (tb - f.cs * 16 if sp == 'r' else tb) == v:
            # 'jmp word ptr cs:[bx+T]' of a jump table the analysis decoded (EOB2's overlays: no flow index)
            self.targets.setdefault((sp, at), (sp, tb, f.cs if sp == 'r' else None))
            return self.add('disp', sp, at, v, 'offset', 'jump table base (CS)')
        loc = self.fl._loc(f, ins, o, regs, sregs)
        if loc and loc[0] in ('table', 'lin', 'ovl'):
            if not self.in_range(v, sp, f.cs):
                return self.add('disp', sp, at, v, 'constant', 'negative displacement, outside the program')
            pt = self._ptr_load(f, ins, o, True) if loc[0] == 'table' and loc[2] == 2 else None
            if pt:
                self.ptr_tables.setdefault((sp, loc[1]), (loc[1] - v) >> 4)
                if pt == 'lists':
                    self.ptr_lists.add((sp, loc[1]))
            return self.add('disp', sp, at, v, 'offset', 'table base')
        if loc and loc[0] in ('local', 'localarr') and (frame or o.mem.base != X.X86_REG_BP):
            return self.add('disp', sp, at, v, 'constant', 'frame offset')
        sv = self.fl._resolve_seg(self.fl._segval(f, o, sregs))
        if sv == self.fl._cs(f) and 0x100 <= v < self.seg_size(sp, f.cs):
            # [reg+disp] through CS, or through DS or ES holding CS ('mov bx, cs / mov ds, bx': INTRO's AdLib
            # code, its tables at cs:422Ch and cs:4218h): a place in the code segment
            self.targets.setdefault((sp, at), ('r', f.cs * 16 + v, f.cs) if sp == 'r' else (sp, v, None))
            pt = self._ptr_load(f, ins, o, False) if sp == 'r' else None
            if pt:
                self.ptr_tables.setdefault((sp, f.cs * 16 + v), f.cs)
                if pt == 'lists':
                    self.ptr_lists.add((sp, f.cs * 16 + v))
            return self.add('disp', sp, at, v, 'offset', 'indexed operand in the code segment (segment = CS)')
        if sv == self.fl._cs(f) and v < 0x100 and self._code_data(sp, f.cs, v):
            # below 100h too when the bytes there are data: INTRO's keyboard tables at the start of its seg19,
            # 'mov ax, cs:[si+70h]'
            self.targets.setdefault((sp, at), ('r', f.cs * 16 + v, f.cs) if sp == 'r' else (sp, v, None))
            return self.add('disp', sp, at, v, 'offset', 'indexed operand into data in the code segment')
        if sv[0] == 'seg' and v < 0xFF00 and self._module_frame(sv[1]) \
                and self.dg_lo <= sv[1] * 16 + v < self.dg_lo + self.dg_size:
            # through the frame of an assembler module's own data segment inside DGROUP ('mov ax, seg / mov ds, ax':
            # the timer modules of EOB1's INTRO.EXE and EOB.EXE and EOB2's START.EXE): every operand there names
            # the module's data, small displacements too ('mov [di+12h], bp')
            self.targets.setdefault((sp, at), ('r', sv[1] * 16 + v, sv[1]))
            return self.add('disp', sp, at, v, 'offset', "indexed operand in a module's own data segment")
        if v < 0x100 or v >= 0xFF00:
            return self.add('disp', sp, at, v, 'constant', 'field displacement')
        self.add('disp', sp, at, v, 'unsure', '')

    # -- data -------------------------------------------------------------------------------------------------
    def find_strings(self):
        """self.strings: (space, byte) inside a string (printable run of 4+ ending in NUL) in DGROUP or data in
        code; self.starts: DGROUP offsets of string starts; self.regions: the data runs."""
        p, a = self.p, self.a
        img = p.image
        self.strings, self.starts = set(), set()
        regions = []                                      # (space, start, end, base for 'string start' values)
        if self.dg_lo is not None:
            regions.append(('r', self.dg_lo, min(len(img), self.dg_lo + 0x10000), self.dg_lo))
        # a load-image byte that no code segment holds and DGROUP does not either: data even when nothing reached
        # it (the overlay manager's _OVRDATA_, which its code reads through a segment kept in the code)
        top = len(img) if self.dg_lo is None else min(len(img), self.dg_lo)
        outside = bytearray(b'\x01') * top + bytearray(len(img) - top)
        for lo, hi in p.code_segments.values():
            outside[lo:hi] = bytes(len(outside[lo:hi]))
        for sp in p.spaces():
            c = a.cls[sp]
            k, n = 0, len(c)

            def data(x):
                return c[x] in (cfg.DATA, cfg.TABLE) or (sp == 'r' and c[x] == cfg.UNKNOWN and outside[x])
            while k < n:
                if data(k) and not (sp == 'r' and self.dg_lo is not None and k >= self.dg_lo):
                    j = k
                    while j < n and data(j):
                        j += 1
                    regions.append((sp, k, j, None))
                    k = j
                else:
                    k += 1
        for sp, lo, hi, base in regions:
            raw = p.space_bytes(sp)
            k = lo
            while k < hi:
                j = k
                while j < hi and (32 <= raw[j] < 127 or raw[j] in (9, 10, 13)):
                    j += 1
                if j - k >= 4 and j < hi and raw[j] == 0:
                    self.strings.update((sp, x) for x in range(k, j + 1))
                    if base is not None and k - base >= self.floor:   # C0's own strings: C0's fixups decide
                        self.starts.add(k - base)
                k = max(j, k) + 1
        self.regions = regions

    def data_words(self):
        p, a = self.p, self.a
        strings, starts, regions = self.strings, self.starts, self.regions
        reads = collections.defaultdict(set)              # space -> addresses a 16-bit absolute operand reads
        for f in a.funcs.values():
            for off in f.insns:
                ins = a.insn[f.space][off]
                o = next((o for o in ins.raw.operands if o.type == X.X86_OP_MEM), None)
                if o is not None and o.size == 2 and not o.mem.base and not o.mem.index:
                    regs, sregs = self.fl.states.get(f.key, {}).get(off, ({}, {}))
                    loc = self.fl._loc(f, ins, o, regs, sregs)
                    if loc and loc[0] == 'lin':
                        reads['r'].add(loc[1])
                    elif loc and loc[0] == 'ovl':
                        reads[loc[1]].add(loc[2])
        tables = {(sp, b + 2 * i) for sp, _s, b, n, _t in a.all_tables() for i in range(n)}
        cases = a.case_values()
        init = {}                                         # the words of C0's _INIT_/_EXIT_ records (cfg.startup_tables)
        rimg = p.space_bytes('r')
        for lo_, hi_, ics in a.init_records:
            for k in range(lo_, hi_ - 5, 6):
                init[k] = ('constant', 'startup record type')
                if rimg[k] == 0:                          # near: the routine is in C0's code segment
                    init[k + 2] = ('offset', 'startup record routine')
                    init[k + 4] = ('constant', 'startup record padding')
                    self.targets.setdefault(('r', k + 2), ('r', ics * 16 + (rimg[k + 2] | rimg[k + 3] << 8), ics))
        slots = {('r', k) for sp, site, b, n, t in a.tables if p.kind == 'driver' and sp == 'r' and site == 0
                 and b == 3 and t is None for k in range(3, 3 + 4 * n)}   # a driver's slot table (cfg.driver_slots)
        ptrs = self.pointer_entries(reads, tables)
        for sp, lo, hi, base in regions:
            raw = p.space_bytes(sp)
            fix = self.fixups[sp]
            hinted = {x for (s, x) in self.hint_class if s == sp and lo <= x < hi - 1}
            hinted |= {x for (s, x) in ptrs if s == sp and lo <= x < hi - 1}
            # a switch's words at its own alignment: EOB1 ovl01's key switch at cs:0d33 has 10 case values and 10
            # targets at odd addresses; read at even ones, its keys 8001h-8006h looked like pointers 0100h-0680h
            hinted |= {x for (s, x) in tables | cases if s == sp and lo <= x < hi - 1}
            if sp == 'r':
                hinted |= {x for x in init if lo <= x < hi - 1}
            # the offset word of a far pointer whose segment word is a fixup, at any alignment (INTRO's 13h-byte
            # records at DGROUP:01f4 have every other one at an odd address)
            hinted |= {x - 2 for x in fix if lo <= x - 2 < hi - 1 and x - 2 not in fix and x - 1 not in fix
                       and x - 3 not in fix}
            forced = reads[sp] | hinted                   # words at any alignment: read by an operand, or a hint row
            at_list = set(range(lo + ((lo - (base or 0)) & 1), hi - 1, 2)) | {x for x in reads[sp] if lo <= x < hi - 1}
            taken = set()
            for at in sorted(hinted) + sorted(at_list - hinted):
                if (at in taken or at + 1 in taken) and at not in forced:
                    continue
                taken.update((at, at + 1))
                v = raw[at] | raw[at + 1] << 8
                cs = p.code_seg_of(at) if sp == 'r' else None
                if at in fix or (at + 1) in fix:
                    continue                               # a segment word (X5)
                if sp == 'r' and at in init:
                    self.add('data', sp, at, v, *init[at])
                elif (sp, at) in ptrs:
                    self.add('data', sp, at, v, 'offset', 'pointer table entry')
                    self.targets.setdefault((sp, at), ('r', ptrs[(sp, at)] * 16 + v, ptrs[(sp, at)]))
                elif (at + 2) in fix:
                    self.add('data', sp, at, v, 'offset', 'far pointer')
                elif (sp, at) in cases:
                    self.add('data', sp, at, v, 'constant', 'switch case value')
                elif (sp, at) in slots and v == 0:
                    self.add('data', sp, at, v, 'constant', 'null slot (an import)')
                elif (sp, at) in tables or a.cls[sp][at] == cfg.TABLE:
                    if (sp != 'r' or cs is not None) and v >= self.seg_size(sp, cs):
                        self.add('data', sp, at, v, 'constant', 'table word outside the code segment')
                    else:
                        self.add('data', sp, at, v, 'offset', 'jump table entry')
                elif v == 0:
                    self.add('data', sp, at, v, 'constant', 'zero')
                elif (sp, at) in strings and (sp, at + 1) in strings:
                    self.add('data', sp, at, v, 'constant', 'text')
                elif base is not None and v in starts:
                    self.add('data', sp, at, v, 'offset', 'string start')
                elif not (v < self.dg_size or any(v < b - a_ for a_, b in p.code_segments.values())):
                    self.add('data', sp, at, v, 'constant', 'out of range')
                elif v < self.floor:
                    self.add('data', sp, at, v, 'constant', 'fixed (C0 _DATA)')
                else:
                    self.add('data', sp, at, v, 'unsure', '')

    def pointer_entries(self, reads, tables):
        """{(space, word address): frame} for the entries of near pointer tables: 'shl bx, 1 / mov di, [bx+T]' with
        DI then used as an address (the AdLib driver's channel table: ten pointers to 43h-byte channel records, at an
        odd address in its code segment), or stored to a pointer variable (_pointer_vars: EOB1's sound tables at
        cs:020ch and cs:039ch). A table runs from T in steps of 2 while its words are data, are not
        relocated, and point into the frame at data (not code), and it stops at the next address something else
        names: another table, a word an absolute operand reads, a jump table, an address an immediate offset names
        (EOB1's seg21 has 16 pointers at cs:15f5 and then the xlat table at cs:1615, 'mov bx, 1615h / ... / xlat',
        whose bytes 0, 1, 2, 3 read as words 0100h and 0302h), or an address its own entries point at (the data
        after the table at cs:020ch). (Not at text: pointers 4625h and 4668h
        read as 'E%FhF'.) The entries of a table of pointer lists (_ptr_load: the drivers' glyph masks, 24 pointers
        at cs:1f39 in EOB2's MGA.OVL, each to 8 pointers to the masks of one width at one bit offset) start tables
        of their own, walked the same way after the first level."""
        a, out = self.a, {}
        bases = set(self.ptr_tables)
        named = {(x[0], x[1]) for x in self.targets.values()}      # the immediate offsets' targets (code_words)
        for kind, sp, at, v, cls, _rule in self.rows:              # and those relative to their own code segment
            if kind == 'imm' and cls == 'offset' and isinstance(v, int):
                cs = self.p.code_seg_of(at) if sp == 'r' else None
                named.add(('r', cs * 16 + v) if cs is not None else (sp, v))

        def walk(sp, base, seg):
            c, raw, fix = a.cls[sp], self.p.space_bytes(sp), self.fixups[sp]
            size = self.seg_size(sp, seg) if self.p.code_seg_of(base) is not None else self.dg_size
            at, seen = base, []
            while at + 1 < len(c) and at - base < 0x200:
                if at != base and ((sp, at) in bases or at in reads[sp] or (sp, at) in tables or at in seen
                                   or (sp, at) in named):
                    break
                if c[at] not in (cfg.DATA, cfg.UNKNOWN) or c[at + 1] not in (cfg.DATA, cfg.UNKNOWN) \
                        or at in fix or at + 1 in fix:
                    break
                v = raw[at] | raw[at + 1] << 8
                t = seg * 16 + v
                if v >= size or t >= len(c) or c[t] not in (cfg.DATA, cfg.UNKNOWN):
                    break
                out[(sp, at)] = seg
                seen.append(t)
                at += 2
            return seen

        lists = {}
        for (sp, base), seg in sorted(self.ptr_tables.items()):
            if sp == 'r':
                for t in walk(sp, base, seg):
                    if (sp, base) in self.ptr_lists:
                        lists.setdefault((sp, t), seg)
        bases |= set(lists)
        for (sp, base), seg in sorted(lists.items()):
            if (sp, base) not in self.ptr_tables:
                walk(sp, base, seg)
        return out

    # -- report -----------------------------------------------------------------------------------------------
    def counts(self):
        c = collections.Counter((k, cls) for k, _sp, _at, _v, cls, _r in self.rows)
        return {kind: {cls: c[(kind, cls)] for cls in CLASSES} for kind in ('imm', 'disp', 'data')}

    def report(self):
        out = ['%s: DGROUP extent %d bytes, C0 _DATA %d bytes' % (self.p.name, self.dg_size, self.floor)]
        tot = collections.Counter()
        for kind, cs in self.counts().items():
            out.append('  %-5s %s' % (kind, ', '.join('%s %d' % (k, cs[k]) for k in CLASSES)))
            tot.update(cs)
        out.append('  total %s' % ', '.join('%s %d' % (k, tot[k]) for k in CLASSES))
        rules = collections.Counter((cls, r) for _k, _s, _a, _v, cls, r in self.rows if r)
        for (cls, r), n in sorted(rules.items()):
            out.append('    %-8s %-28s %d' % (cls, r, n))
        return '\n'.join(out)

    def listing(self, cls):
        for kind, sp, at, v, c, rule in sorted(self.rows, key=lambda r: (r[1] != 'r', r[1], r[2])):
            if c == cls:
                seg = self.p.code_seg_of(at) if sp == 'r' else None
                if sp == 'r' and self.dg_lo is not None and at >= self.dg_lo and (seg is None or kind == 'data'):
                    where = 'DGROUP:%04x' % (at - self.dg_lo)
                else:
                    where = self.p.fmt(sp, at, seg)
                yield '%s\t%s\t%04x\t%s\t%s' % (kind, where, v, c, rule)


def main(argv):
    args = [x for x in argv if not x.startswith('--')]
    cls = None
    if '--list' in argv:
        cls = argv[argv.index('--list') + 1]
        args.remove(cls)
    for path in args:
        o = Offsets(path)
        if cls:
            for line in o.listing(cls):
                print(line)
        elif '--tsv' in argv:
            c = o.counts()
            print('\t'.join([o.p.name] + ['%d' % c[k][x] for k in ('imm', 'disp', 'data') for x in CLASSES]))
        else:
            print(o.report())
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
