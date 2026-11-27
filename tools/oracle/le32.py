# SPDX-License-Identifier: GPL-2.0-or-later
# GPL-2.0-or-later (not 3.0) because it imports Unicorn, which is GPL-2.0.
"""32-bit oracle machine: LE loader and DOS/4GW (DPMI 0.9 host + DOS extender) high-level emulation
(docs/99-phase5.md §4.1, docs/93-hle.md addendum).

The program runs in a flat protected-mode address space under Unicorn (UC_MODE_32, CR0.PE set, ring 0, a GDT whose
descriptors are the program's selectors). The first megabyte is real-mode memory, shared with the 16-bit HLE: the
BIOS data area, the IVT with the BIOS stubs of machine.py, DOS memory blocks (MCB chain of dos.py), the mode-13h
framebuffer at 0xA0000. Nothing runs in real mode: real-mode services (INT 31h/0300h, interrupts reflected from
protected mode) call the Python handlers of bios.py and dos.py through a register view.

Protected-mode interrupts follow machine.py's model: every vector initially points to a NOP/IRETD stub in the BIOS
area whose code hook runs the Python handler; vectors a program installs (INT 31h/0205h, INT 21h/25h) are entered
like on the CPU (EFLAGS, CS, EIP pushed). Hardware IRQs 0-7 arrive at vectors 08h-0Fh, as under DOS/4GW.
"""
import collections, os, struct, sys

from unicorn import Uc, UC_ARCH_X86, UC_MODE_32, UC_HOOK_CODE, UcError
from unicorn import x86_const as X

import hw
import machine
from machine import Machine, Fatal

REGS32 = {n: getattr(X, 'UC_X86_REG_' + n.upper()) for n in
          ('eax', 'ebx', 'ecx', 'edx', 'esi', 'edi', 'ebp', 'esp', 'eip', 'eflags', 'cs', 'ds', 'es', 'fs', 'gs',
           'ss', 'ax', 'bx', 'cx', 'dx', 'si', 'di', 'bp', 'sp', 'al', 'ah', 'bl', 'bh', 'cl', 'ch', 'dl', 'dh')}
REGS32['flags'] = X.UC_X86_REG_EFLAGS
REGS32['ip'] = X.UC_X86_REG_EIP
WIDE = {'ax': 'eax', 'bx': 'ebx', 'cx': 'ecx', 'dx': 'edx', 'si': 'esi', 'di': 'edi', 'bp': 'ebp', 'sp': 'esp'}
BYTES = {'al': ('eax', 0), 'ah': ('eax', 8), 'bl': ('ebx', 0), 'bh': ('ebx', 8), 'cl': ('ecx', 0), 'ch': ('ecx', 8),
         'dl': ('edx', 0), 'dh': ('edx', 8)}

MEM_SIZE = 0x02000000          # 32 MB of linear (= physical) memory
GDT_BASE = 0x00110000          # 64 KB: 8,192 descriptors
GDT_SLOTS = 0x2000
IMAGE_BASE = 0x00200000        # first LE object; later objects follow on 64 KB boundaries
PM_STUB = 0x000F1000           # F000:1000 + 4n: protected-mode NOP/IRETD stub of vector n (flat code selector)
PM_STUB_END = PM_STUB + 0x400
PM_RETURN = 0x000F1400         # F000:1400: hooked HLT that ends a nested call into protected-mode code
SEL_CODE, SEL_DATA, SEL_PSP, SEL_ENV, SEL_ZERO = 0x08, 0x10, 0x18, 0x20, 0x28
SEL_BDA = 0x40                 # DOS/4GW's fixed selector of the BIOS data area (0x400)
FIRST_FREE_SLOT = 0x10
ACC_CODE, ACC_DATA = 0x9A, 0x92


