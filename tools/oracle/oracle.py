# SPDX-License-Identifier: GPL-2.0-or-later
# GPL-2.0-or-later (not 3.0) because the harness imports Unicorn, which is GPL-2.0.
"""Oracle harness: run the unmodified 16-bit EOB1/EOB2 programs deterministically from a replay.

Usage:
  python -I tools/oracle/oracle.py run <replay.txt> [--game-dir D] [--out DIR] [--frames] [--log] [--quiet]
                                   [--trace-blocks] [--use NAME=PATH ...] [--rebuilt BUILD]
      play a replay; writes DIR/<name>.hashes (EOBHASHES 1), DIR/report.json, optional DIR/frames/*.png,
      DIR/hle.log (--log), DIR/blocks.tsv (--trace-blocks: block trace, see blocktrace.py).
      --schedule also writes DIR/<name>.sched and DIR/<name>.digests for the native check (schedule.py;
      --stride N: a digest at every Nth IRQ0, default 1)
      Default DIR: build/oracle/<replay name>/
      --use puts the file PATH in place of the game's file NAME (in the writable overlay, its SHA-1 allowed);
      --rebuilt BUILD does so for every program tools/build/build.py built under BUILD (build/asm) whose original
      is the game's file of that name: its built.json gives the original's SHA-1 (docs/96-phase2.md WP5)
  python -I tools/oracle/oracle.py view <replay.txt> [--game-dir D] [--scale N]
      play a replay in an SDL3 window
  python -I tools/oracle/oracle.py record <out-replay.txt> --game <variant> [--game-dir D] [--config k=v ...]
      [--run PROG] [--seed NAME=hex] play live in an SDL3 window and write the input as a replay
The game directory defaults to the installation in tests/local.cfg for the replay's game (eob1/eob2); it is
identified with tools/gamedir.py and materialized into build/work/<variant>/ (never run from _references/).
Formats: docs/92-replay-format.md; HLE: docs/93-hle.md.
"""
import datetime, hashlib, json, os, shutil, struct, sys, time, zlib

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path[:0] = [HERE, os.path.join(ROOT, 'tools'), os.path.join(ROOT, 'tests')]

import replay as rp                 # noqa: E402
from machine import Machine         # noqa: E402
from bios import Bios, VGA_SEG, TEXT_SEG   # noqa: E402
from dos import Dos                 # noqa: E402

BUILD = os.path.join(ROOT, 'build')


