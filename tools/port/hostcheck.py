# SPDX-License-Identifier: GPL-3.0-or-later
"""The native build and its checks on this host, against the oracle's records of another machine
(docs/9d-phase10.md section 4.5; exit criteria X1-X5; docs/98-phase4.md N7; docs/99-phase5.md Q8).

Usage: python3 -I tools/port/hostcheck.py [--bundle FILE] [-j N] [--steps A,B,...] [--skip A,B,...] [--out FILE]
                                          [--list] [replay names...]
  --bundle FILE  unpack the records bundle first (tools/port/bundle.py wrote it on the machine that ran the
                 oracle): the games' working copies, the oracle's records, the host's external sources. Without it
                 the records must be in build/ already.
  -j N           replays at a time (default: half the processors).
  --steps        only these steps; --skip: all but these; --list prints the steps and stops.
  --out FILE     the result file (default build/hostcheck/result.txt): the host's line and every step's output
                 and `<STEP>-RESULT rc=N` line.
  replay names   the port step checks only these (default: its whole suite).
Steps, in order (each a tool of the repository, run with the same Python):
  sdl       Linux, when the system's SDL3 is older than 3.4: tools/port/sdl_build.py builds the pinned release
            (EOB_SDL_CONSOLE=1: without window systems, enough for the checks)
  build     tools/port/build.py: the program libraries and the one executable build/port/bin/eob
  status    tools/port/status.py --check: the residue table
  unit      the unit tests that need no DOS tool chain: test_port, test_frontend, test_automap*, test_inspect
  port      tools/port/check.py --reuse: every replay of suite `port` and EOB3's CHGEN replays against the oracle's
            schedules and digests
  aesop     tools/aesop/check.py --suite --reuse: the AESOP VM against the oracle's VM traces
  cine      tools/aesop/cine_check.py --suite --reuse: the cut-scene player
  inspect   tools/inspect/check.py --suite --reuse: the inspector's views (skipped when the bundle has none)
  levels    tools/inspect/levels.py: every level's automap model against tests/golden/automap/
  automap   tools/inspect/automap_ui.py: the automap's scripted UI
  launcher  tools/frontend/launcher_ui.py: the launcher's scripted UI
  rules     tools/port/rules_check.py, quicksave_check.py; tools/aesop/midi_check.py: Phase 8's checks
  package   tools/port/package.py --check: the system's package (build/package/), unpacked and run
Needs: Python 3.9 or later with the package unicorn (the oracle's modules read the replays' seeds; a virtual
environment will do: python3 -m venv build/venv && build/venv/bin/pip install unicorn==2.1.4), clang (or $CC, a
clang), SDL3 3.4 or later (pkg-config sdl3). Linux: the packages clang, pkgconf,
libsdl3-dev. macOS: the Xcode command line tools and Homebrew's sdl3 and pkgconf. No game files leave the machine.
Exit status 0 when every step that ran passed.
"""
import os, platform, subprocess, sys, tarfile, time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, '..', '..'))
PY = [sys.executable, '-I']
T = lambda *p: os.path.join(ROOT, 'tools', *p)

UNIT = ('test_port.py', 'test_frontend.py', 'test_automap.py', 'test_automap_materials.py', 'test_automap_oblique.py',
        'test_automap_interaction.py', 'test_inspect.py')


def steps(jobs, replays):
    import bundle
    names = replays or bundle.port_names()
    paths = [os.path.join('tests', 'replays', n + '.txt') for n in names
             if os.path.isdir(os.path.join(ROOT, 'build', 'port', 'check', n, 'oracle'))]
    j = ['-j', str(jobs)]
    unit = []
    for u in UNIT:
        unit.append(PY + ['-m', 'unittest', 'discover', '-s', os.path.join('tests', 'unit'), '-p', u])
    sdl = []
    if sys.platform.startswith('linux') and not system_sdl_ok():
        sdl = [PY + [T('port', 'sdl_build.py')] + (['--console'] if os.environ.get('EOB_SDL_CONSOLE') else [])]
    return [
        ('sdl', sdl),
        ('build', [PY + [T('port', 'build.py')]]),
        ('status', [PY + [T('port', 'status.py'), '--check']]),
        ('unit', unit),
        ('port', [PY + [T('port', 'check.py'), '--reuse'] + j + paths]),
        ('aesop', [PY + [T('aesop', 'check.py'), '--suite', '--reuse'] + j]),
        ('cine', [PY + [T('aesop', 'cine_check.py'), '--suite', '--reuse'] + j]),
        ('inspect', [PY + [T('inspect', 'check.py'), '--reuse'] + j + inspect_replays()]),
        ('levels', [PY + [T('inspect', 'levels.py')]]),
        ('automap', [PY + [T('inspect', 'automap_ui.py')]]),
        ('launcher', [PY + [T('frontend', 'launcher_ui.py')]]),
        ('rules', [PY + [T('port', 'rules_check.py')], PY + [T('port', 'quicksave_check.py')],
                   PY + [T('aesop', 'midi_check.py')]]),
        ('package', [PY + [T('port', 'package.py'), '--check']]),
    ]


