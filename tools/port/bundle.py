# SPDX-License-Identifier: GPL-3.0-or-later
"""The records bundle (docs/9d-phase10.md section 4.5): what tools/port/hostcheck.py needs on a machine that has
the repository but not this machine's build/ directory (the Linux VM of tools/vm/port_vm.py, a Mac).

Usage: python -I tools/port/bundle.py OUT.tar [replay names...]
  Writes a tar of paths relative to the repository's root:
    build/work/<game>/                      the games' working copies (tools/gamedir.py made them)
    build/asm/<game>/<program>/*.EXE        the rebuilt executables whose MZ headers the native build reads
                                            (byte-identical to the originals)
    build/seeds/<sha1>                      the files the replays name by hash
    build/port/check/<replay>/oracle/       the oracle's schedule, digests and overlay of each replay of suite
                                            `port` (or the named ones) and of eob3-chgen (tools/port/check.py)
    build/inspect/check/<replay>/oracle/    the same with the inspector's views, when tools/inspect/check.py ran
    build/tests/port-aesop/<replay>/        the oracle's VM trace and files of each AESOP replay (tools/aesop/check.py)
    build/tests/port-cine/<replay>/         the cut-scenes' records (tools/aesop/cine_check.py)
    tools/external/...                      the sources the host is built with that are not in the repository:
                                            Nuked-OPL3 (LGPL), stb_truetype.h (MIT), Source Sans 3 (OFL), and
                                            SDL3's pinned source release (zlib) for a Linux with an older SDL3
  The oracle is deterministic across systems (docs/91-phase0.md E2), so its records from this machine stand for a
  run on the other; run the suites here first. The bundle holds game files: it is not for publishing.
"""
import io, os, sys, tarfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, '..', '..'))
sys.path[:0] = [HERE, os.path.join(ROOT, 'tools', 'oracle'), os.path.join(ROOT, 'tests')]
import native  # noqa: E402
import replay as rp  # noqa: E402

WORK = ('eob1-1.7-cd', 'eob2-1.1-gog-en', 'eob3-gog', 'eob3-gog-chargen')
PROGRAMS = ('eob1/start', 'eob1/intro', 'eob1/eob', 'eob2/start', 'eob3/chgen')
EXTRA_PORT = ('eob3-chgen', 'eob3-modify')      # schedule checks beyond tools/port/check.py's suite (EOB3's CHGEN)
# the oracle's records the EOB3 checks reuse (tools/aesop/check.py, cine_check.py): per replay directory
AESOP_FILES = ('vmtrace.txt', 'vmsched.txt', 'helpers.txt', 'overlay', 'seeds', 'helpers')
CINE_FILES = ('cine.txt',)
SDL_SRC = 'SDL3-3.4.18.tar.gz'                  # tools/toolchain.lock sdl3-src
INSPECT_AESOP = ('inspect.txt', 'vmtrace.txt', 'vmsched.txt', 'helpers.txt', 'overlay', 'seeds', 'helpers')


def port_names():
    import check
    return [os.path.splitext(os.path.basename(p))[0] for p in check.port_replays()] + list(EXTRA_PORT)


def add_text(t, arc, text):
    info = tarfile.TarInfo(arc)
    info.size = len(text.encode())
    t.addfile(info, io.BytesIO(text.encode()))


def add_aesop(t, d, arc, name, files):
    """one AESOP or cut-scene record directory; the helpers' files by paths in the repository, not this machine's"""
    for n in files:
        src = os.path.join(d, n)
        if n == 'helpers.txt' and os.path.exists(src):
            text = ''
            for line in open(src, encoding='utf-8').read().splitlines():
                k, rel, path = line.split('\t')
                text += '%s\t%s\t%s\n' % (k, rel, os.path.relpath(path, ROOT).replace(os.sep, '/'))
            add_text(t, arc + n, text)
        elif os.path.exists(src):
            t.add(src, arcname=arc + n)


