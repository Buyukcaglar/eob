# SPDX-License-Identifier: GPL-2.0-or-later
# GPL-2.0-or-later (not 3.0) because it imports Unicorn, which is GPL-2.0.
"""Oracle machine: Unicorn 8086 core + virtual time + interrupt plumbing (docs/93-hle.md §1-2).

Virtual time is the executed-instruction count (`now`). The CPU runs in slices that end exactly at the next event
(PIT channel-0 period, vertical retrace edge, replay end), so IRQ0, retrace and input happen at the same
instruction on every run. Hooks see the time of the slice start.

Interrupt model: every IVT entry initially points to a one-byte IRET stub in the BIOS segment F000h. A code hook on
those stubs calls the Python handler for that vector (DOS, BIOS, mouse ...) before the IRET runs, whichever way the
stub was reached: INT n, a hardware IRQ, or a program chaining to the old vector with PUSHF/CALL FAR. Vectors that a
program installs itself are entered like on real hardware (FLAGS, CS, IP pushed).
"""
import collections, hashlib, heapq, struct
from unicorn import (Uc, UcError, UC_ARCH_X86, UC_MODE_16, UC_HOOK_CODE, UC_HOOK_INTR, UC_HOOK_INSN,
                     UC_HOOK_INSN_INVALID, UC_HOOK_MEM_INVALID)
from unicorn import x86_const as X

import hw

REGS = {n: getattr(X, 'UC_X86_REG_' + n.upper()) for n in
        ('ax', 'bx', 'cx', 'dx', 'si', 'di', 'bp', 'sp', 'cs', 'ds', 'es', 'ss', 'ip', 'al', 'ah', 'bl', 'bh',
         'cl', 'ch', 'dl', 'dh')}
REGS['flags'] = X.UC_X86_REG_EFLAGS
BYTE_REGS = {'al', 'ah', 'bl', 'bh', 'cl', 'ch', 'dl', 'dh'}
SAVE_REGS = ('ax', 'bx', 'cx', 'dx', 'si', 'di', 'bp', 'sp', 'ds', 'es', 'ss')

BIOS_SEG = 0xF000
STUB_OFF = 0x0100           # F000:0100 + 4*n : NOP/IRET stub of vector n (hooked at the NOP)
PLAIN_IRET = 0x0600         # F000:0600 : IRET that is never hooked (resume after EXEC / callbacks)
INT8_OFF = 0x0610           # F000:0610 : BIOS INT 8 in machine code (tick count, INT 1Ch, EOI)
TRAMP_OFF = 0x0800          # F000:0800 : user-callback trampoline (mouse event handler)
TRAMP_PTR = 0x08F0          # F000:08F0 : far pointer called by the trampoline
HOOK_END = 0x0900
SLICE = 2048                # longest slice without an event (instructions)
FRAME_HZ = 70
POLL_SKIP = 8               # identical port polls in a row before the rest of the slice is skipped
# Only ports whose value changes with time alone count as polls (fixed-count delay loops such as the AdLib
# register delays on 388h must run in full).
POLL_PORTS = {0x3DA, 0x3BA, 0x40, 0x41, 0x42, 0x60, 0x64}

INT8_CODE = bytes([
    0x50, 0x1E,                     # push ax; push ds
    0xB8, 0x40, 0x00, 0x8E, 0xD8,   # mov ax,40h; mov ds,ax
    0x83, 0x06, 0x6C, 0x00, 0x01,   # add word [6Ch],1
    0x83, 0x16, 0x6E, 0x00, 0x00,   # adc word [6Eh],0
    0xCD, 0x1C,                     # int 1Ch
    0xB0, 0x20, 0xE6, 0x20,         # mov al,20h; out 20h,al
    0x1F, 0x58, 0xCF])              # pop ds; pop ax; iret
TRAMP_CODE = bytes([0x50, 0x53, 0x51, 0x52, 0x56, 0x57, 0x55, 0x1E, 0x06,     # push ax..es   0800-0808
                    0x90,                                                    # trap: load regs 0809
                    0x2E, 0xFF, 0x1E, TRAMP_PTR & 0xFF, TRAMP_PTR >> 8,      # call far cs:[08F0] 080A
                    0x07, 0x1F, 0x5D, 0x5F, 0x5E, 0x5A, 0x59, 0x5B, 0x58,    # pop es..ax    080F-0817
                    0x90,                                                    # trap: done    0818
                    0xCF])                                                   # iret          0819
