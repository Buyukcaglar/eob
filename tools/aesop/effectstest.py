# SPDX-License-Identifier: GPL-3.0-or-later
"""Differential test of EOB3's own natives that the menu replay does not reach, against the code in the user's
INTERP.EXE run under Unicorn as in vfxtest.py:
* the effects (derived/port/eob3/natives/effects.c: magic_field, do_dots, do_ice): both sides get the same windows
  (random backgrounds and masks), arguments, colour table and rnd seed; every frame (the page at each retrace), the
  final windows and the next rand() must agree;
* the party transfer (xfer.c, `xfer`): a random EOB2-like save file opened on both sides (the original's file
  reading served from memory); the file's image after open_transfer_file and the results of player_attrib,
  item_attrib and arrow_count must agree.

    python tools/aesop/effectstest.py [magic_field|do_dots|do_ice|xfer ...] [--n N] [--seed S]
"""
import ctypes, os, random, shutil, struct, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import vfxtest  # noqa: E402
import vm  # noqa: E402
import native  # noqa: E402

DLL = os.path.join(vm.OUT, 'effectstest' + ('.dll' if os.name == 'nt' else '.so'))
WINDOWS, PANES, ACTIVE = 0x2251d0, 0x2255b8, 0x220f54     # GIL2VFX's windows, panes and active flag
RND_SEEDED, BIOS_TICK = 0x220f18, 0x46c
RAND_SEED = 0x2179f9                                          # the C library's: the address of rand()'s seed
NOPS = ('hide_mouse', 'show_mouse', 0x20af00)                 # the pointer and PollMod (music) are not under test
PAGE = (0, 0, 319, 199)
BACK = (0, 0, 175, 119)


def build_dll():
    srcs = vm.sources([os.path.join(HERE, 'effects_shim.c')])
    if os.path.exists(DLL) and all(os.path.getmtime(s) <= os.path.getmtime(DLL) for s in srcs + vm.headers()):
        return DLL
    os.makedirs(vm.OUT, exist_ok=True)
    native.compile_exe(srcs, DLL, ['-shared', '-O2', '-g', '-I' + vm.SRC, '-I' + vm.EOB3] +
                       ([] if os.name == 'nt' else ['-fPIC']))
    return DLL


class Original(vfxtest.Original):
    def __init__(self):
        super().__init__()
        for n in NOPS:
            self.uc.mem_write(self.sym[n] if isinstance(n, str) else n, b'\xc3')

    def setup(self, seed, windows):
        self.reset()
        self.frames = []
        self.uc.mem_write(ACTIVE, struct.pack('<i', -1))
        self.uc.mem_write(RND_SEEDED, struct.pack('<I', 0))
        self.uc.mem_write(BIOS_TICK, struct.pack('<H', seed & 0xFFFF))
        self.uc.mem_write(self.call(RAND_SEED) & 0xFFFFFFFF, struct.pack('<I', 1))    # rand() as at start-up
        self.bufs = {}
        for i, (rect, data) in windows.items():
            b = self.alloc(data)
            self.bufs[i] = (b, len(data))
            self.uc.mem_write(WINDOWS + 20 * i, struct.pack('<I4i', b, *rect))
            self.uc.mem_write(PANES + 20 * i, struct.pack('<I4i', WINDOWS + 20 * i, *rect))


class OriginalXfer(Original):
    """The original with its file reading (file_size, read_file) and RTR_alloc/RTR_free served by the test."""
    def __init__(self):
        super().__init__()
        from unicorn import UC_HOOK_CODE
        self.file = b''
        for n in ('file_size_', 'read_file', 'RTR_alloc', 'RTR_free'):
            a = self.sym[n]
            self.uc.mem_write(a, b'\xc3')
            self.uc.hook_add(UC_HOOK_CODE, self._io, n, a, a)

    def _io(self, uc, address, size, name):
        from unicorn.x86_const import UC_X86_REG_EAX, UC_X86_REG_ESP
        sp = uc.reg_read(UC_X86_REG_ESP)
        a = struct.unpack('<3I', bytes(uc.mem_read(sp + 4, 12)))
        if name == 'file_size_':
            r = len(self.file)
        elif name == 'read_file':
            uc.mem_write(a[1], self.file)
            r = a[1]
        elif name == 'RTR_alloc':
            buf = self.alloc(bytes(a[1]))
            r = self.alloc(struct.pack('<I', buf))
        else:
            r = 0
        uc.reg_write(UC_X86_REG_EAX, r)


