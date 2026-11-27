# SPDX-License-Identifier: GPL-3.0-or-later
"""Differential test of src/aesop/vfx.c against the VFX code linked into the user's INTERP.EXE (docs/99-phase5.md
WP6): the original functions run under Unicorn (flat 32-bit, no DOS needed: they only touch memory), vfx.c runs
from a DLL through ctypes; both get the same random windows, panes, positions and the shapes and fonts of the
user's EYE.RES, and must leave the same pixels and return the same values.

    python tools/aesop/vfxtest.py [FUNCTION ...] [--n N] [--seed S]
"""
import ctypes, os, random, struct, sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, os.path.join(ROOT, 'tools', 'oracle'))
sys.path.insert(0, os.path.join(ROOT, 'tools', 'port'))
sys.path.insert(0, os.path.join(ROOT, 'docs', 'data'))
import native  # noqa: E402

from unicorn import Uc, UC_ARCH_X86, UC_MODE_32, UcError  # noqa: E402
from unicorn.x86_const import UC_X86_REG_ESP, UC_X86_REG_EAX, UC_X86_REG_EIP  # noqa: E402

GAME = os.path.join(ROOT, 'build', 'work', 'eob3-gog')
BASES = (0x200000, 0x220000)
STACK = 0x0F00000
RET = 0x0001000                       # a HLT the called function returns to
DATA = 0x1000000
DLL = os.path.join(ROOT, 'build', 'aesop', 'vfxtest.dll')
EXPORTS = ['vfx_pixel_write', 'vfx_pixel_read', 'vfx_rectangle_hash', 'vfx_pane_wipe', 'vfx_pane_copy',
           'vfx_shape_draw', 'vfx_shape_bounds', 'vfx_shape_resolution', 'vfx_shape_minxy', 'vfx_pane_scroll',
           'vfx_line_draw', 'vfx_shape_transform', 'vfx_shape_lookaside', 'vfx_shape_visible_rectangle',
           'vfx_character_width', 'vfx_character_draw', 'vfx_color_scan', 'vfx_shape_translate_draw',
           'vfx_pixel_fade', 'vfx_window_fade']
DRIVER = {'wait_vblank': 0x221b74, 'dac_read': 0x221b80, 'dac_write': 0x221b84}   # VFX's driver function pointers
STUBS = {'wait_vblank': 0x2000, 'dac_read': 0x2004, 'dac_write': 0x2008}


