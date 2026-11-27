# SPDX-License-Identifier: GPL-2.0-or-later
"""Hardware models of the oracle harness: PIC, PIT, keyboard controller, VGA ports, OPL2 (docs/93-hle.md §3).

All state changes are driven by the virtual clock (instruction count) of the machine; nothing reads the host clock.
"""
import hashlib

PIT_HZ = 1193182


class Pic:
    """8259A master (IRQ 0-7 at vectors 08h-0Fh). The slave is accepted and ignored."""

    def __init__(self):
        self.irr = 0
        self.isr = 0
        self.imr = 0xB8          # BIOS default: timer, keyboard, cascade, COM2/COM1 ... (bits 3,4,5,7 masked)
        self.read_isr = False
        self.icw = []                # initialisation words still expected on port 21h
        self.base = 0x08
        self.slave_imr = 0xFF

    def raise_irq(self, n):
        self.irr |= 1 << n

    def pending(self):
        """IRQ number that may be delivered now, or None."""
        req = self.irr & ~self.imr
        for n in range(8):
            if self.isr & (1 << n):
                return None          # an equal or higher-priority request is in service
            if req & (1 << n):
                return n
        return None

    def ack(self, n):
        self.irr &= ~(1 << n)
        self.isr |= 1 << n

    def eoi(self):
        for n in range(8):
            if self.isr & (1 << n):
                self.isr &= ~(1 << n)
                return n
        return None

    def out(self, port, val):
        if port == 0x20:
            if val & 0x10:                         # ICW1
                self.icw = ['icw2'] + ([] if val & 2 else ['icw3']) + (['icw4'] if val & 1 else [])
                self.imr = 0
                self.isr = self.irr = 0
            elif val == 0x20:
                self.eoi()
            elif val & 0xF8 == 0x60:
                self.isr &= ~(1 << (val & 7))
            elif val & 0x18 == 0x08:              # OCW3
                if val & 2:
                    self.read_isr = bool(val & 1)
        elif port == 0x21:
            if self.icw:
                if self.icw.pop(0) == 'icw2':
                    self.base = val & 0xF8
            else:
                self.imr = val
        elif port == 0xA1:
            self.slave_imr = val

    def inp(self, port):
        if port == 0x20:
            return self.isr if self.read_isr else self.irr
        if port == 0x21:
            return self.imr
        if port == 0xA1:
            return self.slave_imr
        return 0


