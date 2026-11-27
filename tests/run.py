# SPDX-License-Identifier: GPL-3.0-or-later
"""Test runner (docs/91-phase0.md WP10).

Usage: python -I tests/run.py [--target oracle] [--update] [--unit-only] [--no-unit] [--rebuild] [--dec] [--port]
                              [--inspect] [--automap]
                              [--rebuilt BUILD] [--expect BUILD] [-j N] [replay names...]
  1. Unit tests: tests/unit/test_*.py (unittest) and the hygiene check over the whole tree (tools/check_tree.py --all).
  --rebuild: suite 'rebuild' instead of the replays (docs/96-phase2.md Y1): every buildable program is generated
     from the database, assembled, linked and compared with the original (tools/build/build.py --check).
  --dec: suite 'dec' instead of the replays (docs/97-phase3.md Z1, Z4, Z5): every buildable program is built with
     its C modules and the library's own objects and compared with the original (tools/build/build.py --dec), and
     the C passes tools/dec/lint.py --host and agrees with the database's names (tools/dec/names.py check).
  --port: suite 'port' instead of the replays (docs/98-phase4.md N1, N2, N4-N6): the native programs are built
     (tools/port/build.py), the residue table is checked (tools/port/status.py --check), and each EOB1/EOB2 replay
     on the VGA path (or the named ones) is checked against the oracle's schedule (tools/port/check.py; -j N at a
     time, default 1); without names, each EOB3 (AESOP) replay's native VM against the oracle's VM trace too
     (tools/aesop/check.py --suite, docs/99-phase5.md Q3), and each cut-scene's native player against CINE.EXE
     (tools/aesop/cine_check.py --suite, Q6).
  --inspect: suite 'inspect' (docs/9a-phase6.md A1): the native programs and the VM are built, and every replay of
     the port and AESOP suites (or the named ones) runs on both sides with the inspector's views at each mark,
     compared with the oracle's (tools/inspect/check.py; -j N); then (A2) every level's automap model against
     tests/golden/automap/ and the replay consistency check over those views (tools/inspect/levels.py); then (A3,
     A4, without named replays) the automap's scripted UI tests and save-slot sidecars (tools/inspect/automap_ui.py).
  --automap: with --port or --inspect, every native run has the automap exercised (EOB_AUTOMAP_TEST=5: opened,
     drawn with every layer and closed every 5 frames, src/automap/), and must still pass unchanged
     (docs/9a-phase6.md A6).
  --rebuilt BUILD: the replays run with the programs tools/build/build.py built under BUILD (build/asm) in place of
     the originals they were built from (oracle.py run --rebuilt, docs/96-phase2.md WP5), against the same golden
     hashes; output in build/tests/<target>-<BUILD's directory name>/<name>/ (build/tests/oracle-asm-pad16/ ...).
  --expect BUILD: compare with the hashes an earlier --rebuilt BUILD run wrote instead of the golden ones (a padded
     build against its timing twin, docs/96-phase2.md WP7: --rebuilt build/asm-pad16 --expect build/asm-twin16).
  2. Replays: every tests/replays/*.txt (or the named ones) runs on the target, and its hash stream is compared with
     tests/golden/<name>.hashes. The game comes from the user's installation (tests/local.cfg [paths] or EOB_<GAME>,
     see tests/local.cfg.example), checked and copied by tools/gamedir.py; a replay whose game is not configured is
     skipped, not failed.
  --update writes the golden files from this run instead of comparing (review the diff before committing).
  Targets: oracle (tools/oracle, the original executables under HLE) is the only one in Phase 0; the rebuilt programs
  join in Phase 2. Replays run as separate processes, -j at a time (default: half the CPUs). Output goes to
  build/tests/<target>/<name>/.
Exit status 0 when everything passed (skips allowed), 1 otherwise.
"""
import glob, json, os, subprocess, sys, unittest
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path[:0] = [HERE, os.path.join(ROOT, 'tools'), os.path.join(ROOT, 'tools', 'oracle')]
import localcfg  # noqa: E402
import replay as rp  # noqa: E402

REPLAYS = os.path.join(HERE, 'replays')
GOLDEN = os.path.join(HERE, 'golden')
TARGETS = {'oracle': os.path.join(ROOT, 'tools', 'oracle', 'oracle.py')}