def png(path, pixels, width, height, dac):
    """8-bit palette PNG from an index buffer and a 6-bit DAC."""
    raw = b''.join(b'\0' + pixels[y * width:(y + 1) * width] for y in range(height))
    pal = bytes((c * 255 + 31) // 63 for c in dac)

    def chunk(kind, data):
        return struct.pack('>I', len(data)) + kind + data + struct.pack('>I', zlib.crc32(kind + data) & 0xFFFFFFFF)

    with open(path, 'wb') as f:
        f.write(b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', width, height, 8, 3, 0, 0, 0)) +
                chunk(b'PLTE', pal) + chunk(b'IDAT', zlib.compress(raw, 6)) + chunk(b'IEND', b''))


def png_rgb(path, rgb, width, height):
    """24-bit RGB PNG."""
    raw = b''.join(b'\0' + rgb[y * width * 3:(y + 1) * width * 3] for y in range(height))

    def chunk(kind, data):
        return struct.pack('>I', len(data)) + kind + data + struct.pack('>I', zlib.crc32(kind + data) & 0xFFFFFFFF)

    with open(path, 'wb') as f:
        f.write(b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', width, height, 8, 2, 0, 0, 0)) +
                chunk(b'IDAT', zlib.compress(raw, 6)) + chunk(b'IEND', b''))


# The 16 CGA/EGA colours and CGA palette 1 (high intensity), as 6-bit DAC triples
EGA_DAC = bytes(v for c in range(16) for v in (
    42 * (c >> 2 & 1) + 21 * (c >> 3 & 1),
    (42 * (c >> 1 & 1) if c != 6 else 21) + 21 * (c >> 3 & 1),
    42 * (c & 1) + 21 * (c >> 3 & 1))) + bytes(768 - 48)
CGA_DAC = bytes([0, 0, 0, 21, 63, 63, 63, 21, 63, 63, 63, 63]) + bytes(768 - 12)


def indexed(kind, data):
    """320x200 index buffer and DAC of a screen() result, for pictures and screen regions. 'E' and 'H' show, for each
    pixel, its bit in the byte the CPU last wrote (the planes are not emulated): a rough monochrome picture ('H':
    every other pixel of the 640)."""
    if kind == 'G':
        return data[:64000], data[64000:]
    if kind == 'X':                                  # unchained, another size: its top-left 320x200
        w, h = data[1] << 8 | data[2], data[3] << 8 | data[4]
        px = data[5:5 + w * h]
        return b''.join(px[y * w:y * w + 320].ljust(320, bytes(1)) for y in range(200)), data[5 + w * h:]
    mem, out = data[1:], bytearray(64000)
    if kind == 'C':
        for y in range(200):
            row = mem[(y & 1) * 0x2000 + (y >> 1) * 80:][:80]
            out[y * 320:(y + 1) * 320] = bytes(b >> s & 3 for b in row for s in (6, 4, 2, 0))
        return bytes(out), CGA_DAC
    if kind == 'J':
        for y in range(200):
            row = mem[(y & 3) * 0x2000 + (y >> 2) * 160:][:160]
            out[y * 320:(y + 1) * 320] = bytes(b >> s & 15 for b in row for s in (4, 0))
        return bytes(out), EGA_DAC
    if kind == 'E':
        for y in range(200):
            row = mem[y * 40:(y + 1) * 40]
            out[y * 320:(y + 1) * 320] = bytes(15 * (b >> s & 1) for b in row for s in range(7, -1, -1))
        return bytes(out), EGA_DAC
    if kind == 'H':                                  # 640 pixels a line: every other one
        for y in range(200):
            row = mem[y * 80:(y + 1) * 80]
            out[y * 320:(y + 1) * 320] = bytes(15 * (b >> s & 1) for b in row for s in (7, 5, 3, 1))
        return bytes(out), EGA_DAC
    raise ValueError(kind)


def game_dir_for(variant, override=None):
    """Materialized, identified working copy of the installation for a variant."""
    import gamedir
    import localcfg
    src = override or localcfg.path(variant.split('-')[0])
    if src and variant.endswith('-chargen') and os.path.isdir(os.path.join(src, 'CHARGEN')):
        src = os.path.join(src, 'CHARGEN')          # EOB3: the character generator's own folder
    if not src or not os.path.isdir(src):
        raise SystemExit('no installation for %s: set tests/local.cfg [paths] %s or pass --game-dir'
                         % (variant, variant.split('-')[0]))
    work = os.path.join(localcfg.path('work', os.path.join(BUILD, 'work')), variant)
    subdirs = variant == 'eob3-gog'
    if os.path.isdir(work) and gamedir.identify(work)['variant'] == variant and (
            not subdirs or os.path.isdir(os.path.join(work, 'SAVEGAME'))):
        return work
    shutil.rmtree(work, ignore_errors=True)
    gamedir.materialize(src, work, variant)
    if gamedir.identify(work)['variant'] != variant:
        raise SystemExit('materialized copy in %s is not %s' % (work, variant))
    if subdirs:
        # EOB3 runs with two subdirectories: CHARGEN (the character generator, its own variant) and SAVEGAME
        # (the initial game state the installer creates; GOG ships it in __support/save).
        gamedir.materialize(os.path.join(src, 'CHARGEN'), os.path.join(work, 'CHARGEN'), 'eob3-gog-chargen')
        save = os.path.join(src, '__support', 'save', 'SAVEGAME')
        if not os.path.isdir(save):
            raise SystemExit('no initial SAVEGAME folder in %s' % save)
        shutil.copytree(save, os.path.join(work, 'SAVEGAME'))
    return work


def seed_files(replay):
    """[(name, bytes)] of the replay's seed files: as written in it, then those named by hash (with their patches). A
    name may have folders (SAVEGAME\\ITEMS_01.BIN)."""
    out = list(replay.seed)
    for n, h in replay.seed_ref:
        data = bytearray(install_file(replay.game, n, h))
        for off, b in replay.seed_patch.get(n, ()):
            if off + len(b) > len(data):
                raise SystemExit('seed %s: patch at %X past the end' % (n, off))
            data[off:off + len(b)] = b
        out.append((n, bytes(data)))
    return out


def write_seeds(replay, base):
    """the replay's seed files under the directory base"""
    for name, data in seed_files(replay):
        path = os.path.join(base, *name.split('\\'))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'wb') as f:
            f.write(data)


