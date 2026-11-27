# SPDX-License-Identifier: GPL-2.0-or-later
"""BIOS HLE: data area, INT 10h video (text console + mode 13h), INT 9/16h keyboard, INT 1Ah clock,
INT 11h/12h/15h, INT 33h mouse driver (docs/93-hle.md §4)."""
import struct

import hw
from replay import _KEYS

BDA = 0x40
TEXT_SEG = 0xB800
VGA_SEG = 0xA000

# scan code -> (normal, shifted) ASCII for the BIOS INT 9 translation
ASCII = {}
for ch, (sc, shifted) in _KEYS.items():
    lo, hi = ASCII.get(sc, (0, 0))
    ASCII[sc] = (lo, ord(ch)) if shifted else (ord(ch), hi or (ord(ch.upper()) if ch.isalpha() else hi))
ASCII[0x1C] = (13, 13)
ASCII[0x0E] = (8, 8)
ASCII[0x01] = (27, 27)
ASCII[0x0F] = (9, 0)


class Bios:
    def __init__(self, m, clock_ticks, mouse_present=True):
        self.m = m
        self.mode = 3
        self.mouse = Mouse(m, mouse_present)
        self.shift = 0
        self.e0 = False
        m.ww(BDA, 0x10, 0x0026)              # equipment: 80x25 colour, mouse port, no floppy/FPU
        m.ww(BDA, 0x13, 640)
        m.write(BDA, 0x49, b'\x03')
        m.ww(BDA, 0x4A, 80)
        m.ww(BDA, 0x4C, 4096)
        m.ww(BDA, 0x63, 0x3D4)
        m.write(BDA, 0x84, b'\x18')          # rows - 1
        m.ww(BDA, 0x85, 16)                  # character height
        m.write(BDA, 0x87, b'\x60\x09\x11\x0b')
        m.write(BDA, 0x8A, b'\x08')          # display combination index
        m.ww(BDA, 0x1A, 0x1E)
        m.ww(BDA, 0x1C, 0x1E)
        m.ww(BDA, 0x80, 0x1E)
        m.ww(BDA, 0x82, 0x3E)
        m.write(BDA, 0x6C, struct.pack('<I', clock_ticks))
        self.clear_text()
        if not mouse_present:
            seg, off = m.stub(0x33)
            m.write(seg, off, b'\xcf')      # bare IRET: programs read this as 'no mouse driver'
        for n, h in ((0x09, self.int09), (0x10, self.int10), (0x11, self.int11), (0x12, self.int12),
                     (0x13, self.int13), (0x15, self.int15), (0x16, self.int16), (0x1A, self.int1a),
                     (0x29, self.int29), (0x33, self.mouse.int33), (0x14, self.ignore), (0x17, self.ignore)):
            m.handlers[n] = h

    def ignore(self, m):
        pass

    # ---- text console -----------------------------------------------------------------------------------
    def clear_text(self):
        self.m.write(TEXT_SEG, 0, b'\x20\x07' * 2000)
        self.set_cursor(0, 0)

    def cursor(self):
        col, row = self.m.read(BDA, 0x50, 2)
        return row, col

    def set_cursor(self, row, col):
        self.m.write(BDA, 0x50, bytes((col, row)))

    def scroll(self, top, left, bottom, right, lines, attr, up=True):
        m = self.m
        width = right - left + 1
        rows = list(range(top, bottom + 1))
        if lines == 0 or lines > len(rows):
            lines = len(rows)
        if not up:
            rows.reverse()
        for i, r in enumerate(rows):
            src = rows[i + lines] if i + lines < len(rows) else None
            data = m.read(TEXT_SEG, (src * 80 + left) * 2, width * 2) if src is not None else bytes((0x20, attr)) * width
            m.write(TEXT_SEG, (r * 80 + left) * 2, data)

    def tty(self, ch, attr=None):
        row, col = self.cursor()
        if ch == 13:
            col = 0
        elif ch == 10:
            row += 1
        elif ch == 8:
            col = max(0, col - 1)
        elif ch == 7:
            pass
        else:
            if self.mode in (2, 3, 7):
                cell = bytes((ch,)) if attr is None else bytes((ch, attr))
                self.m.write(TEXT_SEG, (row * 80 + col) * 2, cell)
            col += 1
            if col >= 80:
                col = 0
                row += 1
        if row >= 25:
            if self.mode in (2, 3, 7):
                self.scroll(0, 0, 24, 79, 1, 0x07)
            row = 24
        self.set_cursor(row, col)

    def write_text(self, data):
        for b in data:
            self.tty(b)

    # ---- INT 10h ---------------------------------------------------------------------------------------
    def set_mode(self, mode):
        m = self.m
        clear = not mode & 0x80
        mode &= 0x7F
        self.mode = mode
        m.write(BDA, 0x49, bytes((mode,)))
        m.vga.dac[:] = hw.VGA_DEFAULT_DAC
        m.vga.dac_dirty = True
        if mode == 0x13:
            m.vga.mode13()
            m.ww(BDA, 0x4A, 40)
            if clear:
                m.write(VGA_SEG, 0, bytes(0x10000))
        else:
            m.vga.leave_planar()
            m.ww(BDA, 0x4A, 80)
            if clear:
                self.clear_text()
        self.set_cursor(0, 0)
        m.log('video mode %02Xh' % mode)

    def int10(self, m):
        ah, al = m.r('ah'), m.r('al')
        m.counts['int10/%02X' % ah] += 1
        if ah == 0x00:
            self.set_mode(al)
        elif ah == 0x01:
            m.ww(BDA, 0x60, m.r('cx'))
        elif ah == 0x02:
            self.set_cursor(m.r('dh'), m.r('dl'))
        elif ah == 0x03:
            row, col = self.cursor()
            m.w('dx', (row << 8) | col)
            m.w('cx', m.rw(BDA, 0x60) or 0x0607)
        elif ah == 0x05:
            m.write(BDA, 0x62, bytes((al,)))
        elif ah in (0x06, 0x07):
            self.scroll(m.r('ch'), m.r('cl'), min(24, m.r('dh')), min(79, m.r('dl')), al, m.r('bh'), ah == 6)
        elif ah == 0x08:
            row, col = self.cursor()
            m.w('ax', m.rw(TEXT_SEG, (row * 80 + col) * 2))
        elif ah in (0x09, 0x0A):
            row, col = self.cursor()
            n = m.r('cx')
            if self.mode in (2, 3, 7):
                for i in range(min(n, 2000 - row * 80 - col)):
                    p = (row * 80 + col + i) * 2
                    m.write(TEXT_SEG, p, bytes((al, m.r('bl'))) if ah == 9 else bytes((al,)))
        elif ah == 0x0B:
            pass
        elif ah == 0x0E:
            self.tty(al)
        elif ah == 0x0F:
            m.w('ax', (m.rw(BDA, 0x4A) << 8) | self.mode)
            m.w('bh', m.read(BDA, 0x62, 1)[0])
        elif ah == 0x10:
            self.int10_dac(m, al)
        elif ah == 0x11:
            if al == 0x30:                   # font information: no ROM fonts in this BIOS
                m.w('es', 0xF000)
                m.w('bp', 0xC000)
                m.w('cx', 16)
                m.w('dl', 24)
        elif ah == 0x12:
            if m.r('bl') == 0x10:            # EGA information: colour, 256K
                m.w('bx', 0x0003)
                m.w('cx', 0x0009)
        elif ah == 0x1A:
            if al == 0:
                m.w('al', 0x1A)
                m.w('bx', 0x0008)            # VGA with colour analogue display
        else:
            m.unhandled['int10/%02X' % ah] += 1

    def int10_dac(self, m, al):
        dac = m.vga.dac
        if al == 0x10:
            i = m.r('bx') & 0xFF
            dac[i * 3:i * 3 + 3] = bytes((m.r('dh') & 63, m.r('ch') & 63, m.r('cl') & 63))
        elif al == 0x12:
            start, n = m.r('bx') & 0xFF, m.r('cx')
            n = min(n, 256 - start)
            dac[start * 3:(start + n) * 3] = bytes(b & 63 for b in m.read(m.r('es'), m.r('dx'), n * 3))
        elif al == 0x15:
            i = m.r('bx') & 0xFF
            m.w('dh', dac[i * 3])
            m.w('ch', dac[i * 3 + 1])
            m.w('cl', dac[i * 3 + 2])
        elif al == 0x17:
            start, n = m.r('bx') & 0xFF, m.r('cx')
            m.write(m.r('es'), m.r('dx'), dac[start * 3:(start + n) * 3])
        elif al in (0x00, 0x01, 0x02, 0x03, 0x07, 0x08, 0x09, 0x13, 0x1A, 0x1B):
            pass                              # attribute controller / paging: no effect in mode 13h hashes
        m.vga.dac_dirty = True

    def int11(self, m):
        m.w('ax', m.rw(BDA, 0x10))

    def int12(self, m):
        m.w('ax', m.rw(BDA, 0x13))

    def int13(self, m):
        m.counts['int13/%02X' % m.r('ah')] += 1
        m.w('ah', 0x01)
        m.cf(True)

    def int15(self, m):
        ah = m.r('ah')
        m.counts['int15/%02X' % ah] += 1
        if ah == 0x88:
            m.w('ax', 0)
            m.cf(False)
        else:
            m.w('ah', 0x86)
            m.cf(True)

    def int29(self, m):
        self.tty(m.r('al'))

    # ---- keyboard --------------------------------------------------------------------------------------
    def int09(self, m):
        """BIOS keyboard interrupt: translate the scan code in port 60h into the BDA buffer, then EOI."""
        sc = m.kbd.inp(0x60)
        m.counts['irq1-bios'] += 1
        if sc == 0xE0:
            self.e0 = True
        else:
            make, code = not sc & 0x80, sc & 0x7F
            bits = {0x2A: 0x02, 0x36: 0x01, 0x1D: 0x04, 0x38: 0x08}
            if code in bits:
                self.shift = (self.shift | bits[code]) if make else (self.shift & ~bits[code])
            elif make:
                lo, hi = ASCII.get(code, (0, 0))
                ch = 0 if self.e0 or code >= 0x3B else (hi if self.shift & 3 else lo)
                self.put_key((code << 8) | ch)
            self.e0 = False
            m.write(BDA, 0x17, bytes((self.shift & 0xFF,)))
        m.pic.eoi()

    def put_key(self, word):
        m = self.m
        head, tail = m.rw(BDA, 0x1A), m.rw(BDA, 0x1C)
        nxt = tail + 2 if tail + 2 < 0x3E else 0x1E
        if nxt != head:
            m.ww(BDA, tail, word)
            m.ww(BDA, 0x1C, nxt)

    def get_key(self, remove):
        m = self.m
        head, tail = m.rw(BDA, 0x1A), m.rw(BDA, 0x1C)
        if head == tail:
            return None
        word = m.rw(BDA, head)
        if remove:
            m.ww(BDA, 0x1A, head + 2 if head + 2 < 0x3E else 0x1E)
        return word

    def int16(self, m):
        ah = m.r('ah')
        m.counts['int16/%02X' % ah] += 1
        if ah in (0x00, 0x10):
            k = self.get_key(True)
            if k is None:
                m.retry_int()
            else:
                m.w('ax', k)
        elif ah in (0x01, 0x11):
            k = self.get_key(False)
            m.zf(k is None)
            if k is None:
                m.request_skip()
            else:
                m.w('ax', k)
        elif ah in (0x02, 0x12):
            m.w('al', self.shift)
        elif ah == 0x05:
            self.put_key(m.r('cx'))
            m.w('al', 0)

    # ---- clock -----------------------------------------------------------------------------------------
    def int1a(self, m):
        ah = m.r('ah')
        m.counts['int1A/%02X' % ah] += 1
        if ah == 0x00:
            t = struct.unpack('<I', m.read(BDA, 0x6C, 4))[0]
            m.w('cx', t >> 16)
            m.w('dx', t & 0xFFFF)
            m.w('al', m.read(BDA, 0x70, 1)[0])
            m.write(BDA, 0x70, b'\0')
        elif ah == 0x01:
            m.write(BDA, 0x6C, struct.pack('<HH', m.r('dx'), m.r('cx')))
        else:
            m.cf(True)