def unit_tests():
    suite = unittest.defaultTestLoader.discover(os.path.join(HERE, 'unit'), top_level_dir=os.path.join(HERE, 'unit'))
    ok = unittest.TextTestRunner(verbosity=1).run(suite).wasSuccessful()
    rc = subprocess.run([sys.executable, '-I', os.path.join(ROOT, 'tools', 'check_tree.py'), '--all']).returncode
    return ok and rc == 0


def first_difference(want, got):
    """Human-readable first difference between two hash streams."""
    a, b = want.splitlines(), got.splitlines()
    for k, (x, y) in enumerate(zip(a, b)):
        if x != y:
            if k == 1:
                return 'the replay file changed since the golden hashes were made (rerun with --update)'
            return 'line %d: expected %r, got %r' % (k + 1, x, y)
    return 'expected %d lines, got %d' % (len(a), len(b))


REPLAY_TIMEOUT = 900                   # seconds; the longest replay takes a few minutes


def out_dir(target, name, rebuilt=None):
    return os.path.join(ROOT, 'build', 'tests', target + ('-' + os.path.basename(rebuilt) if rebuilt else ''), name)


def run_replay(path, target, update, rebuilt=None, expect=None):
    name = os.path.splitext(os.path.basename(path))[0]
    r = rp.load(path)
    game = r.game.split('-')[0]
    src = localcfg.path(game)
    if not src or not os.path.isdir(src):
        return name, 'SKIP', 'no installation configured for %s (tests/local.cfg [paths] %s)' % (game, game)
    out = out_dir(target, name, rebuilt)
    extra = ['--rebuilt', rebuilt] if rebuilt else []
    try:
        p = subprocess.run([sys.executable, '-I', TARGETS[target], 'run', path, '--quiet', '--out', out] + extra,
                           capture_output=True, text=True, timeout=REPLAY_TIMEOUT)
    except subprocess.TimeoutExpired:
        return name, 'FAIL', 'no end after %d s (a hang: tools/oracle/lockstep.py --tail shows where)' % REPLAY_TIMEOUT
    got_path = os.path.join(out, name + '.hashes')
    if p.returncode or not os.path.exists(got_path):
        return name, 'FAIL', (p.stdout + p.stderr).strip().splitlines()[-1:] or ['exit status %d' % p.returncode]
    got = open(got_path, encoding='utf-8').read()
    golden = os.path.join(out_dir(target, name, expect) if expect else GOLDEN, name + '.hashes')
    if update:
        with open(golden, 'w', encoding='utf-8', newline='\n') as f:
            f.write(got)
        return name, 'UPDATED', golden
    if not os.path.exists(golden):
        if expect:
            return name, 'FAIL', 'no %s (run --rebuilt %s first)' % (golden, expect)
        return name, 'FAIL', 'no golden file %s (run with --update to create it)' % golden
    want = open(golden, encoding='utf-8').read()
    if want == got:
        used = ''
        if rebuilt:
            with open(os.path.join(out, 'report.json'), encoding='utf-8') as fh:
                used = ', rebuilt: ' + (' '.join(sorted(json.load(fh).get('used', {}))) or 'none')
        return name, 'PASS', '%d records%s' % (len(got.splitlines()) - 3, used)
    return name, 'FAIL', first_difference(want, got)


def opts(argv, flags, values):
    """(positional args, {option: [values]}); kept here so the runner never imports Unicorn (licence, see 90 §3)."""
    pos, o = [], {}
    it = iter(argv)
    for a in it:
        if a in flags:
            o[a] = []
        elif a in values:
            o.setdefault(a, []).append(next(it))
        else:
            pos.append(a)
    return pos, o