def install_file(variant, name, sha1):
    """The bytes of the file called name (any folder, any case) with this SHA-1 in the user's installation of the
    game: files an installation keeps beside the game, such as the GOG DOSBox save folder (__support/save) that
    holds EOB2's LEVELS.TMP. Replays name them by hash (seed <file> sha1=...) and never carry their content. A copy
    stays in build/seeds/<sha1> (tools/vm/port_vm.py takes it into the VM, which has no installation)."""
    import localcfg
    cache = os.path.join(BUILD, 'seeds', sha1)
    if os.path.exists(cache):
        with open(cache, 'rb') as fh:
            data = fh.read()
        if hashlib.sha1(data).hexdigest() == sha1:
            return data
    src = localcfg.path(variant.split('-')[0])
    for root, _dirs, files in os.walk(src or ''):
        for f in files:
            if f.upper() == name.split('\\')[-1].upper():
                with open(os.path.join(root, f), 'rb') as fh:
                    data = fh.read()
                if hashlib.sha1(data).hexdigest() == sha1:
                    os.makedirs(os.path.dirname(cache), exist_ok=True)
                    with open(cache, 'wb') as fh:
                        fh.write(data)
                    return data
    raise SystemExit('no %s with SHA-1 %s in the %s installation (tests/local.cfg)' % (name, sha1, variant))


def rebuilt_files(game_dir, build_dir):
    """[(NAME, path)] of the programs built under build_dir (built.json) whose original is the file NAME in game_dir."""
    have = {}
    for f in os.listdir(game_dir):
        p = os.path.join(game_dir, f)
        if os.path.isfile(p):
            have[f.upper()] = p
    out = []
    for root, _dirs, files in os.walk(build_dir):
        if 'built.json' not in files:
            continue
        with open(os.path.join(root, 'built.json'), encoding='utf-8') as fh:
            b = json.load(fh)
        orig = have.get(b['file'].upper())
        if orig is None:
            continue
        with open(orig, 'rb') as fh:
            if hashlib.sha1(fh.read()).hexdigest() != b['original_sha1']:
                continue
        out.append((b['file'].upper(), os.path.join(root, b['file'])))
    return sorted(out)


def mz_need(data):
    """Paragraphs an MZ program occupies above its PSP's 10h: the load image and minalloc (its stack and BSS; the
    heap starts above them). None for a file that is not an MZ program."""
    if len(data) < 28 or data[:2] not in (b'MZ', b'ZM'):
        return None
    cblp, cp, _r, cparhdr, minalloc = struct.unpack_from('<5H', data, 2)
    return ((cp * 512 - ((512 - cblp) if cblp else 0)) - cparhdr * 16 + 15) // 16 + minalloc


def load_shift(game_dir, name, data):
    """How many paragraphs more the program `data` put in place of the game's `name` needs than the original: a
    rebuilt run loads the first program that much lower, so that the end of the largest rebuilt program, and so the
    free memory above it (its heap, the buffers the game allocates, their leftover bytes), is where the original's
    was. tools/build/link.py moves the stack of every padded program by the same 3 KB (STACK_SHIFT), so the far
    heap's 1 KB steps from the PSP fall where the original's did too, and EOB1's START.EXE, which loads INTRO.EXE and
    EOB.EXE at its own address, serves all three with one shift. A padded build then runs the original's
    instructions outside the code and data the padding moved, and its frames are sampled at the same points
    (docs/96-phase2.md WP7)."""
    new = mz_need(data)
    orig = next((os.path.join(game_dir, f) for f in os.listdir(game_dir) if f.upper() == name.upper()), None)
    if new is None or orig is None:
        return 0
    with open(orig, 'rb') as fh:
        old = mz_need(fh.read(64))
    return max(0, new - old) if old is not None else 0


