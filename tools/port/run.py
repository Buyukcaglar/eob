# SPDX-License-Identifier: GPL-3.0-or-later
"""Run a replay on the native build and compare it with the oracle (docs/98-phase4.md WP10, section 4.6).

Usage: python -I tools/port/run.py REPLAY [--out DIR] [--golden FILE] [--sync-cost N] [--log] [--window]
                                         [--frames DIR] [--host-arg ARG]...

The replay (tests/replays/*.txt, EOBREPLAY 1) becomes a flat event list (build/port/runs/<name>/events.txt: one line
per key byte group, mouse state and mark, at its tick, as the oracle injects them); the host (build/port/bin/<game>)
runs it headless in free mode and writes <name>.hashes (EOBHASHES 1: distinct frames, the OPL stream, marks). The
comparison with the golden record (tests/golden/<name>.hashes, the oracle's) reports:
  * marks: the frame at each mark, equal or not (the level the X3 replays check);
  * frames: the sequence of distinct frames without their ticks, and the first frame the native run lacks;
  * opl: the sequence of the OPL stream's rolling hashes without their ticks.
Ticks are not compared: free mode's time is not the original's instructions (the strict check is the schedule's).
"""
import os, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, '..', '..'))
sys.path[:0] = [os.path.join(ROOT, 'tools', 'oracle'), os.path.join(ROOT, 'tests')]
import replay as rp  # noqa: E402

WIN = sys.platform == 'win32'
WORK = {'eob1': 'eob1-1.7-cd', 'eob2': 'eob2-1.1-gog-en', 'eob3': 'eob3-gog-chargen'}


def events_text(r):
    out = []
    for tick, _seq, kind, args in r.events:
        if kind == 'key':
            updown, codes = args
            if updown == 'up':
                codes = [c if c == 0xE0 else c | 0x80 for c in codes]
            out.append('%d key %s' % (tick, ' '.join('%02x' % c for c in codes)))
        elif kind == 'mouse':
            out.append('%d mouse %d %d %d' % (tick, args[0], args[1], args[2]))
        elif kind == 'mark':
            out.append('%d mark %s' % (tick, args[0]))
    out.append('%d end' % r.end)
    return '\n'.join(out) + '\n'


def parse(path):
    """{'frames': [hash], 'opl': [hash], 'marks': [(name, frame)]}"""
    d = {'frames': [], 'opl': [], 'marks': []}
    if not os.path.exists(path):
        return d
    with open(path, encoding='utf-8') as fh:
        for line in fh:
            f = line.split()
            if len(f) >= 3 and f[0].startswith('@'):
                if f[1] == 'frame':
                    d['frames'].append(f[2])
                elif f[1] == 'opl':
                    d['opl'].append(f[2])
                elif f[1] == 'mark':
                    d['marks'].append((f[2], f[3] if len(f) > 3 else None))
    return d


def common_prefix(a, b):
    n = 0
    while n < len(a) and n < len(b) and a[n] == b[n]:
        n += 1
    return n


def compare(native, golden):
    a, g = parse(native), parse(golden)
    ok = True
    lines = []
    for (name, gf), nat in zip(g['marks'], a['marks'] + [(None, None)] * len(g['marks'])):
        same = nat[1] == gf
        lines.append('mark %-12s %s' % (name, 'equal' if same else 'DIFFERS (native %s, oracle %s)' % (nat[1], gf)))
    gset = set(g['frames'])
    missing = [h for h in g['frames'] if h not in set(a['frames'])]
    n = common_prefix(a['frames'], g['frames'])
    lines.append('frames: native %d, oracle %d distinct; first %d in the same order; %d of the oracle\'s missing%s' % (
        len(a['frames']), len(g['frames']), n, len(missing),
        (' (first: #%d %s)' % (g['frames'].index(missing[0]) + 1, missing[0])) if missing else ''))
    extra = [h for h in a['frames'] if h not in gset]
    lines.append('frames the oracle never showed: %d' % len(extra))
    m = common_prefix(a['opl'], g['opl'])
    lines.append('opl: native %d, oracle %d records; first %d equal' % (len(a['opl']), len(g['opl']), m))
    # free mode (docs/98 4.6): CPU-bound loops take no time here, so the sequences cannot be equal and a mark's
    # tick falls elsewhere in an animation; what must hold is that the native program shows no frame the oracle
    # never showed. Marks and missing frames are reported; the strict check is the schedule's (check.py).
    ok = not extra and bool(a['frames'])
    return ok, lines


def host_command(r, out):
    """The host's command line for replay r, its writable overlay (out/overlay) filled with the replay's seeds."""
    game = r.game.split('-')[0]
    os.makedirs(out, exist_ok=True)
    save = os.path.join(out, 'overlay')
    os.makedirs(save, exist_ok=True)
    for f in os.listdir(save):
        os.remove(os.path.join(save, f))
    if r.seed or r.seed_ref:
        import oracle
        oracle.write_seeds(r, save)
    # the one executable (docs/9b-phase7.md section 4.1); EOB3's 16-bit helper (CHGEN.EXE) runs on its Westwood
    # host, `--play eob3pc`; `--play eob3` is the AESOP VM's
    # EOB_EXE: another copy of the executable (an unpacked package, tools/port/package.py --check)
    exe = os.environ.get('EOB_EXE') or os.path.join(ROOT, 'build', 'port', 'bin', 'eob' + ('.exe' if WIN else ''))
    gamedir = os.path.join(ROOT, 'build', 'work', WORK[game])
    cmd = [exe, '--play', game + ('pc' if game == 'eob3' else ''), '--game', gamedir, '--save', save, '--program', r.run, '--clock', r.clock]
    if r.args:
        cmd += ['--args', r.args]
    if r.config.get('mouse', 'yes') == 'no':
        cmd.append('--nomouse')
    return cmd


def main(argv):
    if not argv or argv[0].startswith('-'):
        print(__doc__)
        return 2
    path = argv[0]
    out = golden = None
    extra = []
    window = False
    it = iter(argv[1:])
    for a in it:
        if a == '--out':
            out = next(it)
        elif a == '--golden':
            golden = next(it)
        elif a == '--sync-cost':
            extra += ['--sync-cost', next(it)]
        elif a == '--log':
            extra.append('--log')
        elif a == '--window':
            window = True
        elif a == '--frames':
            extra += ['--frames', next(it)]
        elif a == '--host-arg':             # passed on to the host as it is (--quicksave N, --rules ...)
            extra.append(next(it))
        else:
            raise SystemExit('run.py: unknown option %s' % a)
    name = os.path.splitext(os.path.basename(path))[0]
    r = rp.load(path)
    out = out or os.path.join(ROOT, 'build', 'port', 'runs', name)
    cmd = host_command(r, out)
    ev = os.path.join(out, 'events.txt')
    with open(ev, 'w', newline='\n') as fh:
        fh.write(events_text(r))
    hashes = os.path.join(out, name + '.hashes')
    cmd += ['--events', ev, '--hashes', hashes, '--shot', os.path.join(out, 'last.ppm')] + extra
    if not window:
        cmd.append('--headless')
    with open(os.path.join(out, 'host.log'), 'w') as log:
        rc = subprocess.run(cmd, stdout=log, stderr=subprocess.STDOUT).returncode
    print('%s: host exit %d (log %s)' % (name, rc, os.path.relpath(os.path.join(out, 'host.log'), ROOT)))
    golden = golden or os.path.join(ROOT, 'tests', 'golden', name + '.hashes')
    ok, lines = compare(hashes, golden)
    for l in lines:
        print('  ' + l)
    return 0 if ok and rc == 0 else 1


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