# ---- LE executables ------------------------------------------------------------------------------------------
class LE:
    """A Linear Executable: objects, pages and fixups (IBM OS/2 LX/LE layout as written by WLINK for DOS/4GW)."""

    def __init__(self, data, name=''):
        self.data, self.name = data, name
        self.sha1 = __import__('hashlib').sha1(data).hexdigest()
        if data[:2] != b'MZ':
            raise Fatal('%s: no MZ stub' % name)
        self.hdr = h = struct.unpack_from('<I', data, 0x3C)[0]
        if data[h:h + 2] != b'LE':
            raise Fatal('%s: no LE header at %#x' % (name, h))
        u = lambda o: struct.unpack_from('<I', data, h + o)[0]
        self.npages, self.page_size, self.last_page = u(0x14), u(0x28), u(0x2C)
        self.eip_obj, self.eip, self.esp_obj, self.esp = u(0x18), u(0x1C), u(0x20), u(0x24)
        self.data_pages = u(0x80)
        self.objects = []
        for i in range(u(0x44)):
            vsize, base, flags, first, count, _ = struct.unpack_from('<6I', data, h + u(0x40) + 24 * i)
            self.objects.append(dict(vsize=vsize, base=base, flags=flags, first=first, count=count))
        pm = h + u(0x48)
        self.page_map = [struct.unpack_from('>I', data, pm + 4 * i)[0] >> 8 for i in range(self.npages)]
        self.fixpage = [struct.unpack_from('<I', data, h + u(0x68) + 4 * i)[0] for i in range(self.npages + 1)]
        self.fixrec = h + u(0x6C)

    def page_bytes(self, n):
        """File bytes of logical page n (1-based)."""
        idx = self.page_map[n - 1]
        off = self.data_pages + (idx - 1) * self.page_size
        size = self.last_page if n == self.npages else self.page_size
        return self.data[off:off + size]

    def fixups(self, n):
        """(source offset in page, type, target object, target offset) of logical page n (1-based)."""
        d = self.data
        p, end = self.fixrec + self.fixpage[n - 1], self.fixrec + self.fixpage[n]
        out = []
        while p < end:
            src, flags = d[p], d[p + 1]
            p += 2
            if flags & 3:
                raise Fatal('%s: imported fixup (flags %02x) in page %d' % (self.name, flags, n))
            if src & 0x20:
                cnt = d[p]
                p += 1
            else:
                srcoff = struct.unpack_from('<h', d, p)[0]
                p += 2
            if flags & 0x40:
                obj = struct.unpack_from('<H', d, p)[0]
                p += 2
            else:
                obj = d[p]
                p += 1
            kind = src & 0x0F
            if kind == 2:
                tgt = 0
            elif flags & 0x10:
                tgt = struct.unpack_from('<I', d, p)[0]
                p += 4
            else:
                tgt = struct.unpack_from('<H', d, p)[0]
                p += 2
            if src & 0x20:
                offs = struct.unpack_from('<%dh' % cnt, d, p)
                p += 2 * cnt
            else:
                offs = (srcoff,)
            for o in offs:
                out.append((o, kind, obj, tgt))
        return out

    def load(self, put, bases, sel_code, sel_data):
        """Write the image with put(linear, bytes); bases[i] = linear base of object i+1. Returns the fixup count."""
        img = {}
        for i, o in enumerate(self.objects):
            buf = bytearray(max(o['vsize'], o['count'] * self.page_size))
            for k in range(o['count']):
                pg = self.page_bytes(o['first'] + k)
                buf[k * self.page_size:k * self.page_size + len(pg)] = pg
            img[i] = buf
        nfix = 0
        for i, o in enumerate(self.objects):
            buf = img[i]
            for k in range(o['count']):
                page_off = k * self.page_size
                for so, kind, obj, tgt in self.fixups(o['first'] + k):
                    at = page_off + so
                    target = bases[obj - 1] + tgt
                    sel = sel_code if self.objects[obj - 1]['flags'] & 4 else sel_data
                    if kind == 7:
                        val = struct.pack('<I', target)
                    elif kind == 8:
                        val = struct.pack('<i', target - (bases[i] + at + 4))
                    elif kind == 5:
                        val = struct.pack('<H', target & 0xFFFF)
                    elif kind == 2:
                        val = struct.pack('<H', sel)
                    elif kind == 6:
                        val = struct.pack('<IH', target, sel)
                    else:
                        raise Fatal('%s: fixup type %d at object %d +%#x' % (self.name, kind, i + 1, at))
                    if at < 0 or at + len(val) > len(buf):          # fixups that straddle the page are listed twice
                        if at < 0:
                            continue
                        val = val[:len(buf) - at]
                    buf[at:at + len(val)] = val
                    nfix += 1
            put(bases[i], bytes(buf[:max(o['vsize'], 1)]))
        return nfix


