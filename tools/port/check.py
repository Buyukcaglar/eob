# SPDX-License-Identifier: GPL-3.0-or-later
"""The check against the oracle (docs/98-phase4.md section 4.6, WP8; exit criterion N4).

Usage: python -I tools/port/check.py REPLAY... | --suite [--out DIR] [--stride N] [--reuse] [--log] [-j N]

For each replay (tests/replays/*.txt): the oracle runs the original with the schedule recorder
(tools/oracle/oracle.py run --schedule: DIR/<name>/oracle/<name>.sched and .digests); the native host replays the
schedule (--schedule, src/platform/pc/replay.c) and writes its own digests (DIR/<name>/native.digests); the two
are compared line by line: the game state at every IRQ0 (stride N), the OPL stream, the frame at every mark, the
count of sync events at the end. The first difference is named (the IRQ0's index, the sync event, the tick, which
digest). The files the two runs leave in their writable overlays (saves, LEVELS.TMP, preferences) must be equal byte
for byte: a save the native program writes is the original's (N6). --suite checks the replays of suite `port`
(port_replays: EOB1's and EOB2's on the VGA path). -j runs N replays at a time (default 1). --reuse keeps an oracle
schedule already recorded for the same replay. Default DIR: build/port/check.
"""
import glob, os, subprocess, sys
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, '..', '..'))
sys.path[:0] = [HERE, os.path.join(ROOT, 'tools', 'oracle'), os.path.join(ROOT, 'tests')]
import replay as rp  # noqa: E402
import run  # noqa: E402


# replays of the two games that leave the native build's scope (docs/98-phase4.md section 2): EOB2's SETUP.EXE (the
# other graphics drivers joined in Phase 8, docs/9c-phase8.md E2)
NOT_PORTED = ('-setup',)


def port_replays():
    out = []
    for p in sorted(glob.glob(os.path.join(ROOT, 'tests', 'replays', '*.txt'))):
        name = os.path.splitext(os.path.basename(p))[0]
        if name.split('-')[0] in ('eob1', 'eob2') and not name.endswith(NOT_PORTED):
            out.append(p)
    return out


def read(path):
    if not os.path.exists(path):
        return []
    with open(path, encoding='utf-8') as fh:
        return [l.rstrip('\n') for l in fh if l.strip() and not l.startswith('#')]


def after_last_event(lines):
    """The lines without the state digests of the IRQ0s after the oracle's last sync event (sync count = E's): the
    oracle takes those where its run stops, in the middle of the program's work (a level loading through DOS reads),
    the native program at its next sync event, which the schedule does not have. Marks stay."""
    end = lines[-1].split() if lines else []
    if len(end) != 2 or end[0] != 'E':
        return lines, 0
    keep = [l for l in lines if not (l.startswith('I ') and l.split()[2] == end[1])]
    return keep, len(lines) - len(keep)


# Known differences of a mark's frame: (replay, mark): (oracle's hash, native's hash, why). Both hashes are pinned,
# so any other change still differs. eob2-ega's loaded: 98 bytes at A000:FC95-FCFF, EGA tiles past the level's
# VCN count that loadVcnData converts from page7Buf beyond its 0B98Ch bytes of data, stale heap contents there that
# depend on Turbo C++'s free list (its free blocks' links and order, not kept by the host's heap); the level never
# draws those tiles, the visible page and every state digest are equal (docs/9c-phase8.md section 4.3).
KNOWN_MARKS = {
    ('eob2-ega', 'loaded'): ('6bbb1c56f79fcc877ff9248e8fe196540f34d481', 'f3560d9a4aab966f7cd947563b94865d3ac2199e',
                             'off-screen EGA tiles from stale heap bytes'),
}


