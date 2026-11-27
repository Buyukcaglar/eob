# SPDX-License-Identifier: GPL-2.0-or-later
# GPL-2.0-or-later (not 3.0) because it runs the harness, which imports Unicorn (GPL-2.0).
"""Generate a replay by playing a scripted scenario in the oracle harness.

Usage:
  python -I tools/oracle/autoplay.py <scenario> [--out replay.txt] [--verify] [--no-shots]

<scenario> is a name in tools/oracle/scenarios/ (or a path to such a file). A scenario defines HEADER, the replay
header lines (game, run, seed, config, clock, cpu, pit0, start), optionally COMMENT (lines for the top of the replay),
and play(p), which drives the game through the Player p below. The input goes into the running session exactly as a
replay delivers it (each event at the start of a later tick), so the replay written at the end reproduces the run;
--verify plays it again from power-on and requires the same hash stream.

Waiting is by the screen, not by fixed delays: p.settle() runs until the screen has not changed for a while, so a
scenario survives timing differences (another graphics driver, a slower path through a menu). Screenshots (p.shot)
go to build/autoplay/<scenario>/ as PNG (doubled) or text, for checking where the game is.

Output: the replay (default tests/replays/<scenario>.txt) and build/autoplay/<scenario>/<scenario>.hashes of the run.
"""
import hashlib, importlib.util, os, shlex, sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path[:0] = [HERE]
import oracle  # noqa: E402
import replay as rp  # noqa: E402


