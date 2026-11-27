# SPDX-License-Identifier: GPL-2.0-or-later
"""VM-level trace of INTERP.EXE on the 32-bit oracle (docs/99-phase5.md §4.2, WP2).

Hooks, at addresses from docs/data/eob3_interp_symbols.tsv (the runtime objects matched in INTERP.EXE by omf.py):
* `RT_execute(index, message, vector)`: every message the VM dispatches (from bytecode SEND/PASS and from C);
* the native call in RT.ASM's `do_CALL` (`call [edi].VALUE.addr_flat`) and the instruction after it: every native
  ("code resource") call with its arguments and its result.
Two more records serve Q3 (docs/99-phase5.md §3):
* statics (`S index bytes`, `S index -` when destroyed): after every `dispatch_event` that follows any dispatch
  (RT_execute) since the previous one, each object whose instance data (after its thunk pointer) changed since the
  last record; RTOBJECT's `objlist` holds an HD entry per object ({data, size, ...}, RTRES). RTLINK's
  create_instance leaves the new instance's data as RTR_alloc found it (only the thunk pointer is set), so bytes the
  program never writes keep the heap's old contents, which the native VM (zeroed blocks) cannot have: a third field
  `u` + hex lists, as a bit mask over the bytes, those that are non-zero and still equal what create_instance left;
* frames (`K n sha1`): a replay's mark n takes the screen (VGA memory and DAC, the hashes' frame) at the next sync
  point, where the native VM takes its own (the schedule's `K` record), so both show the same VM state.
The hooks only read, with two exceptions that belong to the oracle's time model (like the port-poll skip of
machine.py):
* idle skip: when the bytecode's main loop calls `dispatch_event` IDLE_SKIP times in a row without anything being
  dispatched or any other native running, the slice ends and virtual time moves on to the next device event;
* deferred input (docs/99-phase5.md §4.2): INTRFACE's interrupt-time callbacks (the 60 Hz `timer_callback`, which also
  reads the BIOS keyboard buffer, and the mouse's `mouse_event_handler` and `mouse_button_event_handler`, called
  from MOUSE.C's timer handler) are held back and delivered at the next sync point: before a native call, or at a
  poll of `getkey`'s busy wait (its calls of `find_event`). Their only effects on the VM are the event queue and
  INTRFACE's state, which only natives read, so the program behaves as if the interrupts had arrived a little
  later. The deliveries are recorded (`sched`, vmsched.txt) by sync point, `(native calls so far, poll)`, poll 0
  being the native-call boundary, and the native VM replays them at the same points; so is the BIOS tick that
  seeds `rnd`.
"""
import hashlib, os, struct

from unicorn import UC_HOOK_CODE

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SYMBOLS = os.path.join(ROOT, 'docs', 'data', 'eob3_interp_symbols.tsv')
CALL_NATIVE = 0x0C7ED            # LE object 1: RT.ASM do_CALL `call [edi]` (ff 17)
AFTER_NATIVE = 0x0C7EF
IDLE_SKIP = 4
DEFERRED = ('timer_callback', 'mouse_event_handler', 'mouse_button_event_handler')
TRAMP = 0x000F1800               # delivery trampoline (BIOS area, flat code selector)
TRAMP_END = TRAMP + 0x400
RND_INIT = 0x00F18               # LE object 2: rnd()'s static `init` (RTCODE.C)
NUM_OBJECTS = 2048               # RTOBJECT's objlist[]
CREATE_RET = 0x72                # create_instance's RET (EAX: the new instance's handle)


def load_symbols(bases, path=SYMBOLS):
    """{linear address: name}, {name: linear address} for the given object load addresses."""
    by_addr, by_name = {}, {}
    with open(path, encoding='utf-8') as f:
        for line in f:
            if line.startswith('#') or not line.strip():
                continue
            name, _src, _seg, _scope, obj, off = line.rstrip('\n').split('\t')
            lin = bases[int(obj) - 1] + int(off, 16)
            by_addr.setdefault(lin, name.lstrip('_'))
            by_name[name.lstrip('_')] = lin
    return by_addr, by_name


