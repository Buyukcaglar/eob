# SPDX-License-Identifier: GPL-2.0-or-later
"""DOS/4GW high-level emulation for le32.Machine32: the program's process (PSP, environment, selectors), INT 21h
from protected mode (DOS/4GW's 32-bit extensions over dos.py's files), INT 31h DPMI 0.9, and the reflection of
INT 10h/16h/33h and the hardware interrupts to bios.py (docs/99-phase5.md §4.1)."""
import struct

import le32
from le32 import Fatal, RealView, PMView, SEL_CODE, SEL_DATA, SEL_PSP, SEL_ENV, SEL_ZERO, ACC_CODE, ACC_DATA
import machine

RMI = struct.Struct('<IIIIIIIIHHHHHHHHH')     # DPMI real-mode call structure (50 bytes)
RMI_NAMES = ('edi', 'esi', 'ebp', '_res', 'ebx', 'edx', 'ecx', 'eax', 'flags', 'es', 'ds', 'fs', 'gs', 'ip', 'cs',
             'sp', 'ss')
HEAP_ALIGN = 0x1000

# INT 21h functions whose DS:EDX (and ES:EDI, DS:ESI) are 32-bit offsets under DOS/4GW, and those whose ECX/EAX
# counts are 32-bit.
PTR_FUNCS = {0x09, 0x1A, 0x39, 0x3A, 0x3B, 0x3C, 0x3D, 0x3F, 0x40, 0x41, 0x43, 0x47, 0x4E, 0x56, 0x5B}
WIDE_COUNT = {0x3F, 0x40}


