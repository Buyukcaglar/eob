# SPDX-License-Identifier: GPL-2.0-or-later
# GPL-2.0-or-later (not 3.0) because it drives Unicorn, which is GPL-2.0.
"""The oracle's schedule recorder (docs/98-phase4.md section 4.6, WP8): what the native program needs to replay a
run of the original exactly, and the digests it must reproduce.

Sync events are the main program's (not an interrupt handler's, not the mouse driver's user routine):
  * an access to a variable of S (derived/port/<game>/sched.tsv, kind sync). Accesses to one variable in a row are
    one event, as the C's single access is (both halves of a long, a read-modify-write instruction): a new event
    starts when a byte already read is read again, a byte already written is written again or read again, a byte
    read by an earlier instruction is written (an assignment after a read: two accesses of the C), at another
    variable, and after any other event;
  * an IN or OUT;
  * an INT 16h, 1Ah or 33h (the services whose results depend on input and time);
  * a change of an interrupt vector: DOS 25h, or a write to the vector table (what a delivery runs changes).

The schedule (EOBSCHED 1), one item per line, c = the main program's sync events so far:
  I c n [b]      IRQ n delivered (b: the byte port 60h holds, IRQ1)
  C c ax bx cx dx si di   the mouse driver's user routine called with these registers (hex)
  M c x y b      the replay's mouse event (mode-13h pixels, buttons): the driver's state from here
  K c name       a mark of the replay
  T c tick       a PIT period starts
  R port v       a value the main program read from a port whose value depends on time (in order)
  D which v      a DOS date (0) or time (1) as the platform's dos_time encodes it (in order)
  E c            the replay's end
The digests (EOBDIGEST 1), what the native run must write the same, each taken at the first sync event after the
delivery or mark (the native program runs the stretch between two events at once):
  I j c tick state opl   for the j-th delivery of IRQ0: SHA-1 of the game state (sched.tsv, kind state; pointers
                         as null or not) and of the OPL writes so far
  K name frame           for a mark: the screen's SHA-1, as tools/oracle/oracle.py hashes it
  E c
"""
import hashlib, os, sys
from unicorn import UC_HOOK_CODE, UC_HOOK_INTR, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_WRITE
from unicorn.x86_const import UC_X86_REG_CS, UC_X86_REG_EIP

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
TIME_PORTS = {0x3DA, 0x3BA, 0x40, 0x41, 0x42, 0x60, 0x64, 0x388}
EVENT_INTS = {0x16, 0x1A, 0x33}


def load_table(game):
    """{program: {'dgroup': para, 'sync': [(name, seg, off, size)], 'state': [(name, seg, off, size, rec)],
    'inspect': [...]}}: kind inspect, the inspector's variables that the digest leaves out (tools/inspect/views.py)"""
    progs = {}
    with open(os.path.join(ROOT, 'derived', 'port', game, 'sched.tsv'), encoding='utf-8') as fh:
        for line in fh:
            line = line.rstrip('\r\n')
            if not line or line.startswith('#'):
                continue
            prog, kind, name, seg, off, size, rec = line.split('\t')
            p = progs.setdefault(prog, {'dgroup': 0, 'sync': [], 'state': [], 'inspect': []})
            if kind == 'dgroup':
                p['dgroup'] = int(seg, 16)
                continue
            if kind in ('rule', 'call'):        # the host's variables and calls (docs/9c-phase8.md): not the oracle's
                continue
            r = None
            if rec != '-':
                rs, _c, ptrs = rec.partition(':')
                r = (int(rs, 16), [int(x, 16) for x in ptrs.split(',') if x])
            p[kind].append((name, seg, int(off, 16), int(size, 16), r))
    return progs


def masked(data, rec):
    """The bytes with each record's pointers as 00000000 (null) or 01000000."""
    if not rec:
        return data
    size, ptrs = rec
    b = bytearray(data)
    for base in range(0, len(b) - size + 1, size):
        for p in ptrs:
            q = base + p
            b[q:q + 4] = b'\1\0\0\0' if any(b[q:q + 4]) else b'\0\0\0\0'
    return bytes(b)