class AesopTrace:
    """Collects ('E', index, message, vector) dispatches and ('N', name, args, result) native calls."""

    def __init__(self, m, bases, record=True, defer=True):
        self.m = m
        self.bases = bases
        self.record = record
        self.idle = 0
        self.resumed = False
        self.by_addr, self.by_name = load_symbols(bases)
        self.sink = []
        self.pending = []                 # native calls awaiting their result (natives may nest via RT_execute)
        self.counts = {}
        self.n_exec = 0                   # RT_execute calls so far
        self.exec_seen = 0                # ... at the last dispatch_event's return
        self.statics = {}                 # index -> instance data at the last statics record
        self.fresh = {}                   # handle -> its data as create_instance left it
        self.objlist = self.by_name['objlist']
        self.screen = None                # () -> VGA memory + DAC (the session's)
        self.marks = []                   # mark numbers waiting for the next sync point
        self.inspect = None               # (views3, Res): the inspector's views at each mark (EOB_INSPECT)
        self.inspect_lines = ['EOBINSPECT 1']
        self.nmark = 0
        uc = m.uc
        b0 = bases[0]
        uc.hook_add(UC_HOOK_CODE, self._call, None, b0 + CALL_NATIVE, b0 + CALL_NATIVE)
        uc.hook_add(UC_HOOK_CODE, self._ret, None, b0 + AFTER_NATIVE, b0 + AFTER_NATIVE)
        ex = self.by_name['RT_execute']
        uc.hook_add(UC_HOOK_CODE, self._execute, None, ex, ex)
        cr = self.by_name['create_instance'] + CREATE_RET
        uc.hook_add(UC_HOOK_CODE, self._created, None, cr, cr)
        self.defer = defer
        self.ncalls = 0                   # native calls so far (sync point key)
        self.npoll = 0
        self.deferred = []                # (name, args) held back
        self.sched = []                   # (ncalls, poll, kind, values) as delivered
        self.redirected = False
        if defer:
            for name in DEFERRED:
                a = self.by_name[name]
                uc.hook_add(UC_HOOK_CODE, self._callback, name, a, a)
            fe = self.by_name['find_event']
            uc.hook_add(UC_HOOK_CODE, self._poll, None, fe, fe)
            gk = self.by_name['getkey']
            self.getkey = (gk, min(a for a in self.by_addr if a > gk))
            rn = self.by_name['rnd']
            uc.hook_add(UC_HOOK_CODE, self._rnd, None, rn, rn)

    # ---- deferred input -----------------------------------------------------------------------------------
    def _callback(self, uc, addr, size, name):
        esp = self.m.r('esp')
        ret = self.m.d32(esp)
        if TRAMP <= ret < TRAMP_END:      # being delivered
            if name == 'timer_callback':
                head, tail = struct.unpack('<HH', self.m.mem(0x41A, 4))
                key = struct.unpack('<H', self.m.mem(0x400 + head, 2))[0] if head != tail else -1
                self.sched.append((self.ncalls, self.npoll, 'T', (key,)))
            elif name == 'mouse_event_handler':
                self.sched.append((self.ncalls, self.npoll, 'M', self._stack(3)[1:]))
            else:
                self.sched.append((self.ncalls, self.npoll, 'B', self._stack(3)[1:]))
            return
        n = {'timer_callback': 0, 'mouse_event_handler': 2, 'mouse_button_event_handler': 3}[name]
        self.deferred.append((addr, self._stack(1 + n)[1:]))
        self.m.w('esp', esp + 4)          # return at once
        self.m.w('eip', ret)

    def _deliver(self, back):
        code = bytearray((0x60, 0x9C))   # pushad; pushfd
        for target, args in self.deferred:
            for a in reversed(args):
                code += bytes((0x68,)) + struct.pack('<I', a)
            code += bytes((0xE8,)) + struct.pack('<i', target - (TRAMP + len(code) + 5))
            if args:
                code += bytes((0x83, 0xC4, 4 * len(args)))
        code += bytes((0x9D, 0x61, 0x68)) + struct.pack('<I', back) + bytes((0xC3,))   # popfd; popad; push back; ret
        self.deferred = []
        self.m.put(TRAMP, code)
        self.m.uc.ctl_remove_cache(TRAMP, TRAMP + len(code))
        self.redirected = True
        self.m.w('eip', TRAMP)

    def mark(self):
        """a replay mark: its frame is taken at the next sync point"""
        self.marks.append(self.nmark)
        self.nmark += 1

    def _take_marks(self, k, j):
        for n in self.marks:
            self.sched.append((k, j, 'K', (n,)))
            if self.record:
                self.sink.append(('K', self.m.now, n, hashlib.sha1(self.screen()).hexdigest()))
            if self.inspect:
                self.inspect_lines += self.inspect[0](self.inspect[1], n, self.objects())
        self.marks = []

    def _created(self, uc, addr, size, _ud):
        h = self.m.r('eax')
        p, size = struct.unpack('<II', self.m.mem(h, 8))
        self.fresh[h] = bytes(self.m.mem(p + 4, size - 4)) if size > 4 else b''

    def _untouched(self, h, data):
        """bit mask (bytes, LSB first) of the non-zero bytes still as create_instance left them, or None"""
        f = self.fresh.get(h)
        if f is None or len(f) != len(data):
            return None
        mask = bytearray((len(data) + 7) // 8)
        for i, (a, b) in enumerate(zip(data, f)):
            if a and a == b:
                mask[i >> 3] |= 1 << (i & 7)
        return bytes(mask) if any(mask) else None

    def objects(self):
        """{index: (class ordinal, instance data after the thunk pointer)}: RTOBJECT's objlist, each HD entry
        {data, size, flags, history, locks, user}: user is the instance's class (RTRES.H HD_entry)"""
        m = self.m
        tab = struct.unpack('<%dI' % NUM_OBJECTS, m.mem(self.objlist, 4 * NUM_OBJECTS))
        out = {}
        for i, h in enumerate(tab):
            if h in (0, 0xFFFFFFFF):
                continue
            p, size, _f, _h, _l, cls = struct.unpack('<6I', m.mem(h, 24))
            out[i] = (cls, bytes(m.mem(p + 4, size - 4)) if size > 4 else b'')
        return out

    def _statics(self):
        m = self.m
        tab = struct.unpack('<%dI' % NUM_OBJECTS, m.mem(self.objlist, 4 * NUM_OBJECTS))
        cur = {}
        for i, h in enumerate(tab):
            if h in (0, 0xFFFFFFFF):
                continue
            p, size = struct.unpack('<II', m.mem(h, 8))
            cur[i] = (bytes(m.mem(p + 4, size - 4)) if size > 4 else b'', h)
        old = self.statics
        for i in sorted(set(cur) | set(old)):
            if i not in cur:
                self.sink.append(('S', m.now, i, None, None))
            elif old.get(i, (None,))[0] != cur[i][0]:
                self.sink.append(('S', m.now, i, cur[i][0], self._untouched(cur[i][1], cur[i][0])))
        self.statics = cur

    def _poll(self, uc, addr, size, _ud):
        if self.redirected:
            self.redirected = False
            if self.marks:
                self._take_marks(self.ncalls, self.npoll)
            return
        ret = self.m.d32(self.m.r('esp'))
        if not self.getkey[0] <= ret < self.getkey[1]:
            return
        self.npoll += 1
        if self.deferred:
            self._deliver(addr)
        elif self.marks:
            self._take_marks(self.ncalls, self.npoll)

    def _rnd(self, uc, addr, size, _ud):
        if not self.m.d32(self.bases[1] + RND_INIT):
            self.sched.append((self.ncalls, 0, 'S', (struct.unpack('<H', self.m.mem(0x46C, 2))[0],)))

    def sched_text(self):
        nl = chr(10)
        return ''.join('%d %d %s %s' % (k, j, kind, ' '.join('%d' % (v if v < 0x80000000 else v - (1 << 32))
                                                           for v in vals)) + nl for k, j, kind, vals in self.sched)

    def _stack(self, n):
        esp = self.m.r('esp')
        return struct.unpack('<%dI' % n, self.m.mem(esp, 4 * n))

    def _execute(self, uc, addr, size, _ud):
        self.idle = 0
        self.n_exec += 1
        if self.record:
            _ret, index, msg, vector = self._stack(4)
            self.sink.append(('E', self.m.now, index, msg, vector))

    def _call(self, uc, addr, size, _ud):
        if self.redirected:               # back from a delivery
            self.redirected = False
        elif self.defer and self.deferred:
            self.npoll = 0
            self._deliver(addr)
            return
        if self.marks:
            self._take_marks(self.ncalls, 0)
        self.ncalls += 1
        self.npoll = 0
        edi = self.m.r('edi')
        target = struct.unpack('<I', self.m.mem(edi, 4))[0]
        argc = self._stack(1)[0]
        args = self._stack(1 + min(argc, 32))[1:]
        name = self.by_addr.get(target, '%08x' % target)
        self.pending.append((name, args))
        self.counts[name] = self.counts.get(name, 0) + 1
        self.resumed = False

    def _ret(self, uc, addr, size, _ud):
        if self.resumed:                  # the slice ended here at the skip: the hook runs again on resuming
            self.resumed = False
            return
        name, args = self.pending.pop()
        if name == 'dispatch_event':
            self.idle += 1
            if self.idle >= IDLE_SKIP:
                self.m.request_skip()
                self.resumed = True
        else:
            self.idle = 0
        if self.record:
            self.sink.append(('N', self.m.now, name, args, self.m.r('eax')))
            if name == 'dispatch_event' and self.n_exec != self.exec_seen:
                self.exec_seen = self.n_exec
                self._statics()

    def text(self, limit=None):
        out = []
        run = 0
        for ev in self.sink[:limit] + [('end',)]:
            if ev[0] == 'N' and ev[2] == 'dispatch_event':
                run += 1
                continue
            if run:
                out.append('  dispatch_event x%d' % run)
                run = 0
            if ev[0] == 'end':
                break
            if ev[0] == 'S':
                out.append('%d S %d %s' % (ev[1], ev[2], '-' if ev[3] is None else (ev[3].hex() or '.')) +
                           (' u' + ev[4].hex() if ev[4] else ''))
            elif ev[0] == 'K':
                out.append('%d K %d %s' % (ev[1], ev[2], ev[3]))
            elif ev[0] == 'E':
                out.append('%d E %d %d %d' % (ev[1], ev[2], ev[3], ev[4] if ev[4] < 0x80000000 else ev[4] - (1 << 32)))
            else:
                out.append('%d N %s(%s) = %d' % (ev[1], ev[2], ','.join('%d' % (a if a < 0x80000000 else a - (1 << 32))
                                                                       for a in ev[3]), ev[4]))
        return '\n'.join(out) + '\n'