def descriptor(base, limit, access, big=True):
    gran = limit > 0xFFFFF
    if gran:
        limit >>= 12
    flags = (0x8 if gran else 0) | (0x4 if big else 0)
    return struct.pack('<HHBBBB', limit & 0xFFFF, base & 0xFFFF, (base >> 16) & 0xFF, access,
                       ((limit >> 16) & 0x0F) | (flags << 4), (base >> 24) & 0xFF)


def parse_descriptor(d):
    lim0, b0, b1, acc, fl, b2 = struct.unpack('<HHBBBB', d)
    base = b0 | (b1 << 16) | (b2 << 24)
    limit = lim0 | ((fl & 0x0F) << 16)
    if fl & 0x80:
        limit = (limit << 12) | 0xFFF
    return base, limit, acc, fl >> 4


# ---- register views for the 16-bit HLE ------------------------------------------------------------------------
class RealView:
    """A real-mode register set (INT 31h/0300h structure or a reflected interrupt) seen by bios.py/dos.py handlers:
    r/w on 16-bit names, real-mode seg:off memory, flags in the set itself."""

    def __init__(self, mc, regs):
        self.mc, self.regs = mc, regs         # regs: dict of 32-bit values eax.. and 16-bit ds/es/fs/gs/ss/sp/flags

    def __getattr__(self, name):
        return getattr(self.mc, name)

    def r(self, name):
        if name in BYTES:
            full, sh = BYTES[name]
            return (self.regs[full] >> sh) & 0xFF
        if name in WIDE:
            return self.regs[WIDE[name]] & 0xFFFF
        return self.regs[name] & 0xFFFF

    def w(self, name, val):
        if name in BYTES:
            full, sh = BYTES[name]
            self.regs[full] = (self.regs[full] & ~(0xFF << sh)) | ((val & 0xFF) << sh)
        elif name in WIDE:
            self.regs[WIDE[name]] = (self.regs[WIDE[name]] & 0xFFFF0000) | (val & 0xFFFF)
        else:
            self.regs[name] = val & 0xFFFF

    def cf(self, on):
        self.regs['flags'] = (self.regs['flags'] | 1) if on else (self.regs['flags'] & ~1)

    def zf(self, on):
        self.regs['flags'] = (self.regs['flags'] | 0x40) if on else (self.regs['flags'] & ~0x40)

    def caller(self):
        return 0, 0

    def retry_int(self):
        return False

    # real-mode memory: Machine's own methods take seg:off
    def read(self, seg, off, n):
        return Machine.read(self.mc, seg, off, n)

    def write(self, seg, off, data):
        return Machine.write(self.mc, seg, off, data)

    def rw(self, seg, off):
        return Machine.rw(self.mc, seg, off)

    def ww(self, seg, off, val):
        return Machine.ww(self.mc, seg, off, val)

    def asciiz(self, seg, off, limit=256):
        return Machine.asciiz(self.mc, seg, off, limit)

    def ivt(self, n):
        return Machine.ivt(self.mc, n)

    def set_ivt(self, n, seg, off):
        return Machine.set_ivt(self.mc, n, seg, off)


