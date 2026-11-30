# SPDX-License-Identifier: GPL-3.0-or-later
"""Builds the AESOP VM's development driver (src/aesop/vmrun.c) with the native toolchain of tools/port/native.py.

    python tools/aesop/vm.py build           -> build/aesop/vmrun(.exe)
    python tools/aesop/vm.py run ARGS...     -> builds if needed, runs vmrun on the EOB3 work copy's EYE.RES
"""
import os, subprocess, sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, 'tools', 'port'))
import native  # noqa: E402

SRC = os.path.join(ROOT, 'src', 'aesop')
EOB3 = os.path.join(ROOT, 'derived', 'port', 'eob3', 'natives')
VM_SOURCES = ['vm.c', 'res16.c', 'interp.c', 'event.c', 'natives.c', 'vfx.c', 'graphics.c', 'mouse.c', 'persist.c', 'sound.c', 'music.c']
OUT = os.path.join(ROOT, 'build', 'aesop')
EXE = os.path.join(OUT, 'vmrun' + ('.exe' if os.name == 'nt' else ''))
# EOB3_RES: another EYE.RES with its SAVEGAME\ beside it (the retail 1.1 one: the same checks, src/aesop/res16.c)
RES = os.environ.get('EOB3_RES') or os.path.join(ROOT, 'build', 'work', 'eob3-gog', 'EYE.RES')


def sources(extra=()):
    eob3 = sorted(os.path.join(EOB3, f) for f in os.listdir(EOB3) if f.endswith('.c'))
    return [os.path.join(SRC, s) for s in VM_SOURCES] + eob3 + list(extra)


def headers():
    return [os.path.join(d, f) for d in (SRC, EOB3) for f in os.listdir(d) if f.endswith('.h')] + [
        os.path.join(ROOT, 'src', 'inspect', 'inspect.h')]


PC = os.path.join(ROOT, 'src', 'platform', 'pc')
INSPECT3 = os.path.join(ROOT, 'src', 'inspect', 'inspect3.c')
AUTOMAP = os.path.join(ROOT, 'src', 'automap')


def automap_sources():
    """the automap's core (docs/9a-phase6.md; tools/port/build.py automap_sources): no tool, no window"""
    return [os.path.join(AUTOMAP, f) for f in sorted(os.listdir(AUTOMAP))
            if f.endswith('.c') and f not in ('amtool.c', 'am_sdl.c')]


def build(exe=EXE, main='vmrun.c', extra=(), flags=()):
    # vmrun: with the PC's SHA-1, the inspector (src/inspect/inspect3.c, --inspect-out) and the automap
    srcs = sources([os.path.join(SRC, main)] + list(extra) +
                   ([os.path.join(PC, 'sha1.c'), INSPECT3] + automap_sources() if main == 'vmrun.c' else []))
    hdrs = headers() + [os.path.join(AUTOMAP, f) for f in os.listdir(AUTOMAP) if f.endswith('.h')]
    if os.path.exists(exe) and all(os.path.getmtime(s) <= os.path.getmtime(exe) for s in srcs + hdrs):
        return exe
    os.makedirs(os.path.dirname(exe), exist_ok=True)
    native.compile_exe(srcs, exe, ['-O2', '-g', '-Wall', '-Wextra', '-Wno-unused-parameter', '-I' + SRC, '-I' + EOB3,
                                   '-I' + PC] +
                       list(flags))
    return exe


def main(argv):
    if not argv or argv[0] not in ('build', 'run'):
        raise SystemExit(__doc__)
    exe = build()
    if argv[0] == 'run':
        return subprocess.call([exe, RES] + argv[1:])
    print(exe)
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
