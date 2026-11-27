# SPDX-License-Identifier: GPL-2.0-or-later
# GPL-2.0-or-later (not 3.0) because it runs the harness, which imports Unicorn (GPL-2.0).
"""SDL3 window for the oracle harness: watch a replay, or play live and record the input as a replay.

Usage (through oracle.py):
  python -I tools/oracle/oracle.py view <replay.txt> [--game-dir D] [--scale N]
  python -I tools/oracle/oracle.py record <out-replay.txt> --game <variant> [--game-dir D] [--config k=v ...]
      [--run PROG] [--seed NAME=hex] [--scale N]
The machine runs at real time (virtual time follows the wall clock). Mode-13h frames are shown in the window; text
mode (EOB1's START questions) is printed to the console whenever it changes. F12 or closing the window ends the run.

Recording: every key and mouse event is queued for the next tick and delivered through the same path a replay uses
(docs/92-replay-format.md §3), so the recording reproduces the live session. On exit the replay is written with
`end` at the last tick, together with <out>.hashes from the live session; `oracle.py run` on the new replay must give
the same hashes. F11 inserts a mark (mark1, mark2, ...).
SDL3 comes from tools/external/sdl3-<version>/ (tools/toolchain.lock), loaded with ctypes.
"""
import ctypes, glob, os, struct, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path[:0] = [HERE]
import oracle  # noqa: E402
import replay as rp  # noqa: E402

SDL_INIT_VIDEO = 0x20
SDL_PIXELFORMAT_RGB24 = 0x17101803
SDL_TEXTUREACCESS_STREAMING = 1
SDL_SCALEMODE_NEAREST = 0
EV_QUIT, EV_CLOSE = 0x100, 0x210
EV_KEY_DOWN, EV_KEY_UP = 0x300, 0x301
EV_MOTION, EV_BUTTON_DOWN, EV_BUTTON_UP = 0x400, 0x401, 0x402
SC_F11, SC_F12 = 68, 69

# SDL scancodes (USB HID usage ids) -> PC scan-code set 1; a list means an E0-prefixed key
SET1 = {40: 0x1C, 41: 0x01, 42: 0x0E, 43: 0x0F, 44: 0x39, 45: 0x0C, 46: 0x0D, 47: 0x1A, 48: 0x1B, 49: 0x2B, 51: 0x27,
        52: 0x28, 53: 0x29, 54: 0x33, 55: 0x34, 56: 0x35, 57: 0x3A, 71: 0x46, 83: 0x45, 85: 0x37, 86: 0x4A, 87: 0x4E,
        89: 0x4F, 90: 0x50, 91: 0x51, 92: 0x4B, 93: 0x4C, 94: 0x4D, 95: 0x47, 96: 0x48, 97: 0x49, 98: 0x52, 99: 0x53,
        224: 0x1D, 225: 0x2A, 226: 0x38, 229: 0x36,
        73: [0xE0, 0x52], 74: [0xE0, 0x47], 75: [0xE0, 0x49], 76: [0xE0, 0x53], 77: [0xE0, 0x4F], 78: [0xE0, 0x51],
        79: [0xE0, 0x4D], 80: [0xE0, 0x4B], 81: [0xE0, 0x50], 82: [0xE0, 0x48], 84: [0xE0, 0x35], 88: [0xE0, 0x1C],
        228: [0xE0, 0x1D], 230: [0xE0, 0x38]}
SET1.update({4 + i: rp._KEYS[c][0] for i, c in enumerate('abcdefghijklmnopqrstuvwxyz')})
SET1.update({30 + i: rp._KEYS[c][0] for i, c in enumerate('1234567890')})
SET1.update({58 + i: 0x3B + i for i in range(10)})          # F1-F10 (F11/F12 are the viewer's own keys)


def load_sdl():
    dlls = sorted(glob.glob(os.path.join(ROOT, 'tools', 'external', 'sdl3-*', '*', 'lib', 'x64', 'SDL3.dll')))
    if not dlls:
        raise SystemExit('SDL3 not found under tools/external/ (see tools/toolchain.lock)')
    sdl = ctypes.CDLL(dlls[-1])
    P, I, U, B = ctypes.c_void_p, ctypes.c_int, ctypes.c_uint32, ctypes.c_bool
    for name, res, args in (('SDL_Init', B, [U]), ('SDL_Quit', None, []), ('SDL_GetError', ctypes.c_char_p, []),
                            ('SDL_CreateWindow', P, [ctypes.c_char_p, I, I, ctypes.c_uint64]),
                            ('SDL_CreateRenderer', P, [P, ctypes.c_char_p]),
                            ('SDL_CreateTexture', P, [P, U, I, I, I]),
                            ('SDL_SetTextureScaleMode', B, [P, I]),
                            ('SDL_UpdateTexture', B, [P, P, ctypes.c_char_p, I]),
                            ('SDL_RenderClear', B, [P]), ('SDL_RenderTexture', B, [P, P, P, P]),
                            ('SDL_RenderPresent', B, [P]), ('SDL_SetWindowTitle', B, [P, ctypes.c_char_p]),
                            ('SDL_PollEvent', B, [P]), ('SDL_DestroyTexture', None, [P]),
                            ('SDL_DestroyRenderer', None, [P]), ('SDL_DestroyWindow', None, [P])):
        f = getattr(sdl, name)
        f.restype, f.argtypes = res, args
    return sdl


