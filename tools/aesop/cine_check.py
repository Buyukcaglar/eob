# SPDX-License-Identifier: GPL-3.0-or-later
"""The check of the native cut-scene player (derived/port/eob3/cine) against CINE.EXE on the oracle (docs/99-phase5.md
WP10, Q6).

    python tools/aesop/cine_check.py ORACLE_OUT SCENE [--context N]
    python tools/aesop/cine_check.py --suite [NAME...] [--reuse] [-j N]

ORACLE_OUT is the output directory of `tools/oracle/oracle.py run <eob3-cine replay>` (its cine.txt: the screen and
DAC at every music trigger, tools/oracle/cine.py). The native player runs the same scene of the work copy's GFF file
in src/aesop/cinerun.c (no screen, no sound; the oracle's clock with an infinitely fast CPU) and writes the same
records; the two must be equal line by line. Prints the first difference with context; exit status 0 when they agree.

--suite (suite 'port', Q6): every CINE replay in tests/replays (`run CINE.EXE`; or the named ones) runs on the oracle
into build/tests/port-cine/<name>/ (--reuse keeps an existing one), its hashes must equal tests/golden/<name>.hashes,
and then the check above; -j N replays at a time (default 1).
"""
import glob, os, subprocess, sys
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, os.path.join(ROOT, 'tools', 'port'))
import native  # noqa: E402

SRC = os.path.join(ROOT, 'src', 'aesop')
CINE = os.path.join(ROOT, 'derived', 'port', 'eob3', 'cine')
PC = os.path.join(ROOT, 'src', 'platform', 'pc')
EXE = os.path.join(ROOT, 'build', 'aesop', 'cinerun' + ('.exe' if os.name == 'nt' else ''))
WORK = os.path.join(ROOT, 'build', 'work', 'eob3-gog')
SUITE_OUT = os.path.join(ROOT, 'build', 'tests', 'port-cine')
GFF = {1: 'INTRO.GFF', 2: 'LICH.GFF', 3: 'DARK.GFF', 4: 'FINALE.GFF'}


def build():
    srcs = [os.path.join(SRC, 'cinerun.c'), os.path.join(SRC, 'music.c'), os.path.join(CINE, 'cine.c'),
            os.path.join(PC, 'sha1.c')]
    deps = srcs + [os.path.join(SRC, 'music.h'), os.path.join(CINE, 'cine.h'), os.path.join(PC, 'pc.h')]
    if os.path.exists(EXE) and all(os.path.getmtime(s) <= os.path.getmtime(EXE) for s in deps):
        return EXE
    os.makedirs(os.path.dirname(EXE), exist_ok=True)
    native.compile_exe(srcs, EXE, ['-O2', '-g', '-Wall', '-Wextra', '-Wno-unused-parameter', '-I' + SRC, '-I' + CINE,
                                   '-I' + PC])
    return EXE


def check(oracle_out, scene, context=4):
    """(ok, report lines)"""
    trace = os.path.join(oracle_out, 'cine-native.txt')
    r = subprocess.run([build(), os.path.join(WORK, GFF[scene]), str(scene), trace], capture_output=True, text=True)
    with open(os.path.join(oracle_out, 'cine.txt'), encoding='utf-8') as f:
        a = f.read().splitlines()
    b = []
    if os.path.exists(trace):
        with open(trace, encoding='utf-8') as f:
            b = f.read().splitlines()
    err = [x for x in (r.stderr or '').splitlines() if x]
    for i in range(max(len(a), len(b))):
        x = a[i] if i < len(a) else '(end)'
        y = b[i] if i < len(b) else '(end)'
        if x != y:
            out = ['line %d differs (oracle | native):' % (i + 1)]
            for k in range(max(0, i - context), min(max(len(a), len(b)), i + context + 1)):
                out.append('%s %-50s | %s' % ('>' if k == i else ' ', a[k] if k < len(a) else '(end)',
                                              b[k] if k < len(b) else '(end)'))
            return False, out + err
    if r.returncode:
        return False, ['native player exit status %d' % r.returncode] + err
    triggers = sum(1 for x in a if x.startswith('T '))
    return True, ['%d records equal (%d triggers and the end)' % (len(a) - 1, triggers)]


def cine_replays(names):
    out = []
    for path in sorted(glob.glob(os.path.join(ROOT, 'tests', 'replays', '*.txt'))):
        name = os.path.splitext(os.path.basename(path))[0]
        with open(path, encoding='utf-8') as f:
            run = [x.split() for x in f if x.split()[:2] == ['run', 'CINE.EXE']]
        if run and (not names or name in names):
            out.append((name, path, int(run[0][2])))
    return out


def suite_one(name, path, scene, reuse):
    out = os.path.join(SUITE_OUT, name)
    hashes = os.path.join(out, name + '.hashes')
    if not (reuse and os.path.exists(os.path.join(out, 'cine.txt')) and os.path.exists(hashes)):
        r = subprocess.run([sys.executable, '-I', os.path.join(ROOT, 'tools', 'oracle', 'oracle.py'), 'run', path,
                            '--out', out], capture_output=True, text=True)
        if r.returncode or not os.path.exists(hashes):
            return name, False, 'oracle run failed: ' + (r.stderr or r.stdout).strip()[-300:]
    with open(hashes, 'rb') as f, open(os.path.join(ROOT, 'tests', 'golden', name + '.hashes'), 'rb') as g:
        if f.read() != g.read():
            return name, False, 'the oracle run differs from tests/golden/%s.hashes' % name
    ok, lines = check(out, scene)
    return name, ok, lines[0] if ok else '\n'.join(lines)


def suite(argv):
    reuse = '--reuse' in argv
    jobs = int(argv[argv.index('-j') + 1]) if '-j' in argv else 1
    names = [a for i, a in enumerate(argv) if not a.startswith('-') and (i == 0 or argv[i - 1] != '-j')]
    replays = cine_replays(names)
    build()                                         # once, before the parallel runs
    with ThreadPoolExecutor(jobs) as ex:
        results = list(ex.map(lambda r: suite_one(r[0], r[1], r[2], reuse), replays))
    for name, ok, detail in results:
        print('%-5s %-20s %s' % ('PASS' if ok else 'FAIL', name, detail))
    bad = sum(1 for r in results if not r[1])
    print('%d CINE replays: %d pass, %d fail' % (len(results), len(results) - bad, bad))
    return 1 if bad or not results else 0


def main(argv):
    if not argv:
        raise SystemExit(__doc__)
    if argv[0] == '--suite':
        return suite(argv[1:])
    if len(argv) < 2:
        raise SystemExit(__doc__)
    context = int(argv[argv.index('--context') + 1]) if '--context' in argv else 4
    ok, lines = check(argv[0], int(argv[1]), context)
    print('\n'.join(lines))
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