def write(out, replays=None):
    import oracle       # needs Unicorn; port_names() (tools/port/hostcheck.py on another machine) does not
    replays = replays or port_names()
    with tarfile.open(out, 'w') as t:
        for w in WORK:
            src = os.path.join(ROOT, 'build', 'work', w)
            if not os.path.isdir(src):
                raise SystemExit('no working copy %s (run the replays once: tests/run.py)' % src)
            t.add(src, arcname='build/work/' + w)
        for pid in PROGRAMS:
            d = os.path.join(ROOT, 'build', 'asm', *pid.split('/'))
            exes = [n for n in os.listdir(d) if n.upper().endswith('.EXE')] if os.path.isdir(d) else []
            if not exes:
                raise SystemExit('no rebuilt executable in %s (run tools/build/build.py)' % d)
            for n in exes:
                t.add(os.path.join(d, n), arcname='build/asm/%s/%s' % (pid, n))
        opl = os.path.join(ROOT, 'tools', 'external', os.path.basename(native.OPL))   # the SDL host's OPL (LGPL)
        for n in ('opl3.c', 'opl3.h', 'LICENSE'):
            t.add(os.path.join(opl, n), arcname='tools/external/%s/%s' % (os.path.basename(opl), n))
        for d in (native.STB, native.FONT):     # the launcher's text: stb_truetype.h (MIT) and Source Sans 3 (OFL)
            t.add(d, arcname='tools/external/' + os.path.basename(d))
        sdl = os.path.join(ROOT, 'tools', 'external', '_downloads', SDL_SRC)   # for tools/port/sdl_build.py
        if os.path.exists(sdl):
            t.add(sdl, arcname='tools/external/_downloads/' + SDL_SRC)
        seeds = set()
        for name in replays:
            r = rp.load(os.path.join(ROOT, 'tests', 'replays', name + '.txt'))
            for fname, sha in r.seed_ref:   # files named by hash: from the installation, by way of build/seeds/
                oracle.install_file(r.game, fname, sha)
                if sha not in seeds:
                    seeds.add(sha)
                    t.add(os.path.join(ROOT, 'build', 'seeds', sha), arcname='build/seeds/' + sha)
            d = os.path.join(ROOT, 'build', 'port', 'check', name, 'oracle')
            for n in (name + '.sched', name + '.digests'):
                if not os.path.exists(os.path.join(d, n)):
                    raise SystemExit('no oracle record %s (run tools/port/check.py first)' % os.path.join(d, n))
                t.add(os.path.join(d, n), arcname='build/port/check/%s/oracle/%s' % (name, n))
            if os.path.isdir(os.path.join(d, 'overlay')):
                t.add(os.path.join(d, 'overlay'), arcname='build/port/check/%s/oracle/overlay' % name)
        for suite, files in (('port-aesop', AESOP_FILES), ('port-cine', CINE_FILES)):
            base = os.path.join(ROOT, 'build', 'tests', suite)
            for name in sorted(os.listdir(base)) if os.path.isdir(base) else ():
                d = os.path.join(base, name)
                arc = 'build/tests/%s/%s/' % (suite, name)
                if not os.path.exists(os.path.join(d, name + '.hashes')):
                    continue
                t.add(os.path.join(d, name + '.hashes'), arcname=arc + name + '.hashes')
                add_aesop(t, d, arc, name, files)
        base = os.path.join(ROOT, 'build', 'inspect', 'check')      # the inspector's records (docs/9a-phase6.md A1)
        for name in sorted(os.listdir(base)) if os.path.isdir(base) else ():
            d = os.path.join(base, name)
            arc = 'build/inspect/check/%s/' % name
            o = os.path.join(d, 'oracle')
            if os.path.exists(os.path.join(o, name + '.inspect')):          # a Westwood replay
                for n in (name + '.sched', name + '.digests', name + '.inspect', 'overlay'):
                    if os.path.exists(os.path.join(o, n)):
                        t.add(os.path.join(o, n), arcname=arc + 'oracle/' + n)
            elif os.path.exists(os.path.join(d, 'inspect.txt')):            # an AESOP replay
                for n in os.listdir(d):
                    if n.endswith('.hashes'):
                        t.add(os.path.join(d, n), arcname=arc + n)
                add_aesop(t, d, arc, name, INSPECT_AESOP)
    return replays


if __name__ == '__main__':
    if len(sys.argv) < 2 or sys.argv[1].startswith('-'):
        sys.exit(__doc__)
    names = write(sys.argv[1], sys.argv[2:])
    print('%s: %d bytes, %d port replays' % (sys.argv[1], os.path.getsize(sys.argv[1]), len(names)))