class Original:
    def __init__(self):
        import le32
        from aesop_trace import load_symbols
        self.uc = Uc(UC_ARCH_X86, UC_MODE_32)
        self.uc.mem_map(0, 0x4000000)
        le = le32.LE(open(os.path.join(GAME, 'INTERP.EXE'), 'rb').read(), 'INTERP.EXE')
        le.load(lambda a, b: self.uc.mem_write(a, bytes(b)), list(BASES), 0, 0)
        self.uc.mem_write(RET, b'\xf4')
        # protected mode with flat 32-bit code and data descriptors (as tools/oracle/le32.py), so that the
        # library's PUSH ES / PUSH DS / POP ES and the stack work on 32-bit selectors
        from unicorn import x86_const as X
        self.uc.mem_write(le32.GDT_BASE + le32.SEL_CODE, le32.descriptor(0, 0xFFFFFFFF, le32.ACC_CODE))
        self.uc.mem_write(le32.GDT_BASE + le32.SEL_DATA, le32.descriptor(0, 0xFFFFFFFF, le32.ACC_DATA))
        self.uc.reg_write(X.UC_X86_REG_GDTR, (0, le32.GDT_BASE, le32.GDT_SLOTS * 8 - 1, 0))
        self.uc.reg_write(X.UC_X86_REG_CR0, self.uc.reg_read(X.UC_X86_REG_CR0) | 1)
        for r in (X.UC_X86_REG_SS, X.UC_X86_REG_DS, X.UC_X86_REG_ES, X.UC_X86_REG_FS, X.UC_X86_REG_GS):
            self.uc.reg_write(r, le32.SEL_DATA)
        self.uc.reg_write(X.UC_X86_REG_CS, le32.SEL_CODE)
        self.sym = load_symbols(BASES)[1]
        self.top = DATA
        self.dac = bytearray(768)
        self.frames = []                 # what the driver saw at each wait_vblank
        self.watch = None                # (address, size) of a buffer to log at each wait_vblank
        from unicorn import UC_HOOK_CODE
        for name, stub in STUBS.items():
            self.uc.mem_write(DRIVER[name], struct.pack('<I', stub))
            self.uc.mem_write(stub, b'\xc3')
            self.uc.hook_add(UC_HOOK_CODE, self._driver, name, stub, stub)

    def _driver(self, uc, address, size, name):
        sp = uc.reg_read(UC_X86_REG_ESP)
        a = struct.unpack('<3I', bytes(uc.mem_read(sp, 12)))
        if name == 'dac_read':
            uc.mem_write(a[2], bytes(self.dac[3 * a[1]:3 * a[1] + 3]))
        elif name == 'dac_write':
            self.dac[3 * a[1]:3 * a[1] + 3] = bytes(uc.mem_read(a[2], 3))
        else:
            self.frames.append(bytes(self.dac) + (self.read(*self.watch) if self.watch else b''))

    def alloc(self, data):
        a = self.top
        data = bytes(data)
        self.uc.mem_write(a, data)
        self.top = (a + len(data) + 15) & ~15
        return a

    def reset(self):
        self.top = DATA

    def call(self, name, *args):
        sp = STACK - 4 * (len(args) + 1)
        self.uc.mem_write(sp, struct.pack('<%dI' % (len(args) + 1), RET, *[a & 0xFFFFFFFF for a in args]))
        self.uc.reg_write(UC_X86_REG_ESP, sp)
        self.uc.emu_start(self.sym[name] if isinstance(name, str) else name, RET, count=50_000_000)
        if self.uc.reg_read(UC_X86_REG_EIP) != RET:
            raise RuntimeError('%s did not return' % name)
        return struct.unpack('<i', struct.pack('<I', self.uc.reg_read(UC_X86_REG_EAX)))[0]

    def read(self, a, n):
        return bytes(self.uc.mem_read(a, n))


def build_dll():
    src = os.path.join(ROOT, 'src', 'aesop', 'vfx.c')
    if os.path.exists(DLL) and os.path.getmtime(DLL) >= max(os.path.getmtime(src), os.path.getmtime(
            os.path.join(ROOT, 'src', 'aesop', 'vfx.h'))):
        return DLL
    os.makedirs(os.path.dirname(DLL), exist_ok=True)
    flags = ['-shared', '-O2', '-g'] + ['-Wl,/EXPORT:' + e for e in EXPORTS] + [
        '-Xlinker', '/EXPORT:vfx_driver,DATA'] if os.name == 'nt' else ['-shared',
                                                                                                     '-fPIC']
    native.compile_exe([src], DLL, flags)
    return DLL


class VDriver(ctypes.Structure):
    _fields_ = [('dac_read', ctypes.CFUNCTYPE(None, ctypes.c_int32, ctypes.POINTER(ctypes.c_uint8))),
                ('dac_write', ctypes.CFUNCTYPE(None, ctypes.c_int32, ctypes.POINTER(ctypes.c_uint8))),
                ('wait_vblank', ctypes.CFUNCTYPE(None))]