class Native:
    def __init__(self):
        self.dll = ctypes.CDLL(build_dll())
        self.dll.t_call.restype = ctypes.c_uint32
        self.dll.t_data.restype = ctypes.c_uint32
        self.dll.t_ptr.restype = ctypes.c_void_p
        self.frames = []
        self.watch = None
        self.cb = ctypes.CFUNCTYPE(None)(lambda: self.frames.append(self.watch.raw if self.watch else b''))

    def setup(self, seed, windows):
        self.frames = []
        self.dll.t_reset(ctypes.c_uint32(seed & 0xFFFF), self.cb)
        self.bufs = {}
        for i, (rect, data) in windows.items():
            b = ctypes.create_string_buffer(bytes(data), len(data))
            self.bufs[i] = b
            self.dll.t_window(i, b, *rect)


def size(rect):
    return (rect[2] - rect[0] + 1) * (rect[3] - rect[1] + 1)


def scene(rng):
    """window 1: a random page; window 2: a mask, mostly 0 with a few solid blocks"""
    page = bytes(rng.randrange(256) for _ in range(size(PAGE)))
    w = BACK[2] + 1
    mask = bytearray(size(BACK))
    for _ in range(rng.randrange(4)):
        x0, y0 = rng.randrange(w), rng.randrange(BACK[3] + 1)
        for y in range(y0, min(BACK[3] + 1, y0 + rng.randrange(5, 40))):
            for x in range(x0, min(w, x0 + rng.randrange(5, 40))):
                mask[y * w + x] = rng.randrange(1, 256)
    return {1: (PAGE, page), 2: (BACK, bytes(mask))}


def colour_table(rng):
    """256 zero bytes, the table (a run of colours then 0), 256 zero bytes: phases may index before or past it"""
    n = rng.randrange(4, 40)
    t = bytes(rng.randrange(1, 256) for _ in range(n)) + bytes(rng.randrange(0, 60))
    return bytes(256) + t + bytes(256 + 256 - len(t) % 256), 256


def args_for(name, rng):
    if name == 'magic_field':
        return [rng.randrange(6), rng.randrange(2), rng.randrange(2), rng.choice([-1, 0, rng.randrange(-30, 30)])]
    if name == 'do_dots':
        return [2, 1, rng.randrange(20, 160), rng.randrange(10, 110), rng.randrange(4), rng.randrange(64, 1200),
                rng.randrange(1, 170), rng.randrange(2, 24), rng.randrange(0, 9), None]
    return [2, 1, rng.randrange(1, 170), rng.randrange(4, 80), rng.randrange(1, 40), rng.randrange(4, 48), None]