class Dos4gw:
    def __init__(self, mc, dos, bios, heap_base, heap_end):
        self.mc, self.dos, self.bios = mc, dos, bios
        self.rview = dos.m                       # the RealView dos.py and bios.py were built on
        self.heap_base = heap_base
        self.heap = heap_base                    # DPMI memory blocks: bump allocator (freed blocks are not reused)
        self.on_exit = lambda code: False        # INT 21h/4Ch hook: True = the machine goes on (a new process)
        self.psp = None
        self.rm_vectors = {}                     # real-mode vectors the program set (restored at exit)
        self.heap_end = heap_end
        self.blocks = {}                         # handle -> (linear, size)
        self.next_handle = 1
        self.dos_sel = {}                        # DOS block segment -> selector
        self.callbacks = {}                      # real-mode callback seg:off -> (pm sel:off, rmi sel:off)
        self.vint = 1
        mc.pm_handlers[0x21] = self.int21
        mc.pm_handlers[0x31] = self.int31
        for n in (0x10, 0x16, 0x33, 0x1A, 0x11, 0x12, 0x15):
            mc.pm_handlers[n] = (lambda k: lambda m: self.reflect(k))(n)
        mc.pm_handlers[0x08] = self.irq0
        mc.pm_handlers[0x09] = lambda m: self.reflect(0x09)
        for n in list(range(0x0A, 0x10)) + list(range(0x70, 0x78)):
            mc.pm_handlers[n] = self.irq_other
        mc.pm_handlers[0x1C] = lambda m: None
        mc.pm_handlers[0x23] = lambda m: None
        mc.pm_handlers[0x24] = lambda m: None

    # ---- process --------------------------------------------------------------------------------------------
    def start(self, name, tail, le, bases):
        """Create the DOS process of LE program `name` (DOS path), load it at `bases` and set the CPU to its entry."""
        mc, dos = self.mc, self.dos
        env = dos.env_block(dos.norm(name))
        env_paras = max(0x10, (len(env) + 15) // 16)
        eseg, _ = dos.alloc(env_paras, 0xFFFF)
        self.rview.write(eseg, 0, env.ljust(env_paras * 16, b'\0'))
        psp, _ = dos.alloc(0x10, 0xFFFF)
        dos.set_owner(psp, psp)
        dos.set_owner(eseg, psp)
        dos.build_psp(psp, psp + 0x10, eseg, psp, tail)
        import os
        dos.proc = __import__('dos').Process(psp, os.path.basename(dos.norm(name)), eseg)
        self.psp = psp
        dos.programs.append((os.path.basename(dos.norm(name)), psp, psp + 0x10, le.sha1))
        mc.set_desc(SEL_PSP >> 3, psp * 16, 0xFF, ACC_DATA)
        mc.set_desc(SEL_ENV >> 3, eseg * 16, env_paras * 16 - 1, ACC_DATA)
        self.rview.ww(psp, 0x2C, SEL_ENV)              # DOS/4GW puts the environment selector in the PSP
        n = le.load(mc.put, bases, SEL_CODE, SEL_DATA)
        mc.log('load %s: %d objects at %s, %d fixups; psp=%04x env=%04x' %
               (name, len(bases), ' '.join('%#x' % b for b in bases), n, psp, eseg))
        for r in ('eax', 'ebx', 'ecx', 'edx', 'esi', 'edi', 'ebp'):
            mc.w(r, 0)
        mc.w('ds', SEL_DATA)
        mc.w('ss', SEL_DATA)
        mc.w('fs', SEL_DATA)
        mc.w('gs', 0)
        mc.w('es', SEL_PSP)
        mc.w('esp', bases[le.esp_obj - 1] + le.esp)
        mc.w('eflags', 0x3202)
        mc.jump(SEL_CODE, bases[le.eip_obj - 1] + le.eip)
        return psp

    # ---- INT 21h --------------------------------------------------------------------------------------------
    def int21(self, mc):
        ah, al = mc.r('ah'), mc.r('al')
        mc.counts['pm-int21/%02X' % ah] += 1
        fn = getattr(self, 'f%02X' % ah, None)
        if fn is not None:
            return fn(mc, al)
        wide = ('dx', 'si', 'di') if ah in PTR_FUNCS else ()
        if ah in WIDE_COUNT:
            wide += ('cx',)
        view = PMView(mc, wide, ('ax',) if ah in WIDE_COUNT else ())
        saved = self.dos.m
        self.dos.m = view
        try:
            self.dos.int21(view)
        finally:
            self.dos.m = saved

    def f25(self, mc, al):                         # set protected-mode vector DS:EDX
        self.mc.pm_vectors[al] = (mc.r('ds'), mc.r('edx'))
        mc.log('pm vector %02x -> %04x:%08x (int21/25)' % (al, mc.r('ds'), mc.r('edx')))

    def f35(self, mc, al):                         # get protected-mode vector -> ES:EBX
        sel, off = self.mc.pm_vectors[al]
        mc.w('es', sel)
        mc.w('ebx', off)

    def f4C(self, mc, al):
        self.dos.m = self.rview
        mc.log('exit code %d' % al)
        self.dos.return_code = al
        self.end_process()
        if not self.on_exit(al):
            mc.halt()

    def end_process(self):
        """What DOS and DOS/4GW do when the program exits: close its files, free its DOS memory, descriptors,
        memory blocks, and restore the interrupt vectors it set."""
        mc, dos = self.mc, self.dos
        dos.m = self.rview
        for vf in dos.handles.values():
            vf.refs -= 1
            if vf.refs <= 0:
                dos.flush(vf)
        dos.handles.clear()
        if self.psp is not None:
            dos.free_owner(self.psp)
        for n, (seg, off) in self.rm_vectors.items():
            self.rview.set_ivt(n, seg, off)
        self.rm_vectors.clear()
        for slot in [s for s in mc.descs if s >= le32.FIRST_FREE_SLOT]:
            mc.free_desc(slot << 3)
        self.dos_sel.clear()
        self.blocks.clear()
        self.next_handle = 1
        if self.heap > self.heap_base:
            mc.put(self.heap_base, bytes(self.heap - self.heap_base))
        self.heap = self.heap_base
        for n in range(256):
            mc.pm_vectors[n] = (SEL_CODE, le32.PM_STUB + 4 * n)
        self.vint = 1
        self.psp = None

    def fFF(self, mc, al):                         # DOS/4G presence check (AX=FF00h, DX=0078h)
        if mc.r('ax') == 0xFF00 and mc.r('dx') == 0x0078:
            mc.w('al', 1)
            mc.w('gs', 0)
        else:
            mc.unhandled['pm-int21/FF%02X' % al] += 1

    def f48(self, mc, al):                         # DOS/4GW: allocate EBX paragraphs of extended memory
        size = mc.r('ebx') * 16
        lin = self._alloc(size)
        if lin is None:
            mc.w('eax', 8)
            return mc.frame_flag(1, True)
        sel = mc.alloc_desc()
        mc.set_desc(sel >> 3, lin, max(size, 1) - 1, ACC_DATA)
        self.sel_block = getattr(self, 'sel_block', {})
        self.sel_block[sel] = lin
        mc.w('eax', sel)
        mc.frame_flag(1, False)

    # ---- memory blocks --------------------------------------------------------------------------------------
    def _alloc(self, size):
        size = (size + HEAP_ALIGN - 1) & ~(HEAP_ALIGN - 1)
        if self.heap + size > self.heap_end:
            return None
        lin = self.heap
        self.heap += size
        self.mc.put(lin, bytes(min(size, 0x10000)))
        return lin

    # ---- INT 31h --------------------------------------------------------------------------------------------
    def int31(self, mc):
        ax = mc.r('ax')
        mc.counts['int31/%04X' % ax] += 1
        fn = getattr(self, 'd%04X' % ax, None)
        if fn is None:
            mc.unhandled['int31/%04X' % ax] += 1
            mc.log('unhandled INT 31h AX=%04X at %04x:%08x' % ((ax,) + mc.caller()))
            mc.w('ax', 0x8001)
            mc.frame_flag(1, True)
            return
        ok = fn(mc)
        mc.frame_flag(1, ok is False)

    def d0000(self, mc):                           # allocate CX descriptors
        sel = mc.alloc_desc(max(1, mc.r('cx')))
        if sel is None:
            mc.w('ax', 0x8011)
            return False
        mc.w('ax', sel)

    def d0001(self, mc):
        if not mc.free_desc(mc.r('bx')):
            mc.w('ax', 0x8022)
            return False

    def d0002(self, mc):                           # real-mode segment -> descriptor
        seg = mc.r('bx')
        if seg not in self.dos_sel:
            sel = mc.alloc_desc()
            mc.set_desc(sel >> 3, seg * 16, 0xFFFF, ACC_DATA, big=False)
            self.dos_sel[seg] = sel
        mc.w('ax', self.dos_sel[seg])

    def d0003(self, mc):
        mc.w('ax', 8)

    def d0006(self, mc):
        base = mc.sel_base(mc.r('bx'))
        mc.w('cx', base >> 16)
        mc.w('dx', base & 0xFFFF)

    def _desc(self, mc):
        slot = mc.r('bx') >> 3
        if slot not in mc.descs:
            mc.w('ax', 0x8022)
            return None
        return slot, mc.descs[slot]

    def d0007(self, mc):
        d = self._desc(mc)
        if d is None:
            return False
        slot, (base, limit, acc, big) = d
        mc.set_desc(slot, (mc.r('cx') << 16) | mc.r('dx'), limit, acc, big)

    def d0008(self, mc):
        d = self._desc(mc)
        if d is None:
            return False
        slot, (base, limit, acc, big) = d
        mc.set_desc(slot, base, (mc.r('cx') << 16) | mc.r('dx'), acc, big)

    def d0009(self, mc):
        d = self._desc(mc)
        if d is None:
            return False
        slot, (base, limit, acc, big) = d
        cl, ch = mc.r('cl'), mc.r('ch')
        mc.set_desc(slot, base, limit, cl | 0x80, bool(ch & 0x40))

    def d000A(self, mc):                           # data alias of a code descriptor
        d = self._desc(mc)
        if d is None:
            return False
        slot, (base, limit, acc, big) = d
        sel = mc.alloc_desc()
        mc.set_desc(sel >> 3, base, limit, ACC_DATA, big)
        mc.w('ax', sel)

    def d000B(self, mc):                           # get descriptor -> ES:EDI
        d = self._desc(mc)
        if d is None:
            return False
        mc.put(mc.linear(mc.r('es'), mc.r('edi')), mc.mem(le32.GDT_BASE + 8 * d[0], 8))

    def d000C(self, mc):                           # set descriptor from ES:EDI
        slot = mc.r('bx') >> 3
        raw = mc.mem(mc.linear(mc.r('es'), mc.r('edi')), 8)
        base, limit, acc, fl = le32.parse_descriptor(raw)
        mc.set_desc(slot, base, limit, acc | 0x80, bool(fl & 4))

    def d0100(self, mc):                           # allocate BX paragraphs of DOS memory -> AX seg, DX selector
        self.dos.m = self.rview
        seg, largest = self.dos.alloc(mc.r('bx'), self.dos.proc.psp)
        if seg is None:
            mc.w('ax', 8)
            mc.w('bx', largest)
            return False
        sel = mc.alloc_desc()
        mc.set_desc(sel >> 3, seg * 16, mc.r('bx') * 16 - 1, ACC_DATA)
        self.dos_sel[seg] = sel
        mc.w('ax', seg)
        mc.w('dx', sel)

    def d0101(self, mc):
        sel = mc.r('dx')
        seg = mc.sel_base(sel) >> 4
        self.dos.free(seg)
        mc.free_desc(sel)
        self.dos_sel.pop(seg, None)

    def d0102(self, mc):
        sel = mc.r('dx')
        seg = mc.sel_base(sel) >> 4
        ok, size = self.dos.resize(seg, mc.r('bx'))
        if not ok:
            mc.w('ax', 8)
            mc.w('bx', size)
            return False
        base, limit, acc, big = mc.descs[sel >> 3]
        mc.set_desc(sel >> 3, base, mc.r('bx') * 16 - 1, acc, big)

    def d0200(self, mc):                           # get real-mode vector -> CX:DX
        seg, off = self.rview.ivt(mc.r('bl'))
        mc.w('cx', seg)
        mc.w('dx', off)

    def d0201(self, mc):
        self.rm_vectors.setdefault(mc.r('bl'), self.rview.ivt(mc.r('bl')))
        mc.log('real-mode vector %02x -> %04x:%04x' % (mc.r('bl'), mc.r('cx'), mc.r('dx')))
        self.rview.set_ivt(mc.r('bl'), mc.r('cx'), mc.r('dx'))

    def d0202(self, mc):                           # get exception handler
        mc.w('cx', SEL_CODE)
        mc.w('edx', le32.PM_STUB + 4 * 0xF0)

    def d0203(self, mc):
        mc.log('exception handler %02x -> %04x:%08x (ignored)' % (mc.r('bl'), mc.r('cx'), mc.r('edx')))

    def d0204(self, mc):                           # get protected-mode vector -> CX:EDX
        sel, off = mc.pm_vectors[mc.r('bl')]
        mc.w('cx', sel)
        mc.w('edx', off)

    def d0205(self, mc):
        n = mc.r('bl')
        mc.pm_vectors[n] = (mc.r('cx'), mc.r('edx'))
        mc.log('pm vector %02x -> %04x:%08x' % (n, mc.r('cx'), mc.r('edx')))

    def d0300(self, mc):                           # simulate real-mode interrupt BL with the structure at ES:EDI
        n = mc.r('bl')
        at = mc.linear(mc.r('es'), mc.r('edi'))
        vals = RMI.unpack(mc.mem(at, RMI.size))
        regs = dict(zip(RMI_NAMES, vals))
        seg, off = self.rview.ivt(n)
        if (seg, off) != self.rview.stub(n):
            raise Fatal('INT 31h/0300h: real-mode vector %02x was replaced (%04x:%04x)' % (n, seg, off))
        view = RealView(mc, regs)
        h = mc.rm_handlers.get(n)
        mc.counts['rm-int%02X/%02X' % (n, (regs['eax'] >> 8) & 0xFF)] += 1
        if h is None:
            mc.unhandled['rm-int%02X/%04X' % (n, regs['eax'] & 0xFFFF)] += 1
        else:
            saved = self.dos.m
            self.dos.m = view
            try:
                h(view)
            finally:
                self.dos.m = saved
        mc.put(at, RMI.pack(*(regs[k] & (0xFFFFFFFF if k[0] == 'e' or k == '_res' else 0xFFFF) for k in RMI_NAMES)))

    def d0303(self, mc):                           # allocate a real-mode callback (not modelled: refused)
        mc.log('real-mode callback for %04x:%08x refused' % (mc.r('ds'), mc.r('esi')))
        mc.w('ax', 0x8015)
        return False

    def d0400(self, mc):
        mc.w('ax', 0x005A)                         # DPMI 0.90
        mc.w('bx', 0x0005)                         # 32-bit host, virtual memory off
        mc.w('cl', 4)                              # 486
        mc.w('dx', 0x0870)                         # PIC bases

    def d0500(self, mc):                           # free memory information -> ES:EDI
        free = self.heap_end - self.heap
        info = struct.pack('<12I', free, free // 4096, free // 4096, free // 4096, free // 4096, free // 4096,
                           free // 4096, free // 4096, free // 4096, 0, 0, 0) + b'\xff' * 0
        mc.put(mc.linear(mc.r('es'), mc.r('edi')), info.ljust(0x30, b'\xff'))

    def d0501(self, mc):                           # allocate BX:CX bytes -> BX:CX linear, SI:DI handle
        size = (mc.r('bx') << 16) | mc.r('cx')
        lin = self._alloc(size)
        if lin is None:
            mc.w('ax', 0x8013)
            return False
        h = self.next_handle
        self.next_handle += 1
        self.blocks[h] = (lin, size)
        mc.w('bx', lin >> 16)
        mc.w('cx', lin & 0xFFFF)
        mc.w('si', h >> 16)
        mc.w('di', h & 0xFFFF)
        mc.log('dpmi alloc %#x bytes -> %#x (handle %d)' % (size, lin, h))

    def d0502(self, mc):
        h = (mc.r('si') << 16) | mc.r('di')
        self.blocks.pop(h, None)

    def d0503(self, mc):                           # resize: always moves (new block, copy)
        h = (mc.r('si') << 16) | mc.r('di')
        size = (mc.r('bx') << 16) | mc.r('cx')
        if h not in self.blocks:
            mc.w('ax', 0x8023)
            return False
        old, osize = self.blocks[h]
        if size <= ((osize + HEAP_ALIGN - 1) & ~(HEAP_ALIGN - 1)):
            lin = old
        else:
            lin = self._alloc(size)
            if lin is None:
                mc.w('ax', 0x8013)
                return False
            mc.put(lin, mc.mem(old, osize))
        self.blocks[h] = (lin, size)
        mc.w('bx', lin >> 16)
        mc.w('cx', lin & 0xFFFF)

    def d0600(self, mc):
        pass

    def d0601(self, mc):
        pass

    def d0800(self, mc):                           # physical address mapping: identity
        pass

    def d0900(self, mc):
        mc.w('al', self.vint)
        self.vint = 0

    def d0901(self, mc):
        mc.w('al', self.vint)
        self.vint = 1

    def d0902(self, mc):
        mc.w('al', self.vint)

    # ---- reflected interrupts -------------------------------------------------------------------------------
    def reflect(self, n):
        """A software or hardware interrupt the program left to the default handler: run the real-mode HLE on the
        CPU's registers (low words; segment registers are not passed, as under DOS/4GW)."""
        mc = self.mc
        regs = {k: mc.r(k) for k in ('eax', 'ebx', 'ecx', 'edx', 'esi', 'edi', 'ebp')}
        regs.update(flags=mc.d32(mc._frame() + 8) & 0xFFFF, ds=0, es=0, fs=0, gs=0, ss=0, sp=0)
        h = mc.rm_handlers.get(n)
        if h is None:
            mc.unhandled['pm-int%02X/%04X' % (n, regs['eax'] & 0xFFFF)] += 1
            return
        view = RealView(mc, regs)
        h(view)
        for k in ('eax', 'ebx', 'ecx', 'edx', 'esi', 'edi', 'ebp'):
            mc.w(k, regs[k])
        a = mc._frame() + 8
        f = mc.d32(a)
        mc.put(a, struct.pack('<I', (f & ~0x08D5) | (regs['flags'] & 0x08D5)))

    def irq0(self, mc):
        t = struct.unpack('<I', self.rview.read(0x40, 0x6C, 4))[0] + 1
        self.rview.write(0x40, 0x6C, struct.pack('<I', t))
        mc.pic.eoi()

    def irq_other(self, mc):
        mc.pic.eoi()