class PMView:
    """The live CPU registers at a protected-mode interrupt stub, for handlers written for 16-bit registers:
    16-bit names read the low words (names in `wide` read the full 32-bit register), writes keep the upper words
    (names in `wide_out` write the full register); seg:off is selector:offset; flags go to the IRETD frame."""

    def __init__(self, mc, wide=(), wide_out=()):
        self.mc, self.wide, self.wide_out = mc, set(wide), set(wide_out)

    def __getattr__(self, name):
        return getattr(self.mc, name)

    def r(self, name):
        if name in self.wide:
            return self.mc.r(WIDE[name])
        return self.mc.r(name) & (0xFF if name in BYTES else 0xFFFF)

    def w(self, name, val):
        if name in self.wide_out:
            self.mc.w(WIDE[name], val)
        elif name in WIDE:
            full = WIDE[name]
            self.mc.w(full, (self.mc.r(full) & 0xFFFF0000) | (val & 0xFFFF))
        else:
            self.mc.w(name, val)

    def read(self, sel, off, n):
        return self.mc.mem(self.mc.sel_base(sel) + off, n)

    def write(self, sel, off, data):
        self.mc.put(self.mc.sel_base(sel) + off, data)

    def rw(self, sel, off):
        return struct.unpack('<H', self.read(sel, off, 2))[0]

    def ww(self, sel, off, val):
        self.write(sel, off, struct.pack('<H', val & 0xFFFF))

    def asciiz(self, sel, off, limit=256):
        return self.read(sel, off, limit).split(b'\0', 1)[0].decode('latin1')

    def cf(self, on):
        self.mc.frame_flag(0x0001, on)

    def zf(self, on):
        self.mc.frame_flag(0x0040, on)

    def caller(self):
        return self.mc.caller()

    def retry_int(self):
        return self.mc.retry_int()