def run(name, o, nv, rng):
    seed = rng.randrange(0x10000)
    win = scene(rng)
    args = args_for(name, rng)
    o.setup(seed, win)
    nv.setup(seed, win)
    if None in args:
        blob, off = colour_table(rng)
        a_o = o.alloc(blob) + off
        a_n = nv.dll.t_data(blob, len(blob)) + off
    oargs = [a_o if x is None else x for x in args]
    nargs = [a_n if x is None else x for x in args]
    o.watch = o.bufs[1]
    nv.watch = nv.bufs[1]
    o.call(name, len(args), *oargs)                        # void natives: no result to compare
    nv.dll.t_call(name.encode(), len(args), (ctypes.c_uint32 * len(args))(*[x & 0xFFFFFFFF for x in nargs]))
    problems = []
    fo = [f[768:] for f in o.frames]
    if len(fo) != len(nv.frames):
        problems.append('frames: original %d, native %d' % (len(fo), len(nv.frames)))
    for k, (a, b) in enumerate(zip(fo, nv.frames)):
        if a != b:
            d = [i for i in range(len(a)) if a[i] != b[i]]
            problems.append('frame %d: %d pixels differ, first at (%d,%d): %d vs %d' % (
                k, len(d), d[0] % 320, d[0] // 320, a[d[0]], b[d[0]]))
            break
    for i in win:
        if o.read(*o.bufs[i]) != nv.bufs[i].raw:
            problems.append('window %d differs at the end' % i)
    if o.call(0x2179ff) != nv.dll.t_rand():
        problems.append('rand state differs')
    return args, len(fo), problems


PREMADE = ['Calandra', 'Tanglor', 'Amber', 'Insal', 'Shorn', 'San-Raal']


def xfer_file(rng):
    """a random save image: four players with names (premade ones in any case, or random), portraits, inventories
    and quivers whose ring of items ends at the first or at 0"""
    f = bytearray(rng.randrange(256) for _ in range(0x2000))
    for p in range(4):
        rec = 0x14 + p * 0x159
        if rng.random() < 0.5:
            name = ''.join(c.upper() if rng.random() < 0.5 else c.lower() for c in rng.choice(PREMADE))
        else:
            name = ''.join(rng.choice('abcXYZ- .9') for _ in range(rng.randrange(0, 11)))
        f[rec + 2:rec + 3 + len(name)] = name.encode() + b'\0'
        for k in range(27):
            f[rec + 0xdd + 2 * k:rec + 0xdf + 2 * k] = struct.pack('<h', rng.choice([0, -3, rng.randrange(1, 400)]))
        first = rng.choice([0, -1, rng.randrange(1, 400)])
        f[rec + 0xfd:rec + 0xff] = struct.pack('<h', first)
        cur, seen = first, {first}
        while cur > 0:
            nxt = rng.choice([first] * 2 + [0] + [rng.randrange(1, 400) for _ in range(6)])
            if nxt in seen and nxt != first:
                nxt = 0
            f[0x890 + 14 * cur:0x892 + 14 * cur] = struct.pack('<h', nxt)
            seen.add(nxt)
            cur = nxt if nxt != first else 0
    return bytes(f)


def run_xfer(o, nv, rng, root):
    data = xfer_file(rng)
    o.setup(0, {})
    nv.setup(0, {})
    with open(os.path.join(root, 'XFER.DAT'), 'wb') as f:
        f.write(data)
    nv.dll.t_root(root.encode())
    o.file = data
    name = b'XFER.DAT\0'
    a_o = o.call('open_transfer_file', 1, o.alloc(name)) & 0xFFFFFFFF
    a_n = nv.dll.t_call(b'open_transfer_file', 1, (ctypes.c_uint32 * 1)(nv.dll.t_data(name, len(name))))
    if not a_o or not a_n:
        return ['open: original %#x, native %#x' % (a_o, a_n)]
    problems = []
    img_o = o.read(a_o, len(data))
    img_n = ctypes.string_at(nv.dll.t_ptr(a_n), len(data))
    if img_o != img_n:
        d = [i for i in range(len(data)) if img_o[i] != img_n[i]]
        problems.append('file image after open: %d bytes differ, first at %#x' % (len(d), d[0]))
    calls = [('player_attrib', [rng.randrange(4), rng.randrange(0x159 - 4), rng.randrange(4)]) for _ in range(30)]
    calls += [('item_attrib', [rng.randrange(4), rng.randrange(26), rng.randrange(4)]) for _ in range(30)]
    calls += [('arrow_count', [p]) for p in range(4)]
    for fn, args in calls:
        ro = o.call(fn, len(args), *args) & 0xFFFFFFFF
        rn = nv.dll.t_call(fn.encode(), len(args), (ctypes.c_uint32 * len(args))(*args))
        if ro != rn:
            problems.append('%s%s: original %d, native %d' % (fn, tuple(args), ro, rn))
    o.call('close_transfer_file', 0)
    nv.dll.t_call(b'close_transfer_file', 0, (ctypes.c_uint32 * 1)())
    return problems


def main(argv):
    n = int(argv[argv.index('--n') + 1]) if '--n' in argv else 20
    seed = int(argv[argv.index('--seed') + 1]) if '--seed' in argv else 1
    names = [a for a in argv if a in ('magic_field', 'do_dots', 'do_ice', 'xfer')] or [
        'magic_field', 'do_dots', 'do_ice', 'xfer']
    o, nv = OriginalXfer(), Native()
    rng = random.Random(seed)
    bad = 0
    if 'xfer' in names:
        names.remove('xfer')
        root = tempfile.mkdtemp()
        try:
            for k in range(n):
                problems = run_xfer(o, nv, rng, root)
                if problems:
                    bad += 1
                    print('xfer run %d: %s' % (k, '; '.join(problems[:4])))
        finally:
            shutil.rmtree(root, ignore_errors=True)
        print('xfer: %d runs' % n)
    for name in names:
        frames = 0
        for k in range(n):
            args, nf, problems = run(name, o, nv, rng)
            frames += nf
            if problems:
                bad += 1
                print('%s %s: %s' % (name, args, '; '.join(problems)))
        print('%s: %d runs, %d frames' % (name, n, frames))
    print('PASS' if not bad else 'FAIL (%d)' % bad)
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