def compare(native, oracle, name=''):
    """(ok, [lines]) for two EOBDIGEST 1 files."""
    a, g = read(native), read(oracle)
    out = []
    if not a or a[0] != 'EOBDIGEST 1':
        return False, ['native digests missing or malformed: %s' % native]
    a, _ = after_last_event(a)
    g, tail = after_last_event(g)
    if tail:
        out.append('left out: %d state digests after the last sync event of the oracle' % tail)
    for i in range(1, min(len(a), len(g))):
        fa, fg = a[i].split(), g[i].split()
        k = KNOWN_MARKS.get((name, fg[1])) if fg[0] == 'K' and len(fg) == 3 else None
        if k and fa[:2] == fg[:2] and (fg[2], fa[2]) == k[:2]:
            a[i] = g[i]
            out.append('known difference at mark %s: %s' % (fg[1], k[2]))
    n = min(len(a), len(g))
    for i in range(1, n):
        if a[i] != g[i]:
            fa, fg = a[i].split(), g[i].split()
            what = []
            if fa[0] == fg[0] == 'I' and len(fa) == len(fg) == 6:
                for k, label in ((1, 'irq0'), (2, 'sync'), (3, 'tick'), (4, 'state'), (5, 'opl')):
                    if fa[k] != fg[k]:
                        what.append(label)
            elif fa[0] == fg[0] == 'K':
                what.append('frame at mark %s' % fg[1])
            else:
                what.append('record')
            out.append('first difference at line %d (%s):' % (i + 1, ', '.join(what)))
            out.append('  oracle %s' % g[i])
            out.append('  native %s' % a[i])
            if i > 1:
                out.append('  last equal: %s' % g[i - 1])
            return False, out
    if len(a) != len(g):
        out.append('native has %d lines, the oracle %d; the first %d are equal' % (len(a), len(g), n))
        out.append('  oracle next: %s' % (g[n] if n < len(g) else '-'))
        out.append('  native next: %s' % (a[n] if n < len(a) else '-'))
        return False, out
    marks = sum(1 for l in g if l.startswith('K '))
    irqs = sum(1 for l in g if l.startswith('I '))
    out.append('equal: %d state digests, %d marks, %s' % (irqs, marks, g[-1]))
    return True, out


def compare_views(native, oracle):
    """(ok, [lines]) for two EOBINSPECT 1 files: the first line that differs, under its mark"""
    a, g = read(native), read(oracle)
    if not a or a[0] != 'EOBINSPECT 1':
        return False, ['native views missing or malformed: %s' % native]
    if not g or g[0] != 'EOBINSPECT 1':
        return False, ['oracle views missing or malformed: %s' % oracle]
    mark = '-'
    for i in range(1, max(len(a), len(g))):
        la, lg = (a[i] if i < len(a) else '<end>'), (g[i] if i < len(g) else '<end>')
        if lg.startswith('mark '):
            mark = lg.split()[1]
        if la != lg:
            if la.startswith('row ') and lg.startswith('row '):
                ca, cg = la.split()[2:], lg.split()[2:]
                x = next(k for k in range(32) if ca[k] != cg[k])
                return False, ['views differ at mark %s, %s x %d: native %s, oracle %s'
                               % (mark, lg[:6], x, ca[x], cg[x])]
            return False, ['views differ at mark %s:' % mark, '  native: ' + la, '  oracle: ' + lg]
    return True, ['views equal at %d marks' % sum(1 for l in g if l.startswith('mark '))]


def overlay_files(d):
    out = {}
    if os.path.isdir(d):
        for n in os.listdir(d):
            with open(os.path.join(d, n), 'rb') as fh:
                out[n.upper()] = fh.read()
    return out


# The saves' far pointers are heap addresses that the load code rebuilds: compared as null or not, as in the state
# digests. EOB2's save: the slot's name (14h bytes), then the six characters; FINAL.SAV (slot -1) writes the 14h
# bytes before saveSlotNames in DGROUP (pointers and flags) as its name, which are left out. EOB1's saves come out
# byte for byte equal and are compared whole.
SAVE_PARTY = {'eob2': 0x14, 'eob3': 0x14}
SAVES = {'eob2': ('EOBDATA', 'FINAL.SAV'), 'eob3': ('CREATE.SAV',)}     # CHGEN's party: EOB2's save form


def masked(game, name, data):
    """the save's bytes with its pointer fields as 0 (null) or 1 (not)"""
    if game not in SAVE_PARTY or not name.upper().startswith(SAVES[game]):
        return data
    import importlib.util
    spec = importlib.util.spec_from_file_location('port_build', os.path.join(HERE, 'build.py'))
    pb = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(pb)
    size, ptrs = next((s, p) for n, s, p in pb.record_types(game) if n == 'EoBCharacter')
    b = bytearray(data)
    base = SAVE_PARTY[game]
    if name.upper() == 'FINAL.SAV':
        b[:base] = bytes(base)
    for i in range(6):
        for off in ptrs:
            o = base + i * size + off
            if o + 4 <= len(b):
                b[o:o + 4] = bytes((1 if any(b[o:o + 4]) else 0, 0, 0, 0))
    return bytes(b)