def system_sdl_ok():
    """the system's SDL3 is new enough for the host (tools/port/native.py SDL_MIN), or one was built here already"""
    import native
    if native.sdl_local():
        return True
    if native.CROSS:
        return False
    r = subprocess.run(['pkg-config', '--modversion', 'sdl3'], capture_output=True, text=True)
    try:
        return r.returncode == 0 and tuple(int(x) for x in r.stdout.strip().split('.')[:2]) >= native.SDL_MIN
    except ValueError:
        return False


def inspect_replays():
    """the replays whose inspector records are here (tools/inspect/check.py --reuse needs the oracle's views)"""
    base, out = os.path.join(ROOT, 'build', 'inspect', 'check'), []
    for n in sorted(os.listdir(base)) if os.path.isdir(base) else ():
        if os.path.exists(os.path.join(base, n, 'oracle', n + '.inspect')) or                 os.path.exists(os.path.join(base, n, 'inspect.txt')):
            out.append(os.path.join('tests', 'replays', n + '.txt'))
    return out


def unpack(path):
    """the bundle's members under the repository's root; only the places tools/port/bundle.py writes"""
    with tarfile.open(path) as t:
        for m in t:
            n = m.name.replace('\\', '/')
            if n.startswith('/') or '..' in n.split('/') or not n.startswith(('build/', 'tools/external/')):
                raise SystemExit('hostcheck: %s is not a records bundle (member %s)' % (path, m.name))
            if not (m.isfile() or m.isdir()):
                raise SystemExit('hostcheck: %s: member %s is neither a file nor a directory' % (path, m.name))
        t.extractall(ROOT)


def host_line():
    import native
    cc = os.environ.get('CC', native.DEFAULT_CC)
    try:
        ver = subprocess.run(cc.split() + ['--version'], capture_output=True, text=True).stdout.splitlines()[0]
    except (OSError, IndexError):
        ver = '%s: not found' % cc
    return 'host: %s %s %s; Python %s; %s' % (platform.system(), platform.release(), platform.machine(),
                                              platform.python_version(), ver)


def main(argv):
    jobs = max(1, (os.cpu_count() or 2) // 2)
    only, skip, names, bundle_file = None, (), [], None
    out = os.path.join(ROOT, 'build', 'hostcheck', 'result.txt')
    listing = False
    it = iter(argv)
    for a in it:
        if a == '--bundle':
            bundle_file = next(it)
        elif a == '-j':
            jobs = int(next(it))
        elif a == '--steps':
            only = next(it).split(',')
        elif a == '--skip':
            skip = next(it).split(',')
        elif a == '--out':
            out = os.path.abspath(next(it))
        elif a == '--list':
            listing = True
        elif a.startswith('-'):
            print(__doc__)
            return 2
        else:
            names.append(a)
    sys.path.insert(0, HERE)
    try:                                # the tools read the replays' seeds with the oracle's modules
        import unicorn  # noqa: F401
    except ImportError:
        print('hostcheck: the Python package unicorn is needed. In the repository:')
        print('  python3 -m venv build/venv && build/venv/bin/pip install unicorn==2.1.4')
        print('  build/venv/bin/python -I tools/port/hostcheck.py ...')
        return 2
    if bundle_file and not listing:
        unpack(bundle_file)
    todo = steps(jobs, names)
    if listing:
        for name, cmds in todo:
            print(name)
            for c in cmds:
                print('    ' + ' '.join(os.path.relpath(x, ROOT) if os.path.isabs(x) and x != sys.executable else x
                                        for x in c))
        return 0
    known = [n for n, _ in todo]
    for n in list(only or ()) + list(skip):
        if n not in known:
            raise SystemExit('hostcheck: no step %s (steps: %s)' % (n, ', '.join(known)))
    os.makedirs(os.path.dirname(out), exist_ok=True)
    ok = True
    with open(out, 'w', encoding='utf-8', newline='\n') as res:
        def say(text):
            print(text, flush=True)
            res.write(text + '\n')
            res.flush()
        say(host_line())
        for name, cmds in todo:
            if (only and name not in only) or name in skip:
                continue
            if name == 'inspect' and not inspect_replays():
                say('INSPECT-RESULT skipped (no records in build/inspect/check)')
                continue
            if not cmds:
                continue
            t0, rc = time.time(), 0
            for c in cmds:
                say('+ ' + ' '.join(c[2:]).replace(ROOT + os.sep, ''))
                p = subprocess.Popen(c, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                     errors='replace')
                for line in p.stdout:
                    say(line.rstrip('\n'))
                rc = p.wait() or rc
            say('%s-RESULT rc=%d (%.0f s)' % (name.upper(), rc, time.time() - t0))
            ok = ok and rc == 0
        say('HOSTCHECK %s' % ('PASSED' if ok else 'FAILED'))
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