class Player:
    def __init__(self, name, header, out_dir, shots=True):
        self.name = name
        self.header = list(header)
        self.lines = []
        self.out = out_dir
        self.shots = shots
        self.nshot = 0
        probe = rp.parse('EOBREPLAY 1\n' + '\n'.join(self.header) + '\nend @1\n')
        probe.end = None
        self.s = oracle.session_class(probe)(probe, oracle.game_dir_for(probe.game), out_dir, quiet=True)
        self.m = self.s.m
        self.last_change = 0
        self.s.listeners.append(self._heard)

    # ---- time ---------------------------------------------------------------------------------------------------

    @property
    def tick(self):
        return self.m.tick

    def _heard(self, kind, _payload):
        if kind == 'frame':
            self.last_change = self.m.tick

    def _run(self, stop):
        """Run until stop() holds. A program that ended first (back in DOS) stops the scenario: time no longer
        advances, so a waiting loop would never reach its limit (an until() on m.halted is how to wait for the end)."""
        fatal = self.s.run(stop=lambda: self.m.halted or stop(), flush=False)
        if fatal:
            raise SystemExit('%s: FATAL at tick %d: %s' % (self.name, self.m.tick, fatal))
        if self.m.halted and not stop():
            self.shot('halted')
            raise SystemExit('%s: the program ended at tick %d (DOS: %s)' % (self.name, self.m.tick, self.text()[:160]))

    def wait(self, ticks):
        t = self.m.tick + ticks
        self._run(lambda: self.m.tick >= t)

    def until(self, cond, limit=20000, what='condition'):
        """Run until cond() holds; fail after limit ticks."""
        t0 = self.m.tick
        self._run(lambda: cond() or self.m.tick - t0 >= limit)
        if not cond():
            self.shot('timeout')
            raise SystemExit('%s: %s not reached within %d ticks (tick %d)' % (self.name, what, limit, self.m.tick))

    def settle(self, quiet=150, limit=8000):
        """Run until the screen has not changed for `quiet` ticks (at most `limit` ticks). Returns the ticks run."""
        t0 = self.m.tick
        self._run(lambda: self.m.tick - max(self.last_change, t0) >= quiet or self.m.tick - t0 >= limit)
        return self.m.tick - t0

    def changed_since(self, tick):
        return self.last_change > tick

    def pixels(self):
        """The screen as a 320x200 index buffer and DAC (any graphics mode the harness hashes; see oracle.indexed)."""
        kind, data = self.s.screen()
        if kind == 'T':
            return bytes(64000), bytes(768)
        return oracle.indexed(kind, data)

    def box(self, box, cursors=()):
        """Digest of the pixels in box = (x0, y0, x1, y1) (inclusive), with 16x16 at each cursor position blanked
        (the games draw their mouse pointer into video memory)."""
        x0, y0, x1, y1 = box
        mem = self.pixels()[0]
        rows = [bytearray(mem[y * 320 + x0:y * 320 + x1 + 1]) for y in range(y0, y1 + 1)]
        for cx, cy in cursors:
            for y in range(max(y0, cy - 1), min(y1, cy + 16) + 1):
                a, b = max(x0, cx - 1), min(x1, cx + 16)
                if a <= b:
                    rows[y - y0][a - x0:b - x0 + 1] = bytes(b - a + 1)
        return hashlib.sha1(b''.join(rows)).digest()

    def pointer(self):
        mo = self.s.bios.mouse
        return mo.x // mo.sx, mo.y // mo.sy

    def click_wait(self, xy, change, settle=None, quiet=150, limit=6000, button='L', required=True):
        """Click, then wait as act() does."""
        return self.act(lambda: self.click(xy[0], xy[1], button), change, settle, quiet, limit, at=xy,
                        required=required)

    def act(self, action, change, settle=None, quiet=150, limit=6000, at=None, step=5, required=True):
        """Run action(), then run until the region `change` differs from before it and the region `settle` (default:
        the same) has stayed unchanged for `quiet` ticks. The pointer's place before and after (at) is left out.
        Returns the ticks run, or None when `change` did not change and required is false."""
        settle = settle or change
        cur = (self.pointer(),) + ((tuple(at),) if at else ())
        before = self.box(change, cur)
        action()
        xy = at
        t0 = self.m.tick
        state = {'changed': self.box(change, cur) != before, 'last': self.box(settle, cur), 'at': self.m.tick}

        def done():
            if self.m.tick - state.get('probe', -step) < step:
                return False
            state['probe'] = self.m.tick
            if not state['changed']:
                state['changed'] = self.box(change, cur) != before
                if state['changed']:
                    state['at'] = self.m.tick
                return False
            h = self.box(settle, cur)
            if h != state['last']:
                state['last'], state['at'] = h, self.m.tick
            return self.m.tick - state['at'] >= quiet

        self._run(lambda: done() or self.m.tick - t0 >= limit)
        if not state['changed']:
            if not required:
                return None
            self.shot('nochange')
            raise SystemExit('%s: action at %s changed nothing in %s within %d ticks (tick %d)'
                             % (self.name, xy, change, limit, self.m.tick))
        return self.m.tick - t0

    # ---- input --------------------------------------------------------------------------------------------------

    def emit(self, text, ends=False):
        """One replay event without its tick ('click 130 178', 'press esc', 'type "Ann"'), delivered at the next
        tick; returns after its last part has been delivered. ends: the input may end the program (a button press
        that quits to DOS before its release is due), which then stops the run without an error."""
        t = self.m.tick + 1
        words = shlex.split(text, posix=True)
        evs = list(rp._expand(t, words[0], words[1:], len(self.lines)))
        for tick, kind, args in evs:
            self.s.events.append((tick, len(self.s.events), kind, args))
        self.lines.append('@%d %s' % (t, text))
        last = max(e[0] for e in evs)
        self._run(lambda: self.m.tick >= last or (ends and self.m.halted))

    def click(self, x, y, button='L', gap=None, ends=False):
        self.emit('click %d %d %s' % (x, y, button) + (' %d' % gap if gap else ''), ends)

    def press(self, key, hold=None):
        self.emit('press %s' % key + (' %d' % hold if hold else ''))

    def type(self, text):
        self.emit('type "%s"' % text.replace('\n', '\\n'))

    def mouse(self, x, y, buttons='-'):
        self.emit('mouse %d %d %s' % (x, y, buttons))

    def mark(self, name):
        self.emit('mark %s' % name)

    def comment(self, text):
        self.lines.append('# ' + text)

    # ---- state --------------------------------------------------------------------------------------------------

    def read(self, seg, off, n):
        return self.m.read(seg, off, n)

    def load_seg(self, program):
        """Load segment of the program most recently started under this name (DOS EXEC)."""
        for name, _psp, seg, _sha in reversed(self.s.dos.programs):
            if name.upper().endswith(program.upper()):
                return seg
        return None

    def screen(self):
        return self.s.screen()

    def text(self):
        kind, data = self.s.screen()
        if kind != 'T':
            return ''
        cells = data[1:]
        return '\n'.join(bytes(cells[r * 160 + c * 2] for c in range(80)).decode('cp437').rstrip()
                         for r in range(25)).rstrip()

    def shot(self, label):
        """Save the screen as build/autoplay/<scenario>/NN_<label>.png (doubled), or .txt in text mode."""
        if not self.shots:
            return None
        self.nshot += 1
        base = os.path.join(self.out, '%02d_%s' % (self.nshot, label))
        if self.s.screen()[0] == 'T':
            with open(base + '.txt', 'w', encoding='utf-8') as f:
                f.write(self.text() + '\n')
            return base + '.txt'
        data, dac = self.pixels()
        rows = [data[y * 320:(y + 1) * 320] for y in range(200)]
        big = b''.join(bytes(b for p in r for b in (p, p)) * 2 for r in rows)
        oracle.png(base + '.png', big, 640, 400, dac)
        return base + '.png'

    # ---- end ----------------------------------------------------------------------------------------------------

    def finish(self, path, comment=()):
        """Stop at a tick start, write the replay and the hashes of this run; return the replay text."""
        if not self.m.halted:
            t_end = self.m.tick + 1
            self._run(lambda: self.m.tick >= t_end)
        self.s.flush_opl()
        top = ['EOBREPLAY 1'] + ['# ' + c for c in comment] + self.header
        # a run that ended in DOS halted inside its last tick: end one tick later, so a replay run gets there too
        end = self.m.tick + (1 if self.m.halted else 0)
        text = '\n'.join(top + self.lines + ['end   @%d' % end]) + '\n'
        self.s.r = rp.parse(text)
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        with open(path, 'w', encoding='utf-8', newline='\n') as f:
            f.write(text)
        with open(os.path.join(self.out, self.name + '.hashes'), 'w', encoding='utf-8', newline='\n') as f:
            f.write(self.s.hashes())
        self.s.close()
        return text