class Window:
    def __init__(self, title, scale):
        self.sdl = sdl = load_sdl()
        if not sdl.SDL_Init(SDL_INIT_VIDEO):
            raise SystemExit('SDL_Init: %s' % sdl.SDL_GetError().decode())
        self.scale = scale
        self.win = sdl.SDL_CreateWindow(title.encode(), 320 * scale, 200 * scale, 0)
        self.ren = sdl.SDL_CreateRenderer(self.win, None)
        if not self.win or not self.ren:
            raise SystemExit('SDL window: %s' % sdl.SDL_GetError().decode())
        self.tex = sdl.SDL_CreateTexture(self.ren, SDL_PIXELFORMAT_RGB24, SDL_TEXTUREACCESS_STREAMING, 320, 200)
        sdl.SDL_SetTextureScaleMode(self.tex, SDL_SCALEMODE_NEAREST)
        self.ev = ctypes.create_string_buffer(128)

    def show(self, rgb):
        s = self.sdl
        s.SDL_UpdateTexture(self.tex, None, rgb, 320 * 3)
        s.SDL_RenderClear(self.ren)
        s.SDL_RenderTexture(self.ren, self.tex, None, None)
        s.SDL_RenderPresent(self.ren)

    def title(self, text):
        self.sdl.SDL_SetWindowTitle(self.win, text.encode())

    def events(self):
        """Yields ('quit',), ('key', down, sdl scancode), ('motion', x, y), ('button', down, button, x, y)."""
        raw = self.ev.raw
        while self.sdl.SDL_PollEvent(self.ev):
            raw = self.ev.raw
            kind = struct.unpack_from('<I', raw, 0)[0]
            if kind in (EV_QUIT, EV_CLOSE):
                yield ('quit',)
            elif kind in (EV_KEY_DOWN, EV_KEY_UP):
                sc, = struct.unpack_from('<I', raw, 24)
                if not raw[37]:                     # ignore the host's key repeat
                    yield ('key', kind == EV_KEY_DOWN, sc)
            elif kind == EV_MOTION:
                x, y = struct.unpack_from('<ff', raw, 28)
                yield ('motion', int(x) // self.scale, int(y) // self.scale)
            elif kind in (EV_BUTTON_DOWN, EV_BUTTON_UP):
                x, y = struct.unpack_from('<ff', raw, 28)
                yield ('button', kind == EV_BUTTON_DOWN, raw[24], int(x) // self.scale, int(y) // self.scale)

    def close(self):
        s = self.sdl
        s.SDL_DestroyTexture(self.tex)
        s.SDL_DestroyRenderer(self.ren)
        s.SDL_DestroyWindow(self.win)
        s.SDL_Quit()


def text_screen(data):
    cells = data[1:]
    rows = [bytes(cells[r * 160 + c * 2] for c in range(80)).decode('cp437').rstrip() for r in range(25)]
    while rows and not rows[-1]:
        rows.pop()
    return '\n'.join(rows)


class Live:
    """Runs a session in real time in a window; optionally records the input."""

    def __init__(self, session, window, writer=None):
        self.s, self.w, self.writer = session, window, writer
        self.buttons = 0
        self.mouse = (160, 100)
        self.marks = 0
        self.quit = False
        self.last_shown = None

    def queue(self, kind, args):
        """Deliver at the start of the next tick, like a replay event, and record it."""
        s = self.s
        tick = s.m.tick + 1
        s.events.append((tick, len(s.events), kind, args))
        if not self.writer:
            return
        if kind == 'key':
            self.writer.key(tick, args[0] == 'down', args[1])
        elif kind == 'mouse':
            self.writer.mouse(tick, *args)
        elif kind == 'mark':
            self.writer.mark(tick, args[0])

    def handle(self, ev):
        if ev[0] == 'quit':
            self.quit = True
        elif ev[0] == 'key':
            _k, down, sc = ev
            if sc == SC_F12 and down:
                self.quit = True
            elif sc == SC_F11 and down and self.writer:
                self.marks += 1
                self.queue('mark', ('mark%d' % self.marks,))
            elif sc in SET1:
                codes = SET1[sc] if isinstance(SET1[sc], list) else [SET1[sc]]
                self.queue('key', ('down' if down else 'up', codes))
        elif ev[0] == 'motion':
            pos = (max(0, min(319, ev[1])), max(0, min(199, ev[2])))
            if pos != self.mouse:
                self.mouse = pos
                self.queue('mouse', (pos[0], pos[1], self.buttons))
        elif ev[0] == 'button':
            _k, down, button, x, y = ev
            bit = {1: 1, 3: 2}.get(button, 0)
            self.buttons = (self.buttons | bit) if down else (self.buttons & ~bit)
            self.mouse = (max(0, min(319, x)), max(0, min(199, y)))
            self.queue('mouse', (self.mouse[0], self.mouse[1], self.buttons))

    def present(self):
        kind, data = self.s.screen()
        if data == self.last_shown:
            return
        self.last_shown = data
        if kind == 'G':
            pal = bytes((c << 2) | (c >> 4) for c in data[64000:])
            self.w.show(b''.join(pal[3 * p:3 * p + 3] for p in data[:64000]))
        else:
            self.w.show(bytes(320 * 200 * 3))
            print('\n' + text_screen(data), flush=True)

    def run(self, end=None):
        s, m = self.s, self.s.m
        t0 = time.perf_counter()
        last_title = 0
        while not self.quit and not m.halted and (end is None or m.tick < end):
            for ev in self.w.events():
                self.handle(ev)
            target = m.now + max(1, int((time.perf_counter() - t0) * m.ips) - m.now)
            limit = min(target, m.now + m.ips // 70)       # at most one frame of virtual time per round
            fatal = s.run(stop=lambda: m.now >= limit or m.halted or (end is not None and m.tick >= end),
                          flush=False)
            if fatal:
                print('FATAL: %s' % fatal)
                break
            self.present()
            now = time.perf_counter()
            if now - last_title > 0.5:
                last_title = now
                self.w.title('EOB oracle - tick %d - %.1f s%s' % (m.tick, m.now / m.ips,
                                                                  ' - recording' if self.writer else ''))
            if m.now >= target:
                time.sleep(0.002)
        if self.writer and not m.halted:            # stop where a replay with 'end @tick' stops: at a tick start
            t_end = m.tick + 1
            s.run(stop=lambda: m.tick >= t_end, flush=False)
        s.flush_opl()


def cmd_view(argv):
    pos, o = oracle.opts(argv, (), ('--game-dir', '--scale'))
    r = rp.load(pos[0])
    name = os.path.splitext(os.path.basename(pos[0]))[0]
    s = oracle.session_class(r)(r, oracle.game_dir_for(r.game, o.get('--game-dir', [None])[0]),
                       os.path.join(oracle.BUILD, 'oracle', 'view-' + name))
    w = Window('EOB oracle - %s' % name, int(o.get('--scale', ['3'])[0]))
    try:
        Live(s, w).run(end=r.end)
    finally:
        w.close()
        s.close()
    return 0


def cmd_record(argv):
    pos, o = oracle.opts(argv, (), ('--game', '--game-dir', '--config', '--run', '--seed', '--scale'))
    if not pos or '--game' not in o:
        print(__doc__)
        return 2
    out = pos[0]
    header = ['game   %s' % o['--game'][0], 'run    %s' % o.get('--run', ['START.EXE'])[0]]
    header += ['seed   %s %s' % tuple(sd.split('=', 1)) for sd in o.get('--seed', [])]
    header += ['config %s' % ' '.join(o.get('--config', ['mouse=yes'])),
               'clock  1992-01-01T12:00:00', 'cpu    ips=4000000', 'pit0   divisor-at-start=65536', 'start  tick=0']
    probe = rp.parse('EOBREPLAY 1\n' + '\n'.join(header) + '\nend @1\n')
    probe.end = None
    s = oracle.session_class(probe)(probe, oracle.game_dir_for(probe.game, o.get('--game-dir', [None])[0]),
                       os.path.join(oracle.BUILD, 'oracle', 'record-' + os.path.splitext(os.path.basename(out))[0]))
    writer = rp.Writer(header)
    w = Window('EOB oracle - recording %s' % out, int(o.get('--scale', ['3'])[0]))
    try:
        Live(s, w, writer).run()
    finally:
        w.close()
        s.close()
    text = writer.text(s.m.tick)
    with open(out, 'w', encoding='utf-8', newline='\n') as f:
        f.write(text)
    s.r = rp.parse(text)                        # the hashes name the replay they belong to
    with open(os.path.splitext(out)[0] + '.hashes', 'w', encoding='utf-8', newline='\n') as f:
        f.write(s.hashes())
    print('recorded %d ticks -> %s (+ .hashes of the live run)' % (s.m.tick, out))
    return 0


def main(argv):
    if argv[0] == 'view':
        return cmd_view(argv[1:])
    if argv[0] == 'record':
        return cmd_record(argv[1:])
    print(__doc__)
    return 2