class Pit:
    """8253/8254. Channel 0 drives IRQ0; channel 2 only stores its state (speaker)."""

    def __init__(self, divisor=65536):
        self.ch = [dict(div=divisor, mode=3, access=3, flip=0, latch=None, lo=0, start=0) for _ in range(3)]

    def divisor(self, n=0):
        d = self.ch[n]['div']
        return d if d else 65536

    def count(self, n, pit_now):
        c = self.ch[n]
        d = self.divisor(n)
        e = (pit_now - c['start']) % d
        if c['mode'] == 3:
            return (d - 2 * (e % max(1, d // 2))) & 0xFFFF
        return (d - e) & 0xFFFF

    def out(self, port, val, pit_now):
        """Returns True when channel 0 got a new divisor (the machine restarts its period)."""
        if port == 0x43:
            n = val >> 6
            if n == 3:
                return False                 # read-back (8254) not used by the games
            c = self.ch[n]
            acc = (val >> 4) & 3
            if acc == 0:
                c['latch'] = [self.count(n, pit_now)]
                c['latch_flip'] = 0
                return False
            c['access'] = acc
            c['mode'] = (val >> 1) & 7
            if c['mode'] > 5:
                c['mode'] -= 4
            c['flip'] = 0
            return False
        n = port - 0x40
        c = self.ch[n]
        acc = c['access']
        if acc == 1:
            c['div'] = val
        elif acc == 2:
            c['div'] = val << 8
        else:
            if c['flip'] == 0:
                c['lo'] = val
                c['flip'] = 1
                return False
            c['div'] = c['lo'] | (val << 8)
            c['flip'] = 0
        c['start'] = pit_now
        return n == 0

    def inp(self, port, pit_now):
        n = port - 0x40
        c = self.ch[n]
        if c.get('latch') is not None:
            v = c['latch'][0]
            if c['latch_flip'] == 0 and c['access'] == 3:
                c['latch_flip'] = 1
                return v & 0xFF
            c['latch'] = None
            return (v >> 8) if c['access'] != 1 else v & 0xFF
        v = self.count(n, pit_now)
        if c['access'] == 1:
            return v & 0xFF
        if c['access'] == 2:
            return v >> 8
        c['flip'] ^= 1
        return v & 0xFF if c['flip'] else v >> 8


class Kbd:
    """8042 keyboard controller: a queue of set-1 scan codes fed by the replay, one byte per IRQ1."""

    def __init__(self):
        self.queue = []
        self.data = 0
        self.full = False            # output buffer full (port 64h bit 0)
        self.read_since_load = True
        self.port61 = 0x00
        self.refresh = 0

    def push(self, codes):
        self.queue.extend(codes)

    def feed(self):
        """Load the next byte when the previous one was read. True when IRQ1 should be raised."""
        if self.queue and self.read_since_load:
            self.data = self.queue.pop(0)
            self.full = True
            self.read_since_load = False
            return True
        return False

    def inp(self, port):
        if port == 0x60:
            self.full = False
            self.read_since_load = True
            return self.data
        if port == 0x64:
            return 0x14 | (1 if self.full else 0)
        if port == 0x61:
            self.refresh ^= 0x10             # DRAM refresh toggle, used by some delay loops
            return (self.port61 & 0xEF) | self.refresh
        return 0xFF

    def out(self, port, val):
        if port == 0x61:
            self.port61 = val


# Default 256-colour VGA BIOS palette (6-bit DAC values), as loaded by INT 10h mode 13h.
def _vga_default_palette():
    pal = [(0, 0, 0), (0, 0, 42), (0, 42, 0), (0, 42, 42), (42, 0, 0), (42, 0, 42), (42, 21, 0), (42, 42, 42),
           (21, 21, 21), (21, 21, 63), (21, 63, 21), (21, 63, 63), (63, 21, 21), (63, 21, 63), (63, 63, 21),
           (63, 63, 63)]
    pal += [(g, g, g) for g in (0, 5, 8, 11, 14, 17, 20, 24, 28, 32, 36, 40, 45, 50, 56, 63)]
    for levels in ((0, 16, 31, 47, 63), (31, 39, 47, 55, 63), (45, 49, 54, 58, 63),
                   (0, 7, 14, 21, 28), (14, 17, 21, 24, 28), (20, 22, 24, 26, 28),
                   (0, 4, 8, 12, 16), (8, 10, 12, 14, 16), (11, 12, 13, 15, 16)):
        lo, hi = levels[0], levels[4]
        up, down = list(levels), list(reversed(levels))
        seq = []
        # blue -> magenta -> red -> yellow -> green -> cyan -> (back to blue), 4 steps per edge
        for i in range(4):
            seq.append((up[i], lo, hi))
        for i in range(4):
            seq.append((hi, lo, down[i]))
        for i in range(4):
            seq.append((hi, up[i], lo))
        for i in range(4):
            seq.append((down[i], hi, lo))
        for i in range(4):
            seq.append((lo, hi, up[i]))
        for i in range(4):
            seq.append((lo, down[i], hi))
        pal += seq
    pal += [(0, 0, 0)] * 8
    assert len(pal) == 256
    return bytes(c for rgb in pal for c in rgb)


VGA_DEFAULT_DAC = _vga_default_palette()
EGA_TEXT_DAC = VGA_DEFAULT_DAC[:48]


class Vga:
    """Ports 3C0h-3DAh, the registers and the DAC. Memory (A000h, B800h) is plain RAM in the machine while the
    sequencer is in chain-4 mode (mode 13h and the BIOS modes). Unchained ("mode X", sequencer register 4 bit 3
    clear) the 64 KB at A000h are the four planes of this object: the machine maps them as MMIO to mem_read and
    mem_write (on_chain tells it when the mode changes), with the map mask (sequencer 2), the read map select (GC 4),
    the latches, write modes 0-3 with set/reset, the data rotate and function and the bit mask (GC 0, 1, 3, 5, 8),
    and read modes 0 and 1 (color compare GC 2, 7). In chain-4 mode byte o of A000h is plane o & 3 at offset
    o & ~3 (the layout a program finds when it unchains after mode 13h)."""

    def __init__(self):
        self.dac = bytearray(VGA_DEFAULT_DAC)
        self.dac_w = 0
        self.dac_r = 0
        self.dac_wsub = 0
        self.dac_rsub = 0
        self.pel_mask = 0xFF
        self.seq_idx = 0
        self.seq = bytearray(8)
        self.seq[4] = 0x0E           # chain-4, as after mode 13h
        self.gc_idx = 0
        self.gc = bytearray(16)
        self.crtc_idx = 0
        self.crtc = bytearray(32)
        self.attr_flip = 0
        self.attr_idx = 0
        self.attr = bytearray(32)
        self.misc = 0x63
        self.dac_dirty = True
        self.planar_warned = False
        self.display_toggle = 0
        self.planes = [bytearray(0x10000) for _ in range(4)]
        self.latch = [0, 0, 0, 0]
        self.on_chain = None             # callable(chained): the machine remaps A000h
        self.vga256 = False              # set by mode13(): the BIOS put the card in mode 13h (EGA modes keep RAM)
        self.mapped = False              # A000h is the planes (MMIO), see machine._vga_chain

    def out(self, port, val):
        if port == 0x3C8:
            self.dac_w = val
            self.dac_wsub = 0
        elif port == 0x3C9:
            self.dac[self.dac_w * 3 + self.dac_wsub] = val & 0x3F
            self.dac_dirty = True
            self.dac_wsub += 1
            if self.dac_wsub == 3:
                self.dac_wsub = 0
                self.dac_w = (self.dac_w + 1) & 0xFF
        elif port == 0x3C7:
            self.dac_r = val
            self.dac_rsub = 0
        elif port == 0x3C6:
            self.pel_mask = val
        elif port == 0x3C4:
            self.seq_idx = val & 7
        elif port == 0x3C5:
            was = self.seq[4] & 0x08
            self.seq[self.seq_idx] = val
            if self.seq_idx == 4 and (val & 0x08) != was and self.on_chain and self.vga256:
                self.on_chain(bool(val & 0x08))
        elif port == 0x3CE:
            self.gc_idx = val & 15
        elif port == 0x3CF:
            self.gc[self.gc_idx] = val
        elif port in (0x3D4, 0x3B4):
            self.crtc_idx = val & 31
        elif port in (0x3D5, 0x3B5):
            self.crtc[self.crtc_idx] = val
        elif port == 0x3C0:
            if self.attr_flip == 0:
                self.attr_idx = val & 31
            else:
                self.attr[self.attr_idx & 31] = val
            self.attr_flip ^= 1
        elif port == 0x3C2:
            self.misc = val

    MODE13_SEQ = bytes((0x03, 0x01, 0x0F, 0x00, 0x0E))
    MODE13_GC = bytes((0x00, 0x00, 0x00, 0x00, 0x00, 0x40, 0x05, 0x0F, 0xFF))
    MODE13_CRTC = bytes((0x5F, 0x4F, 0x50, 0x82, 0x54, 0x80, 0xBF, 0x1F, 0x00, 0x41, 0x00, 0x00, 0x00, 0x00, 0x00,
                         0x00, 0x9C, 0x8E, 0x8F, 0x28, 0x40, 0x96, 0xB9, 0xA3, 0xFF))
    MODE13_ATTR = bytes(range(16)) + bytes((0x41, 0x00, 0x0F, 0x00, 0x00))

    def mode13(self):
        """the registers as the BIOS sets mode 13h (chain-4; back from planar memory first)"""
        self.leave_planar()
        self.vga256 = True
        self.seq[:5] = self.MODE13_SEQ
        self.gc[:9] = self.MODE13_GC
        self.crtc[:25] = self.MODE13_CRTC
        self.attr[:21] = self.MODE13_ATTR
        self.misc = 0x63

    def leave_planar(self):
        """A000h back to RAM (as chain-4 memory) before a BIOS mode set"""
        if self.mapped and self.on_chain:
            self.seq[4] |= 0x08
            self.on_chain(True)
        self.vga256 = False

    def planar(self):
        """True while A000h is the planes: mode 13h unchained by the program ('mode X')."""
        return self.mapped

    # ---- planar memory (unchained) -------------------------------------------------------------------------
    def mem_read(self, o):
        p = self.planes
        self.latch = [p[0][o], p[1][o], p[2][o], p[3][o]]
        if self.gc[5] & 0x08:                         # read mode 1: color compare
            cc, care = self.gc[2], self.gc[7]
            r = 0xFF
            for i in range(4):
                if care >> i & 1:
                    want = 0xFF if cc >> i & 1 else 0
                    r &= ~(self.latch[i] ^ want) & 0xFF
            return r
        return self.latch[self.gc[4] & 3]

    def mem_write(self, o, v):
        gc = self.gc
        mode = gc[5] & 3
        mask = self.seq[2] & 0x0F
        if mode == 1:                                 # the latches as they are
            for i in range(4):
                if mask >> i & 1:
                    self.planes[i][o] = self.latch[i]
            return
        rot = gc[3] & 7
        if rot:
            v = ((v >> rot) | (v << (8 - rot))) & 0xFF
        func = gc[3] >> 3 & 3
        bitmask = gc[8]
        for i in range(4):
            if not mask >> i & 1:
                continue
            if mode == 0:
                d = (0xFF if gc[0] >> i & 1 else 0) if gc[1] >> i & 1 else v
                bm = bitmask
            elif mode == 2:
                d = 0xFF if v >> i & 1 else 0
                bm = bitmask
            else:                                     # mode 3: set/reset through the rotated value as the mask
                d = 0xFF if gc[0] >> i & 1 else 0
                bm = bitmask & v
            lt = self.latch[i]
            if func == 1:
                d &= lt
            elif func == 2:
                d |= lt
            elif func == 3:
                d ^= lt
            self.planes[i][o] = (d & bm) | (lt & ~bm & 0xFF)

    def chained_bytes(self):
        """the planes as chain-4 memory: byte o is plane o & 3 at o & ~3"""
        out = bytearray(0x10000)
        for i in range(4):
            out[i::4] = self.planes[i][0::4]
        return bytes(out)

    def load_chained(self, data):
        for i in range(4):
            self.planes[i][0::4] = data[i::4]

    def display(self):
        """(width, height, pixels) of the unchained screen: the CRTC's start address and line offset (byte mode),
        its displayed lines (vertical display end over the scan lines per row)"""
        c = self.crtc
        start = c[0x0C] << 8 | c[0x0D]
        pitch = c[0x13] * 2 * (2 if c[0x14] & 0x40 else 1)
        vde = c[0x12] | (c[0x07] & 0x02) << 7 | (c[0x07] & 0x40) << 3
        rows = (vde + 1) // ((c[0x09] & 0x1F) + 1) // (2 if c[0x09] & 0x80 else 1)
        width = pitch * 4
        out = bytearray(width * rows)
        p = self.planes
        for y in range(rows):
            base = (start + y * pitch) & 0xFFFF
            for i in range(4):
                line = p[i][base:base + pitch]
                if len(line) < pitch:
                    line = line + p[i][:pitch - len(line)]
                out[y * width + i:(y + 1) * width:4] = line
        return width, rows, bytes(out)

    def inp(self, port, retrace):
        if port == 0x3C9:
            v = self.dac[self.dac_r * 3 + self.dac_rsub]
            self.dac_rsub += 1
            if self.dac_rsub == 3:
                self.dac_rsub = 0
                self.dac_r = (self.dac_r + 1) & 0xFF
            return v
        if port == 0x3C8:
            return self.dac_w
        if port == 0x3C7:
            return 0
        if port == 0x3C6:
            return self.pel_mask
        if port == 0x3C5:
            return self.seq[self.seq_idx]
        if port == 0x3C4:
            return self.seq_idx
        if port == 0x3CF:
            return self.gc[self.gc_idx]
        if port in (0x3D5, 0x3B5):
            return self.crtc[self.crtc_idx]
        if port == 0x3CC:
            return self.misc
        if port in (0x3DA, 0x3BA):
            self.attr_flip = 0
            self.display_toggle ^= 1
            return (0x09 if retrace else self.display_toggle)
        return 0xFF


class Opl:
    """OPL2 at 388h/389h: register writes are logged per tick; timers report 'expired' as soon as they are started,
    which satisfies the AdLib detection sequence deterministically (docs/93-hle.md §3.6)."""

    def __init__(self):
        self.idx = 0
        self.regs = bytearray(256)
        self.status = 0
        self.tick_writes = bytearray()
        self.rolling = hashlib.sha1()
        self.total_writes = 0
        self.log = None               # optional list of (tick, reg, val)

    def out(self, port, val, tick):
        if port in (0x388, 0x220, 0x228):
            self.idx = val
            return
        reg = self.idx
        self.regs[reg] = val
        self.tick_writes += bytes((reg, val))
        self.total_writes += 1
        if self.log is not None:
            self.log.append((tick, reg, val))
        if reg == 4:
            if val & 0x80:
                self.status = 0
            else:
                st = 0
                if val & 1 and not val & 0x40:
                    st |= 0x40
                if val & 2 and not val & 0x20:
                    st |= 0x20
                if st:
                    st |= 0x80
                self.status |= st

    def inp(self, port):
        if port in (0x388, 0x220, 0x228):
            return self.status
        return 0xFF

    def end_tick(self):
        """Fold this tick's writes into the rolling hash. Returns the hex digest when there were writes."""
        if not self.tick_writes:
            return None
        self.rolling.update(bytes(self.tick_writes))
        self.tick_writes = bytearray()
        return self.rolling.hexdigest()


class Dma8:
    """8237 DMA controller, channels 0-3 (ports 00h-0Fh, page registers 87h/83h/81h/82h). Transfers are not
    performed byte by byte: the Sound Blaster model reads the programmed block and reports progress from time."""
    PAGE = {0x87: 0, 0x83: 1, 0x81: 2, 0x82: 3}

    def __init__(self):
        self.addr = [0] * 4
        self.count = [0] * 4
        self.page = [0] * 4
        self.mode = [0] * 4
        self.mask = 0x0F
        self.flip = False
        self.progress = {}          # channel -> callable() returning bytes already transferred

    def out(self, port, val):
        if port < 8:
            ch, which = port >> 1, port & 1
            reg = self.count if which else self.addr
            if self.flip:
                reg[ch] = (reg[ch] & 0x00FF) | (val << 8)
            else:
                reg[ch] = (reg[ch] & 0xFF00) | val
            self.flip = not self.flip
        elif port == 0x0A:
            self.mask = (self.mask | (1 << (val & 3))) if val & 4 else (self.mask & ~(1 << (val & 3)))
        elif port == 0x0B:
            self.mode[val & 3] = val
        elif port == 0x0C:
            self.flip = False
        elif port == 0x0D:
            self.mask, self.flip = 0x0F, False
        elif port == 0x0E:
            self.mask = 0
        elif port == 0x0F:
            self.mask = val & 0x0F
        elif port in self.PAGE:
            self.page[self.PAGE[port]] = val

    def inp(self, port):
        if port < 8:
            ch, which = port >> 1, port & 1
            done = self.progress.get(ch, lambda: 0)()
            length = self.count[ch] + 1
            if self.mode[ch] & 0x10:
                done %= length
            done = min(done, length)
            val = (self.count[ch] - done) & 0xFFFF if which else (self.addr[ch] + done) & 0xFFFF
            b = (val >> 8) if self.flip else (val & 0xFF)
            self.flip = not self.flip
            return b
        if port == 0x08:
            return 0
        if port in self.PAGE:
            return self.page[self.PAGE[port]]
        return 0xFF

    def block(self, ch):
        """(linear address, length) of the programmed block of channel ch."""
        return (self.page[ch] << 16) | self.addr[ch], self.count[ch] + 1


class Sb:
    """Sound Blaster 2.0 DSP at 220h (IRQ 7, DMA 1): reset, version, speaker, time constant, single-cycle and
    auto-init 8-bit DMA output, forced interrupt. A block 'plays' for its length at the programmed rate in virtual
    time, then raises the IRQ. `log` receives ('play', time, address, length, rate, SHA-1 of the samples)."""
    NARGS = {0x40: 1, 0x14: 2, 0x48: 2, 0x10: 1, 0xE0: 1, 0xE4: 1, 0x80: 2, 0x16: 2, 0x17: 2, 0x74: 2, 0x75: 2,
             0x76: 2, 0x77: 2}

    def __init__(self, dma, now, schedule, raise_irq, read_mem, ips, base=0x220, irq=7, channel=1):
        self.dma, self.now, self.schedule, self.raise_irq, self.read_mem = dma, now, schedule, raise_irq, read_mem
        self.ips, self.base, self.irq, self.channel = ips, base, irq, channel
        self.out_q = []             # bytes the program reads from base+0Ah
        self.cmd = None
        self.args = []
        self.rate = 11025
        self.block_len = 0x800
        self.speaker = False
        self.reset_state = 0
        self.test = 0
        self.playing = None         # (start time, bytes, auto-init)
        self.gen = 0
        self.log = []
        dma.progress[channel] = self.done

    def ports(self):
        return [self.base + k for k in (6, 0xA, 0xC, 0xE)]

    def done(self):
        if not self.playing:
            return 0
        return (self.now() - self.playing[0]) * self.rate // self.ips

    def out(self, port, val):
        off = port - self.base
        if off == 6:
            if val & 1:
                self.reset_state = 1
            elif self.reset_state:
                self.reset_state = 0
                self.out_q = [0xAA]
                self.cmd, self.args = None, []
                self._stop()
        elif off == 0xC:
            if self.cmd is None:
                self.cmd, self.args = val, []
            else:
                self.args.append(val)
            if len(self.args) >= self.NARGS.get(self.cmd, 0):
                cmd, args = self.cmd, self.args
                self.cmd, self.args = None, []
                self._command(cmd, args)

    def _command(self, cmd, a):
        if cmd == 0xE1:
            self.out_q += [2, 1]
        elif cmd == 0xD1:
            self.speaker = True
        elif cmd == 0xD3:
            self.speaker = False
        elif cmd == 0xD8:
            self.out_q.append(0xFF if self.speaker else 0)
        elif cmd == 0x40:
            self.rate = 1000000 // (256 - a[0])
        elif cmd == 0x48:
            self.block_len = (a[0] | (a[1] << 8)) + 1
        elif cmd == 0x14:
            self._start((a[0] | (a[1] << 8)) + 1, False)
        elif cmd in (0x1C, 0x90):
            self._start(self.block_len, True)
        elif cmd == 0x91:
            self._start(self.block_len, False)
        elif cmd == 0xD0:
            self._stop()
        elif cmd == 0xDA:
            if self.playing:
                self.playing = (self.playing[0], self.playing[1], False)
        elif cmd == 0xF2:
            self.gen += 1
            g = self.gen
            self.schedule(self.now() + 20, lambda: self._irq(g))
        elif cmd == 0xE0:
            self.out_q.append(a[0] ^ 0xFF)
        elif cmd == 0xE4:
            self.test = a[0]
        elif cmd == 0xE8:
            self.out_q.append(self.test)
        elif cmd == 0x20:
            self.out_q.append(0x80)
        elif cmd in (0x10, 0xD4, 0xD5, 0xD9):
            pass
        else:
            self.log.append(('unknown', self.now(), cmd, tuple(a)))

    def _start(self, length, auto):
        addr, dlen = self.dma.block(self.channel)
        data = self.read_mem(addr, min(length, dlen))
        self.log.append(('play', self.now(), addr, length, self.rate, hashlib.sha1(data).hexdigest()))
        self.gen += 1
        self.playing = (self.now(), length, auto)
        self._arm(self.gen, length)

    def _arm(self, g, length):
        self.schedule(self.now() + max(1, length * self.ips // self.rate), lambda: self._end(g))

    def _end(self, g):
        if g != self.gen or not self.playing:
            return
        start, length, auto = self.playing
        self._irq(g)
        if auto:
            self.playing = (self.now(), length, True)
            self._arm(g, length)
        else:
            self.playing = None

    def _irq(self, g):
        if g == self.gen:
            self.raise_irq(self.irq)

    def _stop(self):
        self.gen += 1
        self.playing = None

    def inp(self, port):
        off = port - self.base
        if off == 0xA:
            return self.out_q.pop(0) if self.out_q else 0xFF
        if off == 0xC:
            return 0x00                                  # ready for a command
        if off == 0xE:
            return 0x80 if self.out_q else 0x00          # reading it also acknowledges the 8-bit interrupt
        return 0xFF