TRAP_LOAD = TRAMP_OFF + 9
TRAP_DONE = TRAMP_OFF + 0x18


class Fatal(Exception):
    pass


class Machine:
    POLL_MASK = {}                    # port -> bits that make two polls differ (default: all)
    def __init__(self, ips=4_000_000, pit_divisor=65536, log=None):
        self.uc = self._new_uc()
        self.ips = ips
        self.now = 0                      # executed instructions = virtual time
        self.tick = 0                     # PIT channel-0 periods since power-on
        self.pic, self.pit, self.kbd, self.vga, self.opl = hw.Pic(), hw.Pit(pit_divisor), hw.Kbd(), hw.Vga(), hw.Opl()
        self.vga.on_chain = self._vga_chain
        self.pit_period_start = 0
        self.next_irq0 = self._pit_to_insn(self.pit.divisor())
        self.frame_no = 0
        self.next_vsync = 0
        self.retrace_until = -1
        self.handlers = {}                # vector -> callable(machine)
        self.port_in = {}                 # port -> callable() -> value
        self.port_out = {}                # port -> callable(value)
        self.callbacks = []               # queued user callbacks: (far ptr, regs dict)
        self.in_callback = False
        self.halted = False
        self.fatal = None
        self.slice_end = 0
        self.skip = False
        self.slice = SLICE                # longest slice (cine.py raises it with the CPU speed)
        self.idle = False                 # waiting for an interrupt (idle_until_irq): no instructions run
        self.poll_key = None
        self.poll_count = 0
        self.log = log or (lambda *a: None)
        self.unknown_ports = collections.Counter()
        self.unhandled = collections.Counter()
        self.counts = collections.Counter()         # dynamic API survey: 'int21/3D' -> calls
        self.on_tick = []                 # callables(tick) run when a PIT period starts (replay input)
        self.on_vsync = []                # callables() run at each vertical retrace start
        self.on_deliver = []              # callables(kind, arg) before an IRQ ('irq', n) or a callback ('cb', regs)
        self.on_port = []                 # callables(out, port, size, value) after each IN and OUT
        self.timers = []                  # heap of (time, seq, callable): device events (Sound Blaster)
        self.timer_seq = 0
        self._build_bios()
        self.uc.hook_add(UC_HOOK_INTR, self._hook_intr)
        self.uc.hook_add(UC_HOOK_CODE, self._hook_bios, None, BIOS_SEG * 16 + STUB_OFF, BIOS_SEG * 16 + HOOK_END)
        self.uc.hook_add(UC_HOOK_INSN, self._hook_in, None, 1, 0, X.UC_X86_INS_IN)
        self.uc.hook_add(UC_HOOK_INSN, self._hook_out, None, 1, 0, X.UC_X86_INS_OUT)
        self.uc.hook_add(UC_HOOK_INSN_INVALID, self._hook_invalid)
        self.uc.hook_add(UC_HOOK_MEM_INVALID, self._hook_mem_invalid)
        for p in (0x20, 0x21, 0xA0, 0xA1):
            self.port_in[p] = (lambda q: lambda: self.pic.inp(q))(p)
            self.port_out[p] = (lambda q: lambda v: self.pic.out(q, v))(p)
        for p in (0x40, 0x41, 0x42, 0x43):
            self.port_in[p] = (lambda q: lambda: self.pit.inp(q, self.pit_now()))(p)
            self.port_out[p] = (lambda q: lambda v: self._pit_out(q, v))(p)
        for p in (0x60, 0x61, 0x64):
            self.port_in[p] = (lambda q: lambda: self.kbd.inp(q))(p)
            self.port_out[p] = (lambda q: lambda v: self.kbd.out(q, v))(p)
        for p in list(range(0x3C0, 0x3D0)) + [0x3D4, 0x3D5, 0x3DA, 0x3B4, 0x3B5, 0x3BA]:
            self.port_in[p] = (lambda q: lambda: self.vga.inp(q, self.now < self.retrace_until))(p)
            self.port_out[p] = (lambda q: lambda v: self.vga.out(q, v))(p)
        for p in (0x388, 0x389):
            self.port_in[p] = (lambda q: lambda: self.opl.inp(q))(p)
            self.port_out[p] = (lambda q: lambda v: self.opl.out(q, v, self.tick))(p)

    def _new_uc(self):
        uc = Uc(UC_ARCH_X86, UC_MODE_16)
        uc.mem_map(0, 0x110000)
        return uc

    def attach_sb(self):
        """the Sound Blaster at 220h (IRQ 7, DMA 1) with its OPL2 at 228h, as the 32-bit machine has it (le32.py);
        for replays that configure sound=sb (EOB3's CINE.EXE), so that EOB1's and EOB2's machines stay as they are"""
        self.dma = hw.Dma8()
        self.sb = hw.Sb(self.dma, lambda: self.now, self.schedule, self.pic.raise_irq,
                        lambda a, n: bytes(self.uc.mem_read(a, n)), self.ips)
        for p in list(range(0x00, 0x10)) + list(hw.Dma8.PAGE):
            self.port_in[p] = (lambda q: lambda: self.dma.inp(q))(p)
            self.port_out[p] = (lambda q: lambda v: self.dma.out(q, v))(p)
        for p in self.sb.ports():
            self.port_in[p] = (lambda q: lambda: self.sb.inp(q))(p)
            self.port_out[p] = (lambda q: lambda v: self.sb.out(q, v))(p)
        for p in (0x228, 0x229):
            self.port_in[p] = (lambda q: lambda: self.opl.inp(q - 0x228 + 0x388))(p)
            self.port_out[p] = (lambda q: lambda v: self.opl.out(q - 0x228 + 0x388, v, self.tick))(p)

    def _vga_chain(self, chained):
        """the sequencer left or entered chain-4 mode: A000h becomes the VGA's planes (MMIO) or RAM again"""
        uc, vga = self.uc, self.vga
        vga.mapped = not chained
        if not chained:
            vga.load_chained(bytes(uc.mem_read(0xA0000, 0x10000)))
            uc.mem_unmap(0xA0000, 0x10000)
            uc.mmio_map(0xA0000, 0x10000, self._vga_read, None, self._vga_write, None)
        else:
            uc.mem_unmap(0xA0000, 0x10000)
            uc.mem_map(0xA0000, 0x10000)
            uc.mem_write(0xA0000, vga.chained_bytes())
        self.log('VGA %s' % ('chain-4' if chained else 'unchained (planar)'))

    def _vga_read(self, uc, off, size, _ud):
        v = 0
        for i in range(size):
            v |= self.vga.mem_read((off + i) & 0xFFFF) << (8 * i)
        return v

    def _vga_write(self, uc, off, size, value, _ud):
        for i in range(size):
            self.vga.mem_write((off + i) & 0xFFFF, value >> (8 * i) & 0xFF)

    # ---- memory and registers ------------------------------------------------------------------------------
    def r(self, name):
        return self.uc.reg_read(REGS[name]) & 0xFFFF

    def w(self, name, val):
        self.uc.reg_write(REGS[name], val & (0xFF if name in BYTE_REGS else 0xFFFF))

    def read(self, seg, off, n):
        a = ((seg << 4) + off) & 0xFFFFF
        if self.vga.planar() and a < 0xB0000 and a + n > 0xA0000:   # the planes: as a read map select would show
            return b''.join(self.read(0, a + i, 1) if not 0xA0000 <= a + i < 0xB0000 else
                            bytes((self.vga.planes[self.vga.gc[4] & 3][a + i - 0xA0000],)) for i in range(n))
        return bytes(self.uc.mem_read(a, n))

    def write(self, seg, off, data):
        addr = ((seg << 4) + off) & 0xFFFFF
        self.uc.mem_write(addr, bytes(data))
        if len(data) > 8:
            # Unicorn keeps translated code across host-side writes: drop it for loaded programs, overlays
            # and file data read into memory (CPU writes are tracked by Unicorn itself).
            self.uc.ctl_remove_cache(addr, addr + len(data))

    def rw(self, seg, off):
        """Word at seg:off; the offset wraps inside the segment like the CPU's stack accesses."""
        off &= 0xFFFF
        if off == 0xFFFF:
            return self.read(seg, 0xFFFF, 1)[0] | (self.read(seg, 0, 1)[0] << 8)
        return struct.unpack('<H', self.read(seg, off, 2))[0]

    def ww(self, seg, off, val):
        off &= 0xFFFF
        if off == 0xFFFF:
            self.write(seg, 0xFFFF, bytes((val & 0xFF,)))
            self.write(seg, 0, bytes(((val >> 8) & 0xFF,)))
        else:
            self.write(seg, off, struct.pack('<H', val & 0xFFFF))

    def push_frame(self, ip, cs, flags):
        ss, sp = self.r('ss'), (self.r('sp') - 6) & 0xFFFF
        for k, v in enumerate((ip, cs, flags)):
            self.ww(ss, sp + 2 * k, v)
        self.w('sp', sp)

    def asciiz(self, seg, off, limit=256):
        b = self.read(seg, off, limit)
        return b.split(b'\0', 1)[0].decode('latin1')

    def regs(self):
        return {n: self.r(n) for n in SAVE_REGS + ('cs', 'ip', 'flags')}

    def set_regs(self, d):
        for n in SAVE_REGS + ('flags',):
            if n in d:
                self.w(n, d[n])
        if 'cs' in d:
            self.jump(d['cs'], d['ip'])

    def jump(self, cs, ip):
        self.uc.reg_write(X.UC_X86_REG_CS, cs)
        self.uc.reg_write(X.UC_X86_REG_IP, ip)

    # Result flags of an HLE call live in the FLAGS word the IRET pops (SS:SP+4 at the stub).
    def set_flag(self, bit, on):
        ss, sp = self.r('ss'), self.r('sp')
        f = self.rw(ss, sp + 4)
        self.ww(ss, sp + 4, (f | bit) if on else (f & ~bit))

    def cf(self, on):
        self.set_flag(0x0001, on)

    def zf(self, on):
        self.set_flag(0x0040, on)

    def caller(self):
        """CS:IP the stub returns to."""
        ss, sp = self.r('ss'), self.r('sp')
        return self.rw(ss, sp + 2), self.rw(ss, sp)

    def retry_int(self):
        """Make the stub return to the INT instruction again (blocking BIOS/DOS calls). False if not an INT call."""
        ss, sp = self.r('ss'), self.r('sp')
        cs, ip = self.rw(ss, sp + 2), self.rw(ss, sp)
        if self.read(cs, ip - 2, 1) != b'\xcd':
            return False
        self.ww(ss, sp, ip - 2)
        self.request_skip()
        return True

    def ivt(self, n):
        off, seg = struct.unpack('<HH', self.read(0, n * 4, 4))
        return seg, off

    def set_ivt(self, n, seg, off):
        self.write(0, n * 4, struct.pack('<HH', off, seg))

    def stub(self, n):
        return BIOS_SEG, STUB_OFF + 4 * n

    def _build_bios(self):
        rom = bytearray(0x10000)
        for n in range(256):
            rom[STUB_OFF + 4 * n:STUB_OFF + 4 * n + 4] = b'\x90\xcf\x90\x90'   # NOP; IRET (a bare IRET reads as 'no driver')
        rom[PLAIN_IRET] = 0xCF
        rom[INT8_OFF:INT8_OFF + len(INT8_CODE)] = INT8_CODE
        rom[TRAMP_OFF:TRAMP_OFF + len(TRAMP_CODE)] = TRAMP_CODE
        rom[0xFFF0:0xFFF5] = b'\xea\x00\x06\x00\xf0'        # reset vector: jmp far F000:0600
        rom[0xFFF5:0xFFFD] = b'01/01/92'
        rom[0xFFFE] = 0xFC                                    # model byte: AT
        self.write(BIOS_SEG, 0, rom)
        for n in range(256):
            self.set_ivt(n, *self.stub(n))
        self.set_ivt(8, BIOS_SEG, INT8_OFF)

    # ---- time -----------------------------------------------------------------------------------------------
    def pit_now(self):
        return self.now * hw.PIT_HZ // self.ips

    def _pit_to_insn(self, pit_ticks):
        return -(-pit_ticks * self.ips // hw.PIT_HZ)

    def _pit_out(self, port, val):
        if self.pit.out(port, val, self.pit_now()):
            self.pit_period_start = self.pit_now()
            self.next_irq0 = max(self.now + 1, self._pit_to_insn(self.pit_period_start + self.pit.divisor()))

    def seconds(self):
        return self.now / self.ips

    # ---- hooks ----------------------------------------------------------------------------------------------
    def _hook_intr(self, uc, intno, _ud):
        if intno == 6:
            self._stop('invalid opcode at %04x:%04x' % (self.r('cs'), self.r('ip')))
            return
        self.poll_key = None
        self.interrupt(intno)

    def interrupt(self, n, ip=None):
        """Enter vector n like the CPU does: push FLAGS, CS, IP; clear IF and TF."""
        flags = self.uc.reg_read(X.UC_X86_REG_EFLAGS) & 0xFFFF
        cs = self.r('cs')
        ip = self.r('ip') if ip is None else ip
        self.push_frame(ip, cs, flags)
        self.uc.reg_write(X.UC_X86_REG_EFLAGS, flags & ~0x0300)
        self.jump(*self.ivt(n))

    def iret(self):
        ss, sp = self.r('ss'), self.r('sp')
        ip, cs, flags = (self.rw(ss, sp + 2 * k) for k in range(3))
        self.w('sp', sp + 6)
        self.uc.reg_write(X.UC_X86_REG_EFLAGS, flags)
        self.jump(cs, ip)

    def _hook_bios(self, uc, addr, size, _ud):
        off = addr - BIOS_SEG * 16
        if STUB_OFF <= off < STUB_OFF + 0x400:
            if (off - STUB_OFF) & 3:
                return
            n = (off - STUB_OFF) >> 2
            self.poll_key = None
            h = self.handlers.get(n)
            if h is None:
                self.unhandled['int%02X/%02X' % (n, self.r('ah'))] += 1
                return
            try:
                h(self)
                if self.skip and not self.halted and (self.r('cs'), self.r('ip')) == self.stub(n):
                    self.iret()               # the slice ends here: finish the stub so IF comes back
            except Fatal as e:
                self._stop(str(e))
            except Exception as e:                     # keep the traceback for the report
                import traceback
                self._stop('handler for INT %02Xh failed: %s\n%s' % (n, e, traceback.format_exc()))
        elif off == TRAP_LOAD:
            ptr, regs = self.callbacks.pop(0)
            self.log('callback %04x:%04x %s' % (ptr + (' '.join('%s=%04x' % kv for kv in sorted(regs.items())),)))
            self.write(BIOS_SEG, TRAMP_PTR, struct.pack('<HH', ptr[1], ptr[0]))
            for k, v in regs.items():
                self.w(k, v)
        elif off == TRAP_DONE:
            self.in_callback = False

    def _hook_in(self, uc, port, size, _ud):
        f = self.port_in.get(port)
        if f is None:
            self.unknown_ports['in %03X' % port] += 1
            v = 0xFF
        else:
            v = f()
        if size == 2:
            g = self.port_in.get(port + 1)
            v |= (g() if g else 0xFF) << 8
        key = (port, uc.reg_read(X.UC_X86_REG_IP), v & self.POLL_MASK.get(port, 0xFFFF))
        if port not in POLL_PORTS:
            self.poll_key = None
        elif key == self.poll_key:
            self.poll_count += 1
            if self.poll_count >= POLL_SKIP:
                self.request_skip()
        else:
            self.poll_key, self.poll_count = key, 0
        for f in self.on_port:
            f(False, port, size, v)
        return v

    def _hook_out(self, uc, port, size, value, _ud):
        self.poll_key = None
        for f in self.on_port:
            f(True, port, size, value)
        for p, v in ((port, value & 0xFF),) + (((port + 1, value >> 8),) if size == 2 else ()):
            f = self.port_out.get(p)
            if f is None:
                self.unknown_ports['out %03X' % p] += 1
            else:
                f(v)

    def _hook_invalid(self, uc, _ud):
        self._stop('invalid instruction at %04x:%04x: %s' % (self.r('cs'), self.r('ip'),
                                                            self.read(self.r('cs'), self.r('ip'), 8).hex()))
        return False

    def _hook_mem_invalid(self, uc, access, addr, size, value, _ud):
        self._stop('invalid memory access at %x from %04x:%04x' % (addr, self.r('cs'), self.r('ip')))
        return False

    def idle_until_irq(self):
        """The program waits in a loop that only an interrupt can end (a known wait loop, see cine.py): stop and let
        virtual time run to the next interrupt without executing the loop, as a CPU infinitely faster than the
        replay's would. Only with interrupts enabled, else nothing could end the wait."""
        if self.uc.reg_read(X.UC_X86_REG_EFLAGS) & 0x200:
            self.idle = True
            self.uc.emu_stop()

    def request_skip(self):
        """End the slice now and let virtual time jump to the planned slice end (idle poll or blocking wait).
        The point of the stop is deterministic, and so is the new time, so replays stay reproducible."""
        if not self.skip:
            self.skip = True
            self.uc.emu_stop()

    def _stop(self, msg):
        self.fatal = msg
        self.halted = True
        self.uc.emu_stop()

    def halt(self):
        self.halted = True
        self.uc.emu_stop()

    # ---- main loop ------------------------------------------------------------------------------------------
    def queue_callback(self, ptr, regs):
        self.callbacks.append((ptr, regs))

    def schedule(self, when, fn):
        self.timer_seq += 1
        heapq.heappush(self.timers, (when, self.timer_seq, fn))

    def _events(self):
        while self.timers and self.timers[0][0] <= self.now:
            heapq.heappop(self.timers)[2]()
        while self.now >= self.next_irq0:
            self.tick += 1
            self.pit_period_start += self.pit.divisor()
            self.next_irq0 = self._pit_to_insn(self.pit_period_start + self.pit.divisor())
            for f in self.on_tick:
                f(self.tick)
            self.pic.raise_irq(0)
        if self.now >= self.next_vsync:
            self.frame_no += 1
            self.retrace_until = self.next_vsync + max(SLICE, self.ips // (FRAME_HZ * 20))
            self.next_vsync = -(-self.frame_no * self.ips // FRAME_HZ)
            for f in self.on_vsync:
                f()
        if self.kbd.feed():
            self.pic.raise_irq(1)
        flags = self.uc.reg_read(X.UC_X86_REG_EFLAGS)
        if flags & 0x200:
            n = self.pic.pending()
            if n is not None:
                self.pic.ack(n)
                self.idle = False
                for f in self.on_deliver:
                    f('irq', n)
                self.interrupt(self.pic.base + n)
            elif self.callbacks and not self.in_callback:
                for f in self.on_deliver:
                    f('cb', self.callbacks[0][1])
                self.in_callback = True
                self.idle = False
                self._enter_trampoline()

    def _enter_trampoline(self):
        flags = self.uc.reg_read(X.UC_X86_REG_EFLAGS) & 0xFFFF
        self.push_frame(self.r('ip'), self.r('cs'), flags)
        self.uc.reg_write(X.UC_X86_REG_EFLAGS, flags & ~0x0300)
        self.jump(BIOS_SEG, TRAMP_OFF)

    def next_event(self):
        t = min(self.next_irq0, self.next_vsync)
        if self.timers:
            t = min(t, self.timers[0][0])
        if self.now < self.retrace_until:
            t = min(t, self.retrace_until)
        return t

    def run_until(self, stop):
        """Run until stop() is true (checked at slice boundaries) or the machine halts."""
        while not self.halted and not stop():
            self._events()
            if self.halted:
                break
            if self.idle:
                self.now = max(self.now, self.next_event())
                continue
            end = min(self.next_event(), self.now + self.slice)
            n = max(1, end - self.now)
            self.slice_end = self.now + n
            self.skip = False
            pc = (self.r('cs') << 4) + self.r('ip')
            try:
                self.uc.emu_start(pc, 0x200000, count=n)
            except UcError as e:
                if not self.halted:
                    self.fatal = 'CPU error %s at %04x:%04x' % (e, self.r('cs'), self.r('ip'))
                    self.halted = True
            self.now = self.slice_end
        return self.fatal