class Recorder:
    def __init__(self, session, game, stride=1):
        self.s, self.m = session, session.m
        self.game = game
        self.table = load_table(game)
        self.stride = stride
        self.count = 0
        self.group = None                 # (variable index, bytes read, bytes written) of the open event
        self.isr = []                     # (linear return address, sp, hook) of the deliveries being handled
        self.mem_hooks = []               # (psp, hooks) of the programs whose variables are watched
        self.vars = []                    # (lo, hi, name) linear ranges of the watched variables
        self.sched = ['EOBSCHED 1', '# replay %s' % session.r.sha1]
        self.digests = ['EOBDIGEST 1']
        self.irq0 = 0
        w = os.environ.get('EOB_OPL_LOG')     # debugging: lo:hi, the OPL data writes then to opl.txt
        self.opl_log = tuple(int(x) for x in w.split(':')) if w else None
        self.pending = []                 # digests due at the next sync event: ('I', j, c, tick) or ('K', name)
        self.opl = hashlib.sha1()
        self.state = None                 # the current program's state rows, as linear ranges
        self.program = None               # its name (EOB, START ...: lower case) and its state's (name, size)
        self.state_vars = None
        self.inspect_rows = []
        # EOB_INSPECT: the inspector's views at each mark to <digests>.inspect (tools/inspect/check.py)
        self.inspect = ['EOBINSPECT 1'] if os.environ.get('EOB_INSPECT') else None
        tr = os.environ.get('EOB_TRACE')        # debugging: lo:hi, the events to list in sched_trace.txt
        self.tr = tuple(int(x) for x in tr.split(':')) if tr else None
        self.trf = open(os.path.join(session.out, 'sched_trace.txt'), 'w') if tr else None
        m = self.m
        m.on_deliver.append(self.on_deliver)
        m.on_port.append(self.on_port)
        m.on_tick.insert(0, self.on_tick)
        m.uc.hook_add(UC_HOOK_INTR, self.on_intr)
        m.uc.hook_add(UC_HOOK_MEM_WRITE, self.on_ivt, None, 0, 0x3FF)
        dos = session.dos
        old_exec = dos.on_exec

        def on_exec(base, psp, load):
            old_exec(base, psp, load)
            self.exec(base, psp, load)
        dos.on_exec = on_exec

        def on_load(base, seg):           # EOB1's START loads INTRO and EOB over itself (DOS 4B03h)
            if base.upper().endswith('.EXE'):
                self.exec(base, dos.proc.psp, seg, replace=True)
        dos.on_load = on_load
        for name in ('f2A', 'f2C'):
            self.wrap_time(dos, name)
        old_inject = session.inject

        def inject(kind, args):
            if kind == 'mouse':
                self.sched.append('M %d %d %d %d' % ((self.count,) + tuple(args)))
            elif kind == 'mark':
                self.sched.append('K %d %s' % (self.count, args[0]))
            old_inject(kind, args)
            if kind == 'mark':
                self.pending.append(('K', args[0]))
        session.inject = inject
        if dos.programs:                  # the first program was loaded before the recorder
            base, psp, load, _h = dos.programs[-1]
            self.exec(base, psp, load)

    # ---- context -------------------------------------------------------------------------------------------
    def main(self):
        return not self.isr and not self.m.in_callback

    def on_deliver(self, kind, arg):
        m = self.m
        if kind == 'irq':
            if arg == 0:
                self.irq0 += 1
                if self.irq0 % self.stride == 0:
                    self.pending.append(('I', self.irq0, self.count, m.tick))
            self.sched.append('I %d %d%s' % (self.count, arg, ' %02x' % m.kbd.data if arg == 1 else ''))
        else:
            self.sched.append('C %d %s' % (self.count, ' '.join('%04x' % (arg[k] & 0xFFFF) for k in
                                                                  ('ax', 'bx', 'cx', 'dx', 'si', 'di'))))
        # a delivery does not end the group of accesses: in the C the access is one (section 4.6)
        if kind == 'irq':                 # the handler returns to here (the trampoline: in_callback)
            cs, ip, sp = m.r('cs'), m.r('ip'), m.r('sp')
            lin = (cs << 4) + ip
            h = m.uc.hook_add(UC_HOOK_CODE, self.on_return, None, lin, lin)
            m.uc.ctl_remove_cache(lin, lin + 1)
            self.isr.append((lin, sp, h))

    def on_return(self, uc, addr, size, _ud):
        if self.isr and self.isr[-1][0] == addr and self.m.r('sp') == self.isr[-1][1]:
            _l, _s, h = self.isr.pop()
            uc.hook_del(h)

    # ---- events ----------------------------------------------------------------------------------------------
    def flush(self):
        """the digests due: the state as the next sync event finds it"""
        state = None
        for p in self.pending:
            if p[0] == 'I':
                if state is None:
                    state = self.digest(p[1])
                self.digests.append('I %d %d %d %s %s' % (p[1], p[2], p[3], state, self.opl.hexdigest()))
            else:
                k, data = self.s.screen()
                self.digests.append('K %s %s' % (p[1], hashlib.sha1(data).hexdigest()))
                if self.inspect is not None:
                    self.inspect += self.views(p[1])
                if os.environ.get('EOB_MARK_RAW'):      # debugging: the bytes hashed, to a file
                    with open(os.path.join(self.s.out, 'mark-%s.raw' % p[1]), 'wb') as fh:
                        fh.write(data)
                if os.environ.get('EOB_MARK_MEM'):      # debugging: conventional memory, to a file
                    with open(os.path.join(self.s.out, 'mark-%s.mem' % p[1]), 'wb') as fh:
                        fh.write(bytes(self.m.uc.mem_read(0, 0xA0000)))
                if os.environ.get('EOB_MARK_SHOT') and k == 'G':      # debugging: the screen as a PPM file
                    with open(os.path.join(self.s.out, 'mark-%s.ppm' % p[1]), 'wb') as fh:
                        fh.write(b'P6\n320 200\n255\n')
                        dac = data[64000:]
                        fh.write(bytes(((dac[i * 3 + c] << 2) | (dac[i * 3 + c] >> 4)) & 0xFF
                                       for i in data[:64000] for c in range(3)))
        self.pending = []

    def event(self, what='?'):
        if self.pending:
            self.flush()
        self.count += 1
        self.group = None
        self.trace(what)

    def trace(self, what):
        if self.tr and self.tr[0] <= self.count <= self.tr[1]:
            m = self.m
            self.trf.write('%d %04x:%04x %s\n' % (self.count, m.r('cs'), m.r('ip'), what))

    def on_port(self, out, port, size, value):
        main = self.main()
        if main:                          # the event (and the digests due) first, then the write
            self.event('%s %x' % ('out' if out else 'in', port) + (' %x' % value if out and self.tr else ''))
        if out and port in (0x388, 0x389):
            self.opl.update(bytes((port & 1, value & 0xFF)))
            if port == 0x388:
                self.opl_idx = value & 0xFF
            elif self.opl_log and self.opl_log[0] <= self.count <= self.opl_log[1]:   # debugging: EOB_OPL_LOG
                with open(os.path.join(self.s.out, 'opl.txt'), 'a') as fh:
                    fh.write('opl %d %s %02x %02x\n' % (self.count, 'main' if main else 'isr',
                                                         getattr(self, 'opl_idx', 0), value & 0xFF))
        if not main:
            return
        if not out and port in TIME_PORTS:
            self.sched.append('R %x %x' % (port, value))

    def on_intr(self, uc, intno, _ud):
        if (intno in EVENT_INTS or (intno == 0x21 and self.m.r('ah') == 0x25)) and self.main():
            self.event('int %x %04x' % (intno, self.m.r('ax')))

    def on_ivt(self, uc, access, addr, size, value, _ud):
        if not self.main():
            return
        g = self.group
        span = set(range(addr & ~3, (addr & ~3) + 4))
        if g is None or g[0] != -1 or (span & g[2]):
            if self.pending:
                self.flush()
            self.count += 1
            g = self.group = (-1, set(), set(), {})
            self.trace('ivt')
        g[2].update(span)

    def on_mem(self, uc, access, addr, size, value, idx):
        if not self.main():
            return
        g = self.group
        write = access == UC_MEM_WRITE
        lo = self.vars[idx][0]
        span = set(range(addr - lo, addr - lo + size))
        pc = uc.reg_read(UC_X86_REG_EIP) | uc.reg_read(UC_X86_REG_CS) << 16
        # one group: accesses to the same or adjacent bytes (a long's halves, a read-modify-write); an access
        # elsewhere in the variable (kbdCs is many variables) starts an event, so a delivery between the two
        # falls between them in the C as well; and no call lies between the two in the code (updateScriptTimers
        # compares gameTicks' high word, runs the script, then reads the low word for the next statement)
        last, self.group_pc = getattr(self, 'group_pc', -1), pc
        if (g is None or g[0] != idx or (span & g[2]) or (not write and span & g[1]) or
                self.calls_between(uc, last, pc) or
                (write and any(g[3].get(b, pc) != pc for b in span)) or
                not any(b in g[1] or b in g[2] for b in range(min(span) - 1, max(span) + 2))):
            if self.pending:
                self.flush()
            self.count += 1
            g = self.group = (idx, set(), set(), {}, {})
            self.trace('%s %s' % ('w' if write else 'r', self.vars[idx][2]))
        elif not write and not g[2]:
            # the group's earlier reads as the handler left them: unchanged, the original read the variable's new
            # value (timerTicks' high word, then the low one), and the C's read does after the delivery; changed,
            # it read the old one (flashShapeTimer's low word, 1, then the high one), as the C does before it
            now = bytes(uc.mem_read(lo, max(g[4]) + 1)) if g[4] else b''
            if all(now[b] == v for b, v in g[4].items()):
                self.before_group()
        if write:
            g[2].update(span)
        else:
            g[1].update(span)
            data = bytes(uc.mem_read(addr, size))
            for b in span:
                g[3][b] = pc
                g[4].setdefault(b, data[b - (addr - lo)])

    def calls_between(self, uc, last, pc):
        """The straight code from the group's last access on to this one (same segment, a little way on) holds a
        call: the two accesses belong to different statements."""
        if not 0 < pc - last <= 0x100:
            return False
        if not hasattr(self, 'cs16'):
            import capstone
            self.cs16 = capstone.Cs(capstone.CS_ARCH_X86, capstone.CS_MODE_16)
        seg, ip = last >> 16, last & 0xFFFF
        code = bytes(uc.mem_read(seg * 16 + ip, (pc & 0xFFFF) - ip))
        return any(i.mnemonic in ('call', 'lcall') for i in list(self.cs16.disasm(code, ip))[1:])   # not the access's own

    def before_group(self):
        """A read joins a group of reads after a delivery: the original read the rest of the variable after the
        handler had run (timerTicks' high word, then the low one), as the C's single read does when the delivery
        comes before it. The records since the group began (c = count) move before it (c = count - 1)."""
        c = self.count
        k = len(self.sched)
        while k > 0:
            f = self.sched[k - 1].split(' ', 2)
            if f[0] in ('R', 'D'):
                k -= 1
                continue
            if f[0] not in ('T', 'I', 'C', 'M', 'K') or int(f[1]) != c:
                break
            self.sched[k - 1] = ' '.join([f[0], str(c - 1)] + f[2:])
            k -= 1
        self.pending = [p[:2] + (c - 1,) + p[3:] if p[0] == 'I' and p[2] == c else p for p in self.pending]
        if self.pending:                  # their digests now: the native program takes them before the group,
            self.flush()                  # before what is delivered later in it

    def on_tick(self, tick):
        self.sched.append('T %d %d' % (self.count, tick))

    def wrap_time(self, dos, name):
        f = getattr(dos, name)

        def wrapped(m, al):
            f(m, al)
            cx, dx = m.r('cx'), m.r('dx')
            if name == 'f2A':
                self.sched.append('D 0 %x' % (cx << 16 | dx))
            else:
                self.sched.append('D 1 %x' % (cx << 16 | dx))
        setattr(dos, name, wrapped)
        for k, v in list(dos.__dict__.items()):          # a dispatch table that holds the bound method
            if isinstance(v, dict):
                for kk, vv in v.items():
                    if getattr(vv, '__func__', None) is f.__func__:
                        v[kk] = wrapped

    # ---- programs --------------------------------------------------------------------------------------------
    def exec(self, base, psp, load, replace=False):
        uc = self.m.uc
        chain, p = set(), self.s.dos.proc
        while p is not None:
            chain.add(p.psp)
            p = p.parent
        if replace:
            chain.discard(psp)
        keep = []
        for q, hooks in self.mem_hooks:
            if q in chain:
                keep.append((q, hooks))
            else:
                for h in hooks:
                    uc.hook_del(h)
        self.mem_hooks = keep
        self.program = os.path.splitext(base.replace('\\', '/').split('/')[-1])[0].lower()
        prog = self.table.get(os.path.splitext(base)[0].lower())
        self.state = None
        self.state_vars = None
        self.inspect_rows = []
        if not prog:
            return
        hooks = []
        for name, seg, off, size, _r in prog['sync']:
            lin = self.linear(seg, off, load, prog)
            self.vars.append((lin, lin + size - 1, name))
            hooks.append(uc.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, self.on_mem, len(self.vars) - 1,
                                     lin, lin + size - 1))
        w = os.environ.get('EOB_WATCH')         # debugging: SEG:OFF, the program's writes there to watch.txt
        if w:
            ws, wo = w.split(':')
            lin = self.linear(ws, int(wo, 16), load, prog)

            def on_watch(uc_, access, addr, size, value, _ud):
                with open(os.path.join(self.s.out, 'watch.txt'), 'a') as fh:
                    fh.write('%d %04x:%04x %x/%d = %x tick %d%s\n' % (
                        self.count, uc_.reg_read(UC_X86_REG_CS), uc_.reg_read(UC_X86_REG_EIP), addr, size, value,
                        self.m.tick, '' if self.main() else ' isr'))
            hooks.append(uc.hook_add(UC_HOOK_MEM_WRITE, on_watch, None, lin - 3, lin))
        self.mem_hooks.append((psp, hooks))
        self.state = [(self.linear(seg, off, load, prog), size, r) for _n, seg, off, size, r in prog['state']]
        self.inspect_rows = self.state + [(self.linear(seg, off, load, prog), size, r)
                                          for _n, seg, off, size, r in prog['inspect']]
        self.state_vars = [(n, size) for n, _seg, _off, size, _r in prog['state'] + prog['inspect']]

    def views(self, mark):
        """the inspector's views (tools/inspect/views.py) of the state as the digest reads it"""
        sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'inspect'))
        import views
        b = b''.join(masked(bytes(self.m.uc.mem_read(lin, size)), rec) for lin, size, rec in self.inspect_rows)
        return views.views(self.game, mark, self.program, b, self.state_vars)

    @staticmethod
    def linear(seg, off, load, prog):
        if seg == 'LIN':
            return off
        if seg == 'DGROUP':
            return ((load + prog['dgroup']) << 4) + off
        return ((load + int(seg, 16)) << 4) + off

    def digest(self, j):
        h, b = hashlib.sha1(), b''
        for lin, size, rec in self.state or ():
            b += masked(bytes(self.m.uc.mem_read(lin, size)), rec)
        h.update(b)
        if os.environ.get('EOB_STATE_AT') == str(j):      # debugging: the state's bytes to a file
            with open(os.path.join(self.s.out, 'state-%d.bin' % self.irq0), 'wb') as fh:
                fh.write(b)
        if os.environ.get('EOB_DIGEST_BYTES'):     # debugging: the first bytes digested
            return h.hexdigest() + ' ' + b[:int(os.environ['EOB_DIGEST_BYTES'])].hex()
        return h.hexdigest()

    # ---- output ----------------------------------------------------------------------------------------------
    def write(self, path_sched, path_digests):
        self.flush()
        if self.trf:
            self.trf.close()
        self.sched.append('E %d' % self.count)
        self.digests.append('E %d' % self.count)
        out = [(path_sched, self.sched), (path_digests, self.digests)]
        if self.inspect is not None:
            out.append((os.path.splitext(path_digests)[0] + '.inspect', self.inspect))
        for path, lines in out:
            with open(path, 'w', encoding='utf-8', newline='\n') as fh:
                fh.write('\n'.join(lines) + '\n')