def compare_files(native_dir, oracle_dir, game=''):
    """(ok, [lines]): the files of the two writable overlays"""
    a, g = overlay_files(native_dir), overlay_files(oracle_dir)
    lines, ok = [], True
    for n in sorted(set(a) | set(g)):
        if n not in a or n not in g:
            ok = False
            lines.append('file %s only in the %s overlay' % (n, 'native' if n in a else 'oracle'))
        elif masked(game, n, a[n]) != masked(game, n, g[n]):
            ok = False
            x, y = masked(game, n, a[n]), masked(game, n, g[n])
            k = next(i for i in range(min(len(x), len(y)) + 1) if i == min(len(x), len(y)) or x[i] != y[i])
            lines.append('file %s differs: %d and %d bytes, first at %#x' % (n, len(x), len(y), k))
    if ok:
        lines.append('files equal: %s' % (', '.join(sorted(g)) or 'none'))
    return ok, lines


def check(path, base, stride, reuse, log, inspect=False):
    """inspect: both runs also write the inspector's views at each mark (tools/inspect/check.py, docs/9a-phase6.md
    exit criterion A1): the oracle's (EOB_INSPECT, tools/oracle/schedule.py) to <name>.inspect, the host's
    (--inspect-out) to native.inspect; they are compared as the digests are."""
    name = os.path.splitext(os.path.basename(path))[0]
    r = rp.load(path)
    out = os.path.join(base, name)
    odir = os.path.join(out, 'oracle')
    sched = os.path.join(odir, name + '.sched')
    odig = os.path.join(odir, name + '.digests')
    oins = os.path.join(odir, name + '.inspect')
    if not (reuse and os.path.exists(sched) and os.path.exists(odig) and (not inspect or os.path.exists(oins))):
        env = dict(os.environ, EOB_INSPECT='1') if inspect else None
        rc = subprocess.run([sys.executable, '-I', os.path.join(ROOT, 'tools', 'oracle', 'oracle.py'), 'run', path,
                             '--out', odir, '--schedule', '--stride', str(stride), '--quiet'], env=env).returncode
        if rc:
            print('%s: the oracle failed (%d)' % (name, rc))
            return False
    cmd = run.host_command(r, os.path.join(out, 'native'))
    ndig = os.path.join(out, 'native.digests')
    cmd += ['--schedule', sched, '--digests', ndig, '--stride', str(stride)]
    nins = os.path.join(out, 'native.inspect')
    if inspect:
        cmd += ['--inspect-out', nins]
    if log:
        cmd.append('--log')
    if os.environ.get('EOB_AUTOMAP_TEST'):     # the automap exercised (docs/9a-phase6.md A6; tests/run.py --automap)
        cmd += ['--automap-test', os.environ['EOB_AUTOMAP_TEST']]
    with open(os.path.join(out, 'host.log'), 'w') as fh:
        rc = subprocess.run(cmd, stdout=fh, stderr=subprocess.STDOUT).returncode
    ok, lines = compare(ndig, odig, name)
    fok, flines = compare_files(os.path.join(out, 'native', 'overlay'), os.path.join(odir, 'overlay'),
                                  r.game.split('-')[0])
    ok, lines = ok and fok, lines + flines
    if inspect:
        iok, ilines = compare_views(nins, oins)
        ok, lines = ok and iok, lines + ilines
    print('%s: %s (host exit %d, log %s)' % (name, 'EQUAL' if ok and rc == 0 else 'DIFFERS', rc,
                                             os.path.relpath(os.path.join(out, 'host.log'), ROOT)))
    for l in lines:
        print('  ' + l)
    return ok and rc == 0


def main(argv):
    paths, base, stride, reuse, log, jobs = [], os.path.join(ROOT, 'build', 'port', 'check'), 1, False, False, 1
    it = iter(argv)
    for a in it:
        if a == '--out':
            base = next(it)
        elif a == '--stride':
            stride = int(next(it))
        elif a == '--reuse':
            reuse = True
        elif a == '--log':
            log = True
        elif a == '--suite':
            paths += port_replays()
        elif a == '-j':
            jobs = int(next(it))
        elif a.startswith('-'):
            print(__doc__)
            return 2
        else:
            paths.append(a)
    if not paths:
        print(__doc__)
        return 2
    with ThreadPoolExecutor(jobs) as ex:
        results = list(ex.map(lambda p: check(p, base, stride, reuse, log), paths))
    bad = [p for p, ok in zip(paths, results) if not ok]
    print('%d replays: %d equal, %d differ%s' % (len(paths), len(paths) - len(bad), len(bad),
                                                 ''.join(' ' + os.path.basename(p) for p in bad)))
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