class Native:
    def __init__(self):
        self.dll = ctypes.CDLL(build_dll())
        for e in EXPORTS:
            getattr(self.dll, e).restype = ctypes.c_int32
        self.keep = []
        self.dac = bytearray(768)
        self.frames = []
        self.watch = None                # (ctypes buffer, size)

        def dac_read(c, rgb):
            for i in range(3):
                rgb[i] = self.dac[3 * c + i]

        def dac_write(c, rgb):
            self.dac[3 * c:3 * c + 3] = bytes(rgb[i] for i in range(3))

        def vblank():
            self.frames.append(bytes(self.dac) + (bytes(self.watch[0].raw[:self.watch[1]]) if self.watch else b''))

        drv = VDriver.in_dll(self.dll, 'vfx_driver')
        self.cbs = (VDriver._fields_[0][1](dac_read), VDriver._fields_[1][1](dac_write), VDriver._fields_[2][1](vblank))
        drv.dac_read, drv.dac_write, drv.wait_vblank = self.cbs

    def buf(self, data):
        b = ctypes.create_string_buffer(bytes(data), len(data))
        self.keep.append(b)
        return b

    def call(self, name, *args):
        return getattr(self.dll, name)(*args)


def resources():
    import eob3_res_parse as rp
    r = rp.ResFile(os.path.join(GAME, 'EYE.RES'))
    shapes, fonts = [], []
    idx = os.path.join(ROOT, 'docs', 'data', 'eob3_eye_res_index.tsv')
    for line in open(idx, encoding='utf-8'):
        f = line.rstrip('\n').split('\t')
        if len(f) > 3 and f[2] == 'file/bitmap':
            shapes.append(r.raw(int(f[0])))
        elif len(f) > 3 and f[2] == 'file/font':
            fonts.append(r.raw(int(f[0])))
    return shapes, fonts


