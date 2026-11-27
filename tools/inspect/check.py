# SPDX-License-Identifier: GPL-3.0-or-later
"""The inspector's parity check (docs/9a-phase6.md exit criterion A1, WP3).

Usage: python -I tools/inspect/check.py REPLAY... | --suite [--out DIR] [--reuse] [-j N]

EOB1 and EOB2: each replay runs as tools/port/check.py runs it (the oracle with the schedule recorder, the native host
on the schedule), both writing the inspector's views at every mark: the oracle's read from its memory by
tools/inspect/views.py, the host's by src/inspect/inspect.c (--inspect-out). The views must be equal line for line,
and the port check's digests too. EOB3 (a replay that runs AESOP.EXE): the 32-bit oracle with its VM trace, its
views read from RTOBJECT's objects by the classes' exported names (views.views3); the native VM (vmrun) on the
oracle's inputs, its views by src/inspect/inspect3.c (tools/aesop/check.py --inspect). --suite: the port suite
(tools/port/check.py port_replays) and the AESOP replays. --reuse keeps an oracle run that already has its views.
Default DIR: build/inspect/check.
"""
import os, subprocess, sys
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, '..', '..'))
sys.path[:0] = [os.path.join(ROOT, 'tools', 'port')]
import check as port_check  # noqa: E402


def is_aesop(path):
    with open(path, encoding='utf-8') as f:
        return any(x.split()[:2] == ['run', 'AESOP.EXE'] for x in f)


def aesop_replays():
    import glob
    return [p for p in sorted(glob.glob(os.path.join(ROOT, 'tests', 'replays', 'eob3-*.txt'))) if is_aesop(p)]


def check3(path, base, reuse):
    """an EOB3 replay: the oracle with EOB_INSPECT and its VM trace, then tools/aesop/check.py --inspect"""
    name = os.path.splitext(os.path.basename(path))[0]
    out = os.path.join(base, name)
    if not (reuse and all(os.path.exists(os.path.join(out, f)) for f in ('inspect.txt', 'vmtrace.txt'))):
        r = subprocess.run([sys.executable, '-I', os.path.join(ROOT, 'tools', 'oracle', 'oracle.py'), 'run', path,
                            '--vm-trace', '--quiet', '--out', out], env=dict(os.environ, EOB_INSPECT='1'),
                           capture_output=True, text=True)
        if r.returncode:
            print('%s: the oracle failed (%d)' % (name, r.returncode))
            return False
    r = subprocess.run([sys.executable, '-I', os.path.join(ROOT, 'tools', 'aesop', 'check.py'), out, '--inspect'],
                       capture_output=True, text=True)
    lines = r.stdout.strip().splitlines()
    ok = r.returncode == 0
    print('%s: %s' % (name, 'EQUAL' if ok else 'DIFFERS'))
    for l in lines[-4:] if ok else lines[-16:]:
        print('  ' + l)
    return ok


def main(argv):
    paths, base, reuse, jobs = [], os.path.join(ROOT, 'build', 'inspect', 'check'), False, 1
    it = iter(argv)
    for a in it:
        if a == '--out':
            base = next(it)
        elif a == '--reuse':
            reuse = True
        elif a == '--suite':
            paths += port_check.port_replays() + aesop_replays()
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
        results = list(ex.map(lambda p: check3(p, base, reuse) if is_aesop(p) else
                              port_check.check(p, base, 1, reuse, False, inspect=True), paths))
    bad = [p for p, ok in zip(paths, results) if not ok]
    print('%d replays: %d equal, %d differ%s' % (len(paths), len(paths) - len(bad), len(bad),
                                                 ''.join(' ' + os.path.basename(p) for p in bad)))
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