class Session:
    def __init__(self, replay, game_dir, out_dir, frames=False, log=False, quiet=False, trace=False, use=()):
        self.r = replay
        self.out = out_dir
        os.makedirs(out_dir, exist_ok=True)
        self.overlay = os.path.join(out_dir, 'overlay')
        shutil.rmtree(self.overlay, ignore_errors=True)
        os.makedirs(self.overlay)
        write_seeds(replay, self.overlay)
        self.used = {}                        # NAME -> SHA-1 of the file put in place of the game's (--use)
        self.shift = 0                        # paragraphs the first program is loaded lower (see load_shift)
        for name, path in use:
            with open(path, 'rb') as f:
                data = f.read()
            with open(os.path.join(self.overlay, name), 'wb') as f:
                f.write(data)
            self.used[name] = hashlib.sha1(data).hexdigest()
            self.shift = max(self.shift, load_shift(game_dir, name, data))
        self.frames_dir = os.path.join(out_dir, 'frames') if frames else None
        if self.frames_dir:
            shutil.rmtree(self.frames_dir, ignore_errors=True)
            os.makedirs(self.frames_dir)
        self.logf = open(os.path.join(out_dir, 'hle.log'), 'w', encoding='utf-8') if log else None
        self.quiet = quiet
        self.records = []
        self.last_frame = None
        self.frame_count = 0
        self.frame_index = []                 # (tick, sha1, png name) of distinct frames
        self.listeners = []                   # callables(kind, payload) for the viewer
        self.game_dir = game_dir
        m = self._make_machine(replay)
        self.trace = None
        if trace:
            import blocktrace
            self.trace = blocktrace.BlockTrace(m, self.dos)
        self.events = list(replay.events)
        self.ev_pos = 0
        m.on_tick.append(self.on_tick)
        m.on_vsync.append(self.on_vsync)
        self._start(replay)
        self.on_tick(0)

    def _make_machine(self, replay):
        m = self.m = Machine(replay.ips, replay.pit_divisor, log=self.log)
        if replay.config.get('sound') == 'sb':
            m.attach_sb()
        clock = datetime.datetime.fromisoformat(replay.clock)
        secs = clock.hour * 3600 + clock.minute * 60 + clock.second
        self.bios = Bios(m, secs * 1193182 // 65536, mouse_present=replay.config.get('mouse', 'yes') != 'no')
        allowed = set(replay.exe) | set(self.used.values()) if replay.exe else None
        self.dos = Dos(m, self.bios, self.game_dir, self.overlay, clock, exe_hashes=allowed, base_shift=self.shift)
        return m

    def _start(self, replay):
        rc = self.dos.exec(replay.run, replay.args.encode('latin1') and b' ' + replay.args.encode('latin1'))
        if rc:
            raise SystemExit('cannot start %s (DOS error %d)' % (replay.run, rc))

    def log(self, msg):
        if self.logf:
            self.logf.write('@%d %d %s\n' % (self.m.tick, self.m.now, msg))

    def record(self, kind, payload):
        self.records.append((self.m.tick, kind, payload))
        for f in self.listeners:
            f(kind, payload)

    def on_tick(self, tick):
        if tick:
            d = self.m.opl.end_tick()
            if d:
                self.records.append((tick - 1, 'opl', d))
        while self.ev_pos < len(self.events) and self.events[self.ev_pos][0] <= tick:
            _t, _s, kind, args = self.events[self.ev_pos]
            self.ev_pos += 1
            self.inject(kind, args)

    def inject(self, kind, args):
        if kind == 'key':
            updown, codes = args
            if updown == 'up':
                codes = [c if c == 0xE0 else c | 0x80 for c in codes]
            self.m.kbd.push(codes)
            self.log('key %s %s' % (updown, rp.fmt_key(codes)))
        elif kind == 'mouse':
            self.bios.mouse.event(*args)
        elif kind == 'mark':
            self.sample(force=True)
            self.record('mark', '%s %s' % (args[0], self.last_frame))
            if not self.quiet:
                print('  mark %-12s tick %6d frame %s' % (args[0], self.m.tick, self.last_frame))

    def screen(self):
        """(kind, bytes): 'G' = 320x200 index buffer + DAC (mode 13h); 'C' = CGA 320x200x4 (modes 4, 5), 16 KB at
        B800h; 'J' = Tandy 320x200x16 (mode 9), 32 KB at B800h; 'E' = EGA 320x200x16 (mode 0Dh) and 'H' = EGA
        640x200x16 (mode 0Eh, EOB2's '256K EGA'), 64 KB at A000h as the CPU wrote it (planes are not emulated);
        'T' = 80x25 text cells (every other mode)."""
        mode = self.bios.mode
        if mode == 0x13 and self.m.vga.planar():         # unchained ("mode X"): the CRTC's view of the planes
            w, h, px = self.m.vga.display()
            if (w, h) == (320, 200):
                return 'G', px + bytes(self.m.vga.dac)
            return 'X', b'X' + bytes((w >> 8, w & 255, h >> 8, h & 255)) + px + bytes(self.m.vga.dac)
        if mode == 0x13:
            return 'G', self.m.read(VGA_SEG, 0, 64000) + bytes(self.m.vga.dac)
        if mode in (4, 5):
            return 'C', b'C' + self.m.read(TEXT_SEG, 0, 0x4000)
        if mode == 9:
            return 'J', b'J' + self.m.read(TEXT_SEG, 0, 0x8000)
        if mode == 0x0D:
            return 'E', b'E' + self.m.read(VGA_SEG, 0, 0x10000)
        if mode == 0x0E:
            return 'H', b'H' + self.m.read(VGA_SEG, 0, 0x10000)
        return 'T', b'T' + self.m.read(TEXT_SEG, 0, 4000)

    def sample(self, force=False):
        kind, data = self.screen()
        h = hashlib.sha1(data).hexdigest()
        if h == self.last_frame:
            return
        self.last_frame = h
        self.frame_count += 1
        self.record('frame', h)
        name = None
        if self.frames_dir:
            name = 'f%05d_t%06d.%s' % (self.frame_count, self.m.tick, 'txt' if kind == 'T' else 'png')
            path = os.path.join(self.frames_dir, name)
            if kind == 'G':
                png(path, data[:64000], 320, 200, data[64000:])
            elif kind != 'T':
                pixels, dac = indexed(kind, data)
                png(path, pixels, 320, 200, dac)
            else:
                cells = data[1:]
                with open(path, 'w', encoding='cp437', errors='replace') as f:
                    for row in range(25):
                        f.write(bytes(cells[row * 160 + c * 2] for c in range(80)).decode('cp437').rstrip() + '\n')
        self.frame_index.append((self.m.tick, h, name, kind))

    def on_vsync(self):
        self.sample()

    def run(self, stop=None, flush=True):
        """Run until stop() (default: the replay's end). flush=False keeps this tick's OPL writes open, for callers
        that resume within the same tick (the live viewer); otherwise they are folded into the hash stream."""
        t0 = time.time()
        stop = stop or (lambda: self.m.tick >= self.r.end)
        fatal = self.m.run_until(stop)
        if flush:
            self.flush_opl()
        self.wall = getattr(self, 'wall', 0) + time.time() - t0
        if self.logf:
            self.logf.flush()
        return fatal

    def flush_opl(self):
        d = self.m.opl.end_tick()
        if d:
            self.records.append((self.m.tick, 'opl', d))

    def close(self):
        if self.logf:
            self.logf.close()
            self.logf = None

    def hashes(self):
        return rp.hashes_text(self.r.sha1, self.records, self.m.tick, self.m.now)

    def report(self, fatal):
        m = self.m
        return dict(replay=self.r.sha1, game=self.r.game, end_tick=m.tick, instructions=m.now,
                    virtual_seconds=round(m.now / m.ips, 3), wall_seconds=round(self.wall, 2),
                    mips=round(m.now / max(self.wall, 1e-6) / 1e6, 2), frames=self.frame_count, used=self.used,
                    opl_writes=m.opl.total_writes, fatal=fatal, halted=m.halted,
                    programs=[dict(name=n, psp='%04X' % p, load='%04X' % s, sha1=h) for n, p, s, h in self.dos.programs],
                    calls=dict(sorted(m.counts.items())), unhandled=dict(m.unhandled),
                    unknown_ports=dict(m.unknown_ports), pit_divisor=m.pit.divisor(),
                    frame_index=[dict(tick=t, sha1=h, file=n, kind=k) for t, h, n, k in self.frame_index])


def session_class(replay):
    """Session, or the 32-bit oracle's Session32 for EOB3's AESOP programs (docs/99-phase5.md §4.1)."""
    if replay.run in ('AESOP.EXE', 'INTERP.EXE'):
        from oracle32 import Session32
        return Session32
    if replay.run == 'CINE.EXE':
        from cine import CineSession
        return CineSession
    return Session


def opts(argv, flags=(), values=()):
    pos, o = [], {}
    it = iter(argv)
    for a in it:
        if a in flags:
            o[a] = True
        elif a in values:
            o.setdefault(a, []).append(next(it))
        else:
            pos.append(a)
    return pos, o


def cmd_run(argv):
    pos, o = opts(argv, ('--frames', '--log', '--quiet', '--trace-blocks', '--schedule', '--vm-trace'),
                  ('--game-dir', '--out', '--use', '--rebuilt', '--stride'))
    r = rp.load(pos[0])
    name = os.path.splitext(os.path.basename(pos[0]))[0]
    out = o.get('--out', [os.path.join(BUILD, 'oracle', name)])[0]
    gd = game_dir_for(r.game, o.get('--game-dir', [None])[0])
    use = []
    for b in o.get('--rebuilt', []):
        use += rebuilt_files(gd, b)
    for u in o.get('--use', []):
        n, _eq, p = u.partition('=')
        if not p or not os.path.isfile(p):
            raise SystemExit('--use NAME=PATH: no file %s' % p)
        use.append((n.upper(), p))
    cls = session_class(r)
    extra = dict(vm_trace='--vm-trace' in o) if cls is not Session else {}
    s = cls(r, gd, out, frames='--frames' in o, **extra, log='--log' in o, quiet='--quiet' in o,
                trace='--trace-blocks' in o, use=use)
    rec = None
    if '--schedule' in o:
        import schedule
        rec = schedule.Recorder(s, r.game.split('-')[0], int(o.get('--stride', ['1'])[0]))
    fatal = s.run()
    s.close()
    if rec:
        rec.write(os.path.join(out, name + '.sched'), os.path.join(out, name + '.digests'))
    if s.trace:
        s.trace.write(os.path.join(out, 'blocks.tsv'))
    rep = s.report(fatal)
    with open(os.path.join(out, name + '.hashes'), 'w', encoding='utf-8', newline='\n') as f:
        f.write(s.hashes())
    with open(os.path.join(out, 'report.json'), 'w', encoding='utf-8') as f:
        json.dump(rep, f, indent=1)
    if not s.quiet:
        print('%s: tick %d, %.1f virtual s, %d insns in %.1f s (%.1f MIPS), %d distinct frames, %d OPL writes'
              % (name, rep['end_tick'], rep['virtual_seconds'], rep['instructions'], rep['wall_seconds'], rep['mips'],
                 rep['frames'], rep['opl_writes']))
        if rep['unhandled']:
            print('  unhandled: %s' % rep['unhandled'])
        if rep['unknown_ports']:
            print('  unknown ports: %s' % rep['unknown_ports'])
        for n, h in sorted(s.used.items()):
            print('  used: %s (SHA-1 %s)' % (n, h))
        print('  hashes: %s' % os.path.join(out, name + '.hashes'))
    if fatal:
        print('FATAL: %s' % fatal)
        return 1
    if s.m.halted and s.m.tick < r.end - 1:            # exiting during the last tick is the end
        print('program exited at tick %d before the replay end' % s.m.tick)
        return 1
    return 0


def main(argv):
    if not argv or argv[0] not in ('run', 'view', 'record'):
        print(__doc__)
        return 2
    if argv[0] == 'run':
        return cmd_run(argv[1:])
    import viewer
    return viewer.main(argv)


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