class World:
    """One random window and pane in both worlds."""

    def __init__(self, o, n, rng, w=None, h=None, origin=None):
        self.o, self.n = o, n
        self.w = w or rng.choice([1, 7, 64, 175, 320])
        self.h = h or rng.choice([1, 9, 50, 120, 200])
        self.pix = bytes(rng.randrange(256) for _ in range(self.w * self.h)) if rng.random() < 0.3 else \
            bytes([rng.randrange(256)]) * (self.w * self.h)
        wx, wy = origin or rng.choice([(0, 0), (10, 20), (-5, 3)])
        self.win = (wx, wy, wx + self.w - 1, wy + self.h - 1)
        px0, py0 = rng.randrange(-20, self.w + 5), rng.randrange(-20, self.h + 5)
        self.pane = (px0, py0, px0 + rng.randrange(-3, self.w + 30), py0 + rng.randrange(-3, self.h + 30))
        self.ob = o.alloc(self.pix)
        self.owin = o.alloc(struct.pack('<I4i', self.ob, *self.win))
        self.opane = o.alloc(struct.pack('<I4i', self.owin, *self.pane))
        self.nb = n.buf(self.pix)
        self.nwin = n.buf(struct.pack('<Q4i', ctypes.addressof(self.nb), *self.win) if ctypes.sizeof(
            ctypes.c_void_p) == 8 else struct.pack('<I4i', ctypes.addressof(self.nb), *self.win))
        self.npane = n.buf(struct.pack('<Q4i', ctypes.addressof(self.nwin), *self.pane) + b'\0' * 4)

    def same(self):
        return self.o.read(self.ob, len(self.pix)) == bytes(self.nb.raw[:len(self.pix)])

    def diff(self):
        a, b = self.o.read(self.ob, len(self.pix)), bytes(self.nb.raw[:len(self.pix)])
        d = [i for i in range(len(a)) if a[i] != b[i]]
        return '%d pixels differ, first at (%d,%d): original %d, native %d' % (
            len(d), d[0] % self.w, d[0] // self.w, a[d[0]], b[d[0]]) if d else 'same'


def t_shape_draw(o, n, rng, res):
    shapes = res[0]
    w = World(o, n, rng)
    data = rng.choice(shapes)
    count = struct.unpack_from('<I', data, 4)[0]
    k = rng.randrange(count)
    sa, sb = o.alloc(data), n.buf(data)
    x, y = rng.randrange(-60, w.w + 20), rng.randrange(-60, w.h + 20)
    ro = o.call('VFX_shape_draw', w.opane, sa, k, x, y)
    rn = n.call('vfx_shape_draw', w.npane, sb, k, x, y)
    return w, ro, rn, 'shape %d at %d,%d' % (k, x, y)


def t_pane_wipe(o, n, rng, res):
    w = World(o, n, rng)
    c = rng.randrange(256)
    return w, o.call('VFX_pane_wipe', w.opane, c), n.call('vfx_pane_wipe', w.npane, c), 'color %d' % c


def t_rectangle_hash(o, n, rng, res):
    w = World(o, n, rng)
    a = [rng.randrange(-10, w.w + 10), rng.randrange(-10, w.h + 10)]
    b = [a[0] + rng.randrange(-2, 40), a[1] + rng.randrange(-2, 40)]
    return (w, o.call('VFX_rectangle_hash', w.opane, *a, *b, 7), n.call('vfx_rectangle_hash', w.npane, *a, *b, 7),
            'rect %s %s' % (a, b))


def t_pixel(o, n, rng, res):
    w = World(o, n, rng)
    x, y = rng.randrange(-5, w.w + 5), rng.randrange(-5, w.h + 5)
    if rng.random() < 0.5:
        return w, o.call('VFX_pixel_write', w.opane, x, y, 9), n.call('vfx_pixel_write', w.npane, x, y, 9), 'w'
    return w, o.call('VFX_pixel_read', w.opane, x, y), n.call('vfx_pixel_read', w.npane, x, y), 'r'


def t_pane_copy(o, n, rng, res):
    w = World(o, n, rng, 320, 200)
    # a second pane into the same window, or the first pane itself (overlapping copies)
    p2 = (rng.randrange(-10, 300), rng.randrange(-10, 190))
    p2 = p2 + (p2[0] + rng.randrange(0, 120), p2[1] + rng.randrange(0, 80))
    op2 = o.alloc(struct.pack('<I4i', w.owin, *p2))
    np2 = n.buf(struct.pack('<Q4i', ctypes.addressof(w.nwin), *p2) + b'\0' * 4)
    sx, sy, dx, dy = (rng.randrange(-20, 20) for _ in range(4))
    fill = rng.choice([-1, -1, 0x100, 5])
    if rng.random() < 0.5:
        ro = o.call('VFX_pane_copy', w.opane, sx, sy, op2, dx, dy, fill)
        rn = n.call('vfx_pane_copy', w.npane, sx, sy, np2, dx, dy, fill)
    else:
        ro = o.call('VFX_pane_copy', op2, sx, sy, w.opane, dx, dy, fill)
        rn = n.call('vfx_pane_copy', np2, sx, sy, w.npane, dx, dy, fill)
    return w, ro, rn, 'pane2 %s s %d,%d d %d,%d fill %d' % (p2, sx, sy, dx, dy, fill)


def t_character(o, n, rng, res):
    w = World(o, n, rng, origin=(0, 0))       # clips in window coordinates, like the transform
    font = rng.choice(res[1])
    count = struct.unpack_from('<I', font, 4)[0]
    ch = rng.randrange(count)
    fa, fb = o.alloc(font), n.buf(font)
    x, y = rng.randrange(-15, w.w + 5), rng.randrange(-15, w.h + 5)
    if rng.random() < 0.5:
        look = bytes(rng.choice([255, rng.randrange(256)]) for _ in range(256))
        la, lb = o.alloc(look), n.buf(look)
    else:
        la, lb = 0, None
    if rng.random() < 0.2:
        return w, o.call('VFX_character_width', fa, ch), n.call('vfx_character_width', fb, ch), 'width %d' % ch
    ro = o.call('VFX_character_draw', w.opane, x, y, fa, ch, la)
    rn = n.call('vfx_character_draw', w.npane, x, y, fb, ch, lb)
    return w, ro, rn, 'char %d at %d,%d%s' % (ch, x, y, ' lookaside' if la else '')


def t_pane_scroll(o, n, rng, res):
    w = World(o, n, rng)
    dx, dy = rng.randrange(-30, 30), rng.randrange(-30, 30)
    if rng.random() < 0.3:
        dx, dy = rng.randrange(-400, 400), rng.randrange(-250, 250)
    if rng.random() < 0.5:
        bg = rng.randrange(-2, 300)
        ro = o.call('VFX_pane_scroll', w.opane, dx, dy, 0, bg)
        rn = n.call('vfx_pane_scroll', w.npane, dx, dy, 0, bg, None)
        return w, ro, rn, 'scroll %d,%d bg %d' % (dx, dy, bg)
    size = max(0, (w.pane[2] + 1 - w.pane[0]) * (w.pane[3] + 1 - w.pane[1]))
    if rng.random() < 0.1:
        return w, o.call('VFX_pane_scroll', w.opane, dx, dy, 1, 0), n.call(
            'vfx_pane_scroll', w.npane, dx, dy, 1, 0, None), 'wrap size'
    ro = o.call('VFX_pane_scroll', w.opane, dx, dy, 1, o.alloc(bytes(size)))
    rn = n.call('vfx_pane_scroll', w.npane, dx, dy, 1, 0, n.buf(bytes(size)) if size else None)
    return w, ro, rn, 'wrap %d,%d' % (dx, dy)


def t_line(o, n, rng, res):
    w = World(o, n, rng)
    span = rng.choice([10, 60, 400, 5000])
    pts = [rng.randrange(-span, w.w + span), rng.randrange(-span, w.h + span),
           rng.randrange(-span, w.w + span), rng.randrange(-span, w.h + span)]
    r = rng.random()
    if r < 0.2:
        pts[2] = pts[0]
    elif r < 0.4:
        pts[3] = pts[1]
    elif r < 0.5:
        d = rng.randrange(-200, 200)
        pts[2], pts[3] = pts[0] + d, pts[1] + rng.choice([d, -d])
    if rng.random() < 0.7:
        mode = 0
        po = pn = rng.randrange(256)
    else:
        table = bytes(rng.randrange(256) for _ in range(256))
        mode, po, tb = 1, o.alloc(table), n.buf(table)
        pn = ctypes.addressof(tb)
    try:
        ro = o.call('VFX_line_draw', w.opane, *pts, mode, po)
    except UcError:
        return None                      # the original faults (a divide overflow in its clipper) on this one
    rn = n.call('vfx_line_draw', w.npane, *pts, mode, ctypes.c_ssize_t(pn))
    if (pts[0] == pts[2] or pts[1] == pts[3]) and ro not in (-1, -2, 2):
        ro = rn                          # stack garbage in the original
    return w, ro, rn, 'line %s mode %d' % (pts, mode)


TRANSLATE_DRAW = 0x20f84b          # VFX's shape draw through the lookaside table (no public name)
MARGIN = 0x10000                   # around transform buffers: the mapper may read a little outside


def t_translate(o, n, rng, res):
    w = World(o, n, rng)
    data = rng.choice(res[0])
    k = rng.randrange(struct.unpack_from('<I', data, 4)[0])
    table = bytes(rng.randrange(256) for _ in range(256))
    o.call('VFX_shape_lookaside', o.alloc(table))
    n.call('vfx_shape_lookaside', n.buf(table))
    sa, sb = o.alloc(data), n.buf(data)
    x, y = rng.randrange(-60, w.w + 20), rng.randrange(-60, w.h + 20)
    return (w, o.call(TRANSLATE_DRAW, w.opane, sa, k, x, y), n.call('vfx_shape_translate_draw', w.npane, sb, k, x, y),
            'shape %d at %d,%d' % (k, x, y))


def t_transform(o, n, rng, res):
    w = World(o, n, rng, *rng.choice([(None, None), (320, 200)]), origin=(0, 0))   # the transform clips in
    # window coordinates, so windows not at 0,0 make the original write outside the buffer
    data = rng.choice(res[0])
    k = rng.randrange(struct.unpack_from('<I', data, 4)[0])
    r = struct.unpack_from('<I', data, struct.unpack_from('<I', data, 8 + 8 * k)[0])[0]
    size = (r >> 16) * (r & 0xFFFF)
    flags = rng.choice([0, 0, 1])
    if flags:
        table = bytes(rng.randrange(256) for _ in range(256))
        o.call('VFX_shape_lookaside', o.alloc(table))
        n.call('vfx_shape_lookaside', n.buf(table))
    sa, sb = o.alloc(data), n.buf(data)
    fill = bytes([0x5A]) * (size + 2 * MARGIN)
    oa = o.alloc(fill) + MARGIN
    nb = n.buf(fill)
    nbp = ctypes.cast(ctypes.addressof(nb) + MARGIN, ctypes.c_void_p)
    rot = 0 if rng.random() < 0.7 else rng.randrange(-4000, 8000)
    def scale():
        return rng.choice([0x10000, -0x10000, rng.randrange(0x2000, 0x30000), -rng.randrange(0x2000, 0x30000),
                           rng.randrange(0x100, 0x800)])
    xs, ys = scale(), scale()
    if rng.random() < 0.1:
        xs = ys = 0x10000
    x, y = rng.randrange(-60, w.w + 20), rng.randrange(-60, w.h + 20)
    ro = o.call('VFX_shape_transform', w.opane, sa, k, x, y, oa, rot, xs, ys, flags)
    rn = n.call('vfx_shape_transform', w.npane, sb, k, x, y, nbp, rot, xs, ys, flags)
    if xs != 0x10000 or ys != 0x10000 or rot:
        ro = rn                          # register garbage in the original
    return w, ro, rn, 'shape %d (%dx%d) at %d,%d rot %d scale %x,%x flags %d' % (
        k, r >> 16, r & 0xFFFF, x, y, rot, xs & 0xFFFFFFFF, ys & 0xFFFFFFFF, flags)


def t_visible(o, n, rng, res):
    w = World(o, n, rng, 1, 1)
    data = rng.choice(res[0])
    k = rng.randrange(struct.unpack_from('<I', data, 4)[0])
    sa, sb = o.alloc(data), n.buf(data)
    x, y, m = rng.randrange(-300, 300), rng.randrange(-300, 300), rng.randrange(4)
    ra, rb = o.alloc(bytes(16)), n.buf(bytes(16))
    o.call('VFX_shape_visible_rectangle', sa, k, x, y, m, ra)
    n.call('vfx_shape_visible_rectangle', sb, k, x, y, m, rb)
    info = [(o.call('VFX' + f[3:], sa, k) & 0xFFFFFFFF,
             n.call(f, sb, k) & 0xFFFFFFFF) for f in ('vfx_shape_bounds', 'vfx_shape_resolution', 'vfx_shape_minxy')]
    a, b = struct.unpack('<4i', o.read(ra, 16)), struct.unpack('<4i', rb.raw)
    same = a == b and all(p == q for p, q in info)
    return w, 0 if same else 1, 0, 'shape %d at %d,%d mirror %d: %s / %s, info %s' % (k, x, y, m, a, b, info)


def t_color_scan(o, n, rng, res):
    w = World(o, n, rng, origin=(0, 0))
    if w.pane[0] < 0 or w.pane[1] < 0 or w.pane[2] >= w.w or w.pane[3] >= w.h or w.pane[2] < w.pane[0] or \
            w.pane[3] < w.pane[1]:
        return None                      # unclipped: only panes inside the window are meaningful
    ra, rb = o.alloc(bytes(1024)), n.buf(bytes(1024))
    ro = o.call('VFX_color_scan', w.opane, ra)
    rn = n.call('vfx_color_scan', w.npane, rb)
    same = o.read(ra, 1024) == rb.raw
    return w, ro, rn if same else rn + 1000, 'colors'


def t_pixel_fade(o, n, rng, res):
    w = World(o, n, rng, rng.choice([7, 64, 320]), rng.choice([9, 50, 200]), origin=(0, 0))
    # a source pane over its own random buffer, the destination pane inside the World's window
    sw, sh = rng.randrange(1, w.w + 1), rng.randrange(1, w.h + 1)
    pix = bytes(rng.randrange(256) for _ in range(sw * sh))
    oa = o.alloc(pix)
    ow = o.alloc(struct.pack('<I4i', oa, 0, 0, sw - 1, sh - 1))
    op = o.alloc(struct.pack('<I4i', ow, 0, 0, sw - 1, sh - 1))
    nb = n.buf(pix)
    nw = n.buf(struct.pack('<Q4i', ctypes.addressof(nb), 0, 0, sw - 1, sh - 1))
    np_ = n.buf(struct.pack('<Q4i', ctypes.addressof(nw), 0, 0, sw - 1, sh - 1) + bytes(4))
    dx, dy = rng.randrange(0, w.w), rng.randrange(0, w.h)
    dp = (dx, dy, rng.randrange(dx, w.w), rng.randrange(dy, w.h))
    odp = o.alloc(struct.pack('<I4i', w.owin, *dp))
    ndp = n.buf(struct.pack('<Q4i', ctypes.addressof(w.nwin), *dp) + bytes(4))
    iv = rng.choice([1, 3, 30, 60])
    o.frames, n.frames = [], []
    o.watch, n.watch = (w.ob, len(w.pix)), (w.nb, len(w.pix))
    o.call('VFX_pixel_fade', op, odp, iv)
    n.call('vfx_pixel_fade', np_, ndp, iv)
    o.watch = n.watch = None
    same = o.frames == n.frames
    return w, len(o.frames), len(n.frames) if same else -1, 'src %dx%d dst %s intervals %d' % (sw, sh, dp, iv)


def t_window_fade(o, n, rng, res):
    w = World(o, n, rng, rng.choice([1, 7, 64]), rng.choice([1, 9, 50]), origin=(0, 0))
    if rng.random() < 0.5:
        dac = bytes(rng.randrange(64) for _ in range(768))
        o.dac[:], n.dac[:] = dac, dac
    tgt = bytes(rng.choice([0, 63, rng.randrange(64)]) for _ in range(768))
    iv = rng.choice([1, 5, 30, 60, 100])
    o.frames, n.frames = [], []
    o.call('VFX_window_fade', w.owin, o.alloc(tgt), iv)
    n.call('vfx_window_fade', w.nwin, n.buf(tgt), iv)
    same = o.frames == n.frames and o.dac == n.dac
    return w, len(o.frames), len(n.frames) if same else -1, 'window fade intervals %d' % iv


TESTS = {'visible': t_visible, 'color_scan': t_color_scan, 'pixel_fade': t_pixel_fade, 'window_fade': t_window_fade,
         'translate': t_translate, 'transform': t_transform, 'line': t_line,'pane_scroll': t_pane_scroll, 'character': t_character, 'shape_draw': t_shape_draw, 'pane_wipe': t_pane_wipe, 'rectangle_hash': t_rectangle_hash,
         'pixel': t_pixel, 'pane_copy': t_pane_copy}


def main(argv):
    n_cases = int(argv[argv.index('--n') + 1]) if '--n' in argv else 300
    seed = int(argv[argv.index('--seed') + 1]) if '--seed' in argv else 1
    names = [a for a in argv if not a.startswith('--') and a in TESTS] or list(TESTS)
    o, nat = Original(), Native()
    res = resources()
    bad = 0
    for name in names:
        rng = random.Random(seed)
        fails = 0
        for i in range(n_cases):
            o.reset()
            nat.keep = []
            r = TESTS[name](o, nat, rng, res)
            if r is None:
                continue
            w, ro, rn, what = r
            if ro != rn or not w.same():
                fails += 1
                if fails <= 3:
                    print('  %s case %d (%s, window %dx%d, pane %s): return %d/%d, %s' % (
                        name, i, what, w.w, w.h, w.pane, ro, rn, w.diff()))
        print('%-16s %s (%d cases)' % (name, 'PASS' if not fails else 'FAIL %d' % fails, n_cases))
        bad += fails > 0
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