class Mouse:
    """INT 33h driver. Position is kept in the driver's virtual screen (640x200 in mode 13h); the replay gives
    mode-13h pixels (x is doubled)."""

    def __init__(self, m, present):
        self.m = m
        self.present = present
        self.sx, self.sy = 2, 1           # driver units per mode-13h pixel (AESOP sets an 8x range: 8, 8)
        self.reset()

    def reset(self):
        self.x, self.y, self.buttons = 320, 100, 0
        self.xmin, self.xmax, self.ymin, self.ymax = 0, 639, 0, 199
        self.visible = -1
        self.handler = None
        self.mask = 0
        self.mx = self.my = 0
        self.press = [[0, 0, 0], [0, 0, 0]]      # per button: count, x, y
        self.release = [[0, 0, 0], [0, 0, 0]]

    def event(self, x, y, buttons):
        """Replay input: absolute position in mode-13h pixels."""
        if not self.present:
            return
        nx = max(self.xmin, min(self.xmax, x * self.sx))
        ny = max(self.ymin, min(self.ymax, y * self.sy))
        cond = 0
        if (nx, ny) != (self.x, self.y):
            cond |= 1
            self.mx += (nx - self.x) * 8 // 8
            self.my += (ny - self.y) * 16 // 8
        for b in (0, 1):
            was, now = self.buttons >> b & 1, buttons >> b & 1
            if now and not was:
                cond |= 2 << (2 * b)
                self.press[b] = [self.press[b][0] + 1, nx, ny]
            elif was and not now:
                cond |= 4 << (2 * b)
                self.release[b] = [self.release[b][0] + 1, nx, ny]
        self.x, self.y, self.buttons = nx, ny, buttons
        if cond & self.mask and self.handler:
            self.m.queue_callback(self.handler, dict(ax=cond & self.mask, bx=self.buttons, cx=self.x, dx=self.y,
                                                     si=self.mx & 0xFFFF, di=self.my & 0xFFFF))

    def int33(self, m):
        ax = m.r('ax')
        m.counts['int33/%04X' % ax] += 1
        if not self.present:
            if ax == 0:
                m.w('ax', 0)
            return
        if ax in (0x00, 0x21):
            self.reset()
            m.w('ax', 0xFFFF)
            m.w('bx', 2)
        elif ax == 0x01:
            self.visible = min(0, self.visible + 1)
        elif ax == 0x02:
            self.visible -= 1
        elif ax == 0x03:
            m.w('bx', self.buttons)
            m.w('cx', self.x)
            m.w('dx', self.y)
        elif ax == 0x04:
            self.x = max(self.xmin, min(self.xmax, m.r('cx')))
            self.y = max(self.ymin, min(self.ymax, m.r('dx')))
        elif ax in (0x05, 0x06):
            b = min(1, m.r('bx'))
            rec = self.press if ax == 5 else self.release
            m.w('ax', self.buttons)
            m.w('bx', rec[b][0])
            m.w('cx', rec[b][1])
            m.w('dx', rec[b][2])
            rec[b][0] = 0
        elif ax == 0x07:
            self.xmin, self.xmax = sorted((m.r('cx'), m.r('dx')))
        elif ax == 0x08:
            self.ymin, self.ymax = sorted((m.r('cx'), m.r('dx')))
        elif ax == 0x0B:
            m.w('cx', self.mx & 0xFFFF)
            m.w('dx', self.my & 0xFFFF)
            self.mx = self.my = 0
        elif ax == 0x0C:
            self.mask = m.r('cx')
            self.handler = (m.r('es'), m.r('dx')) if self.mask else None
        elif ax == 0x14:
            old = self.handler or (0, 0)
            self.mask, nm = m.r('cx'), self.mask
            self.handler = (m.r('es'), m.r('dx'))
            m.w('cx', nm)
            m.w('es', old[0])
            m.w('dx', old[1])
        elif ax == 0x24:
            m.w('bx', 0x0626)
            m.w('cx', 0x0400)
        elif ax in (0x0A, 0x0F, 0x10, 0x13, 0x1A, 0x1D):
            pass
        else:
            m.unhandled['int33/%04X' % ax] += 1