# ---- the machine ------------------------------------------------------------------------------------------------
class Machine32(Machine):
    # VFX waits for the vertical retrace (bit 3) while bit 0 (display enable) toggles on every read
    POLL_MASK = {0x3DA: 0x08, 0x3BA: 0x08}

    def __init__(self, **kw):
        self.descs = {}                    # GDT slot -> (base, limit, access, big)
        self.pm_vectors = {}               # vector -> (selector, offset)
        self.pm_handlers = {}              # vector -> callable(machine32) at the protected-mode stub
        self.nested = []                   # nested protected-mode calls (callbacks run from Python)
        super().__init__(**kw)
        self.rm_handlers = self.handlers   # 16-bit HLE handlers (bios.py, dos.py) registered on views
        self.uc.hook_add(UC_HOOK_CODE, self._hook_pm, None, PM_STUB, PM_RETURN + 1)
        self._init_pm()
        self.dma = hw.Dma8()
        self.sb = hw.Sb(self.dma, lambda: self.now, self.schedule, self.pic.raise_irq, self.mem, self.ips)
        for p in list(range(0x00, 0x10)) + list(hw.Dma8.PAGE):
            self.port_in[p] = (lambda q: lambda: self.dma.inp(q))(p)
            self.port_out[p] = (lambda q: lambda v: self.dma.out(q, v))(p)
        for p in self.sb.ports():
            self.port_in[p] = (lambda q: lambda: self.sb.inp(q))(p)
            self.port_out[p] = (lambda q: lambda v: self.sb.out(q, v))(p)
        for p in (0x228, 0x229):                     # the Sound Blaster's own OPL2 ports
            self.port_in[p] = (lambda q: lambda: self.opl.inp(q - 0x228 + 0x388))(p)
            self.port_out[p] = (lambda q: lambda v: self.opl.out(q - 0x228 + 0x388, v, self.tick))(p)

    def _new_uc(self):
        uc = Uc(UC_ARCH_X86, UC_MODE_32)
        uc.mem_map(0, MEM_SIZE)
        return uc

    def _init_pm(self):
        rom = bytearray(PM_RETURN + 1 - PM_STUB)
        for n in range(256):
            rom[4 * n:4 * n + 4] = b'\x90\xcf\x90\x90'          # NOP; IRETD
        rom[PM_RETURN - PM_STUB] = 0xF4                        # HLT (never executed: the hook stops first)
        self.put(PM_STUB, bytes(rom))
        self.set_desc(SEL_CODE >> 3, 0, 0xFFFFFFFF, ACC_CODE)
        self.set_desc(SEL_DATA >> 3, 0, 0xFFFFFFFF, ACC_DATA)
        self.set_desc(SEL_ZERO >> 3, 0, 0xFFFFF, ACC_DATA)
        self.set_desc(SEL_BDA >> 3, 0x400, 0xFFFF, ACC_DATA)
        self.uc.reg_write(X.UC_X86_REG_GDTR, (0, GDT_BASE, GDT_SLOTS * 8 - 1, 0))
        self.uc.reg_write(X.UC_X86_REG_CR0, self.uc.reg_read(X.UC_X86_REG_CR0) | 1)
        for r in ('ss', 'ds', 'es', 'fs', 'gs'):
            self.w(r, SEL_DATA)
        self.uc.reg_write(X.UC_X86_REG_CS, SEL_CODE)
        for n in range(256):
            self.pm_vectors[n] = (SEL_CODE, PM_STUB + 4 * n)

    # ---- descriptors ----------------------------------------------------------------------------------------
    def set_desc(self, slot, base, limit, access, big=True):
        self.descs[slot] = (base, limit, access, big)
        self.put(GDT_BASE + 8 * slot, descriptor(base, limit, access, big))

    def alloc_desc(self, count=1):
        slot = FIRST_FREE_SLOT
        while True:
            if all(slot + k not in self.descs for k in range(count)):
                for k in range(count):
                    self.set_desc(slot + k, 0, 0, ACC_DATA)
                return slot << 3
            slot += 1
            if slot + count > GDT_SLOTS:
                return None

    def free_desc(self, sel):
        slot = sel >> 3
        if slot < FIRST_FREE_SLOT or slot not in self.descs:
            return False
        del self.descs[slot]
        self.put(GDT_BASE + 8 * slot, bytes(8))
        return True

    def sel_base(self, sel):
        d = self.descs.get(sel >> 3)
        if d is None:
            raise Fatal('selector %04x is not allocated' % sel)
        return d[0]

    # ---- memory and registers -------------------------------------------------------------------------------
    def mem(self, addr, n):
        return bytes(self.uc.mem_read(addr, n))

    def put(self, addr, data):
        data = bytes(data)
        self.uc.mem_write(addr, data)
        if len(data) > 8:
            self.uc.ctl_remove_cache(addr, addr + len(data))

    def d32(self, addr):
        return struct.unpack('<I', self.mem(addr, 4))[0]

    def r(self, name):
        v = self.uc.reg_read(REGS32[name])
        if name in WIDE or name in ('cs', 'ds', 'es', 'fs', 'gs', 'ss'):
            return v & 0xFFFF
        if name in BYTES:
            return v & 0xFF
        return v & 0xFFFFFFFF

    def w(self, name, val):
        if name in BYTES:
            val &= 0xFF
        elif name in WIDE or name in ('cs', 'ds', 'es', 'fs', 'gs', 'ss'):
            val &= 0xFFFF
        else:
            val &= 0xFFFFFFFF
        self.uc.reg_write(REGS32[name], val)

    def linear(self, sel, off):
        return (self.sel_base(sel) + off) & 0xFFFFFFFF

    def pc(self):
        return self.linear(self.r('cs'), self.r('eip'))

    def push32(self, val):
        esp = (self.r('esp') - 4) & 0xFFFFFFFF
        self.put(self.linear(self.r('ss'), esp), struct.pack('<I', val & 0xFFFFFFFF))
        self.w('esp', esp)

    def jump(self, cs, ip):
        self.uc.reg_write(X.UC_X86_REG_CS, cs)
        self.uc.reg_write(X.UC_X86_REG_EIP, ip)

    def regs(self):
        return {n: self.r(n) for n in ('eax', 'ebx', 'ecx', 'edx', 'esi', 'edi', 'ebp', 'esp', 'ds', 'es', 'fs',
                                       'gs', 'ss', 'cs', 'eip', 'eflags')}

    def set_regs(self, d):
        for n in ('eax', 'ebx', 'ecx', 'edx', 'esi', 'edi', 'ebp', 'esp', 'ds', 'es', 'fs', 'gs', 'ss', 'eflags'):
            if n in d:
                self.w(n, d[n])
        if 'cs' in d:
            self.jump(d['cs'], d['eip'])

    # The IRETD frame at a stub: EIP, CS, EFLAGS at SS:ESP.
    def _frame(self):
        return self.linear(self.r('ss'), self.r('esp'))

    def frame_flag(self, bit, on):
        a = self._frame() + 8
        f = self.d32(a)
        self.put(a, struct.pack('<I', (f | bit) if on else (f & ~bit)))

    def caller(self):
        a = self._frame()
        return self.d32(a + 4) & 0xFFFF, self.d32(a)

    def retry_int(self):
        a = self._frame()
        cs, eip = self.d32(a + 4) & 0xFFFF, self.d32(a)
        if self.mem(self.linear(cs, eip - 2), 1) != b'\xcd':
            return False
        self.put(a, struct.pack('<I', eip - 2))
        self.request_skip()
        return True

    # ---- interrupts -----------------------------------------------------------------------------------------
    def interrupt(self, n, ip=None):
        flags = self.r('eflags')
        self.push32(flags)
        self.push32(self.r('cs'))
        self.push32(self.r('eip') if ip is None else ip)
        self.w('eflags', flags & ~0x0300)
        self.jump(*self.pm_vectors[n])

    def iret(self):
        a = self._frame()
        eip, cs, flags = self.d32(a), self.d32(a + 4) & 0xFFFF, self.d32(a + 8)
        self.w('esp', self.r('esp') + 12)
        self.w('eflags', flags)
        self.jump(cs, eip)

    def _hook_intr(self, uc, intno, _ud):
        if intno in (0, 1, 3, 4, 5, 6, 8, 10, 11, 12, 13, 14, 16, 17):
            if intno in (0, 6, 13, 14) or not self._is_soft_int(intno):
                self._stop('CPU exception %d at %04x:%08x' % (intno, self.r('cs'), self.r('eip')))
                return
        self.poll_key = None
        self.interrupt(intno)

    def _is_soft_int(self, n):
        try:
            return self.mem(self.pc() - 2, 2) == bytes((0xCD, n))
        except Exception:
            return False

    def _hook_pm(self, uc, addr, size, _ud):
        if addr == PM_RETURN:
            self.nested_done = True
            self.uc.emu_stop()
            return
        off = addr - PM_STUB
        if off & 3:
            return
        n = off >> 2
        self.poll_key = None
        h = self.pm_handlers.get(n)
        if h is None:
            self.unhandled['pm-int%02X/%04X' % (n, self.r('ax'))] += 1
            return
        try:
            h(self)
            if self.skip and not self.halted and self.pc() == addr:
                self.iret()
        except Fatal as e:
            self._stop(str(e))
        except Exception as e:
            import traceback
            self._stop('handler for INT %02Xh failed: %s\n%s' % (n, e, traceback.format_exc()))

    def _enter_trampoline(self):
        """Mouse event handlers are real-mode code; AESOP installs a 5-instruction stub (MOUSE.C) that stores BX,
        CX, DX at 0:04F4..04F9. That stub is emulated here; any other handler stops the run."""
        ptr, regs = self.callbacks.pop(0)
        code = Machine.read(self, ptr[0], ptr[1], 18)
        if code[:5] != b'\xbe\x00\x00\x8e\xde' or code[17] != 0xCB:
            self.in_callback = False
            raise Fatal('real-mode callback %04x:%04x is not the AESOP mouse stub' % ptr)
        a, b, c = struct.unpack_from('<HHH', code, 7), struct.unpack_from('<H', code, 11), struct.unpack_from('<H', code, 15)
        for reg, at in (('bx', a[0]), ('cx', b[0]), ('dx', c[0])):
            Machine.ww(self, 0, at, regs[reg])
        self.in_callback = False

    def _events(self):
        try:
            super()._events()
        except Fatal as e:
            self._stop(str(e))

    def run_until(self, stop):
        while not self.halted and not stop():
            self._events()
            if self.halted:
                break
            end = min(self.next_event(), self.now + machine.SLICE)
            n = max(1, end - self.now)
            self.slice_end = self.now + n
            self.skip = False
            try:
                self.uc.emu_start(self.pc(), 0xFFFFFFF0, count=n)
            except UcError as e:
                if not self.halted:
                    self.fatal = 'CPU error %s at %04x:%08x' % (e, self.r('cs'), self.r('eip'))
                    self.halted = True
            self.now = self.slice_end
        return self.fatal