def main(argv):
    pos, o = opts(argv, ('--update', '--unit-only', '--no-unit', '--rebuild', '--dec', '--port', '--inspect',
                         '--automap'), ('--target', '-j', '--rebuilt', '--expect'))
    if '--automap' in o:                # read by tools/port/check.py and tools/aesop/check.py
        os.environ['EOB_AUTOMAP_TEST'] = '5'
    target = o.get('--target', ['oracle'])[0]
    if target not in TARGETS:
        print('unknown target %s (have: %s)' % (target, ', '.join(TARGETS)))
        return 2
    ok = True
    if '--no-unit' not in o:
        ok = unit_tests()
    if '--unit-only' in o:
        return 0 if ok else 1
    if '--rebuild' in o:
        rc = subprocess.run([sys.executable, '-I', os.path.join(ROOT, 'tools', 'build', 'build.py'), '--check']
                            + pos).returncode
        return 0 if ok and rc == 0 else 1
    if '--dec' in o:
        rc = subprocess.run([sys.executable, '-I', os.path.join(ROOT, 'tools', 'build', 'build.py'), '--dec']
                            + pos).returncode
        rc2 = subprocess.run([sys.executable, '-I', os.path.join(ROOT, 'tools', 'dec', 'lint.py'), '--host']).returncode
        rc3 = subprocess.run([sys.executable, '-I', os.path.join(ROOT, 'tools', 'dec', 'names.py'), 'check']).returncode
        return 0 if ok and rc == 0 and rc2 == 0 and rc3 == 0 else 1
    if '--port' in o:
        port = os.path.join(ROOT, 'tools', 'port')
        rc = subprocess.run([sys.executable, '-I', os.path.join(port, 'build.py')]).returncode
        rc2 = subprocess.run([sys.executable, '-I', os.path.join(port, 'status.py'), '--check']).returncode
        jobs = o.get('-j', ['1'])[0]
        rc3 = subprocess.run([sys.executable, '-I', os.path.join(port, 'check.py'), '-j', jobs]
                             + ([os.path.join(REPLAYS, n + '.txt') for n in pos] or ['--suite'])).returncode
        rc4 = 0 if pos else subprocess.run([sys.executable, '-I', os.path.join(ROOT, 'tools', 'aesop', 'check.py'),
                                            '--suite', '-j', jobs]).returncode
        rc5 = 0 if pos else subprocess.run([sys.executable, '-I', os.path.join(ROOT, 'tools', 'aesop', 'cine_check.py'),
                                            '--suite', '-j', jobs]).returncode
        return 0 if ok and rc == 0 and rc2 == 0 and rc3 == 0 and rc4 == 0 and rc5 == 0 else 1
    if '--inspect' in o:
        rc = subprocess.run([sys.executable, '-I', os.path.join(ROOT, 'tools', 'port', 'build.py')]).returncode
        rc2 = subprocess.run([sys.executable, '-I', os.path.join(ROOT, 'tools', 'aesop', 'vm.py'), 'build']).returncode
        rc3 = subprocess.run([sys.executable, '-I', os.path.join(ROOT, 'tools', 'inspect', 'check.py'),
                              '-j', o.get('-j', ['1'])[0]]
                             + ([os.path.join(REPLAYS, n + '.txt') for n in pos] or ['--suite'])).returncode
        levels = os.path.join(ROOT, 'tools', 'inspect', 'levels.py')
        rc4 = subprocess.run([sys.executable, '-I', levels]).returncode
        rc5 = subprocess.run([sys.executable, '-I', levels, '--replays']).returncode
        rc6 = 0 if pos else subprocess.run([sys.executable, '-I', os.path.join(ROOT, 'tools', 'inspect',
                                                                              'automap_ui.py')]).returncode
        return 0 if ok and rc == 0 and rc2 == 0 and rc3 == 0 and rc4 == 0 and rc5 == 0 and rc6 == 0 else 1
    paths = sorted(glob.glob(os.path.join(REPLAYS, '*.txt')))
    if pos:
        paths = [p for p in paths if os.path.splitext(os.path.basename(p))[0] in pos]
    jobs = int(o.get('-j', [str(max(1, (os.cpu_count() or 2) // 2))])[0])
    with ThreadPoolExecutor(jobs) as ex:
        rebuilt = os.path.abspath(o['--rebuilt'][0]) if '--rebuilt' in o else None
        expect = os.path.abspath(o['--expect'][0]) if '--expect' in o else None
        if rebuilt and '--update' in o or expect and '--update' in o:
            print('--update writes golden files from the originals only')
            return 2
        results = list(ex.map(lambda p: run_replay(p, target, '--update' in o, rebuilt, expect), paths))
    for name, status, detail in results:
        print('%-8s %-24s %s' % (status, name, detail if isinstance(detail, str) else ' '.join(detail)))
        ok = ok and status != 'FAIL'
    print('%d replays: %s' % (len(results), ', '.join('%d %s' % (sum(1 for r in results if r[1] == s), s.lower())
                                                       for s in ('PASS', 'FAIL', 'SKIP', 'UPDATED')
                                                       if any(r[1] == s for r in results))))
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