def load_scenario(arg):
    path = arg if os.path.exists(arg) else os.path.join(HERE, 'scenarios', arg + '.py')
    spec = importlib.util.spec_from_file_location('scenario_' + os.path.splitext(os.path.basename(path))[0], path)
    mod = importlib.util.module_from_spec(spec)
    sys.path.insert(0, os.path.dirname(path))
    spec.loader.exec_module(mod)
    return os.path.splitext(os.path.basename(path))[0], mod


def verify(path, live_hashes):
    r = rp.load(path)
    out = os.path.join(oracle.BUILD, 'autoplay', 'verify-' + os.path.splitext(os.path.basename(path))[0])
    s = oracle.session_class(r)(r, oracle.game_dir_for(r.game), out, quiet=True)
    fatal = s.run()
    s.close()
    if fatal:
        return 'FATAL %s' % fatal
    again = s.hashes()
    if again == live_hashes:
        return None
    a, b = live_hashes.splitlines(), again.splitlines()
    k = next((i for i in range(min(len(a), len(b))) if a[i] != b[i]), min(len(a), len(b)))
    return 'hashes differ at line %d: %r / %r' % (k + 1, a[k] if k < len(a) else None, b[k] if k < len(b) else None)


def main(argv):
    pos, o = oracle.opts(argv, ('--verify', '--no-shots'), ('--out',))
    if not pos:
        print(__doc__)
        return 2
    name, mod = load_scenario(pos[0])
    out_dir = os.path.join(oracle.BUILD, 'autoplay', name)
    path = o.get('--out', [os.path.join(ROOT, 'tests', 'replays', name + '.txt')])[0]
    p = Player(name, mod.HEADER, out_dir, shots='--no-shots' not in o)
    try:
        mod.play(p)
    finally:
        if p.lines:
            p.finish(path, getattr(mod, 'COMMENT', ()))
    with open(os.path.join(out_dir, name + '.hashes'), encoding='utf-8') as f:
        live = f.read()
    print('%s: %d events, end tick %d, %.1f virtual s, %d distinct frames, halted=%s -> %s' % (
        name, len(p.lines), p.m.tick, p.m.now / p.m.ips, p.s.frame_count, p.m.halted, path))
    if '--verify' in o:
        err = verify(path, live)
        print('verify: %s' % (err or 'same hashes from power-on'))
        return 1 if err else 0
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
