# SPDX-License-Identifier: GPL-3.0-or-later
"""The host compiler for the native build (docs/98-phase4.md WP1, docs/9d-phase10.md): clang with the MSVC libraries
and the Windows SDK on Windows, clang (or $CC, a clang) on Linux, the system's cc (Apple's clang) on macOS. compile_obj(), link_exe(),
link_shared(), compile_exe().
EOB_TARGET=<triple> (Linux): the programs are built for another architecture with clang --target=<triple> and the
distribution's cross libraries (aarch64-linux-gnu: docs/9d-phase10.md X4; they run by qemu-user's binfmt)."""
import glob, os, shlex, shutil, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, '..', '..'))
WIN = sys.platform == 'win32'
MAC = sys.platform == 'darwin'
CROSS = None if WIN or MAC else os.environ.get('EOB_TARGET')       # a target triple, Linux only
EXE = '.exe' if WIN else ''                                         # a program's suffix
LIB = '.dll' if WIN else '.dylib' if MAC else '.so'                 # a program library's suffix
SDL = os.path.join(ROOT, 'tools', 'external', 'sdl3-3.4.18', 'SDL3-3.4.18')
OPL = os.path.join(ROOT, 'tools', 'external', 'nuked-opl3-765ec96')
STB = os.path.join(ROOT, 'tools', 'external', 'stb-9f755b6')                # stb_truetype.h (the launcher's text)
FONT = os.path.join(ROOT, 'tools', 'external', 'source-sans-3.052R')        # Source Sans 3 (the launcher's faces)

TARGET = 'x86_64-pc-windows-msvc' if WIN else None
# The games change what C calls constant (Borland keeps string literals and const data in DGROUP, docs/98-phase4.md
# section 4.3). Windows and Linux make the library's read-only data writable when it is loaded
# (src/platform/rtl/image.c). macOS cannot (a Mach-O's __TEXT, where literals and constants go, may never become
# writable), so there the game's C is compiled with its literals as data and without `const`: nothing of it lands
# in read-only memory. EOB_DATA_FLAGS=1 builds that way on another system (the check of the macOS way on Linux).
DATA_FLAGS = ['-fwritable-strings', '-Dconst='] if MAC or os.environ.get('EOB_DATA_FLAGS') else []
# A Mach-O's writable literals would lie between the variables, whose neighbours the games rely on: macho_data.h
# gives the variables their own section (EOB1's first items read classDefaultItemsList[-1], the end of
# alignmentMenuMasks: a literal there wrote into a far inventory slot or crashed, v1.0.0 to v1.0.2's macOS builds)
if MAC:
    DATA_FLAGS += ['-include', os.path.join(os.path.dirname(os.path.abspath(__file__)), 'macho_data.h')]
# the port's flags are clang's (-nostdlibinc): clang on Linux, where cc may be gcc; macOS' cc is clang
DEFAULT_CC = 'cc' if MAC else 'clang'
PIC = [] if WIN else ['-fPIC']
# the flags every C file of the port gets (section 4.2: two's complement, signed char, no host library builtins)
CFLAGS = ['-std=gnu11', '-fwrapv', '-fsigned-char', '-fno-strict-aliasing', '-g', '-O2',
          '-Wno-error=incompatible-function-pointer-types', '-Wno-error=incompatible-pointer-types',
          '-Wno-error=int-conversion']


def _latest(pattern):
    c = sorted(glob.glob(pattern))
    return c[-1] if c else None


def msvc_env():
    """(include dirs, lib dirs) of the newest MSVC tools and Windows SDK."""
    vs = None
    for base in (r'C:\Program Files\Microsoft Visual Studio', r'C:\Program Files (x86)\Microsoft Visual Studio'):
        vs = vs or _latest(os.path.join(base, '*', '*', 'VC', 'Tools', 'MSVC', '*'))
    kit = _latest(r'C:\Program Files (x86)\Windows Kits\10\Include\*')
    if not vs or not kit:
        raise SystemExit('native: no MSVC tools or Windows SDK found')
    ver = os.path.basename(kit)
    klib = os.path.join(os.path.dirname(os.path.dirname(kit)), 'Lib', ver)
    incs = [os.path.join(vs, 'include')] + [os.path.join(kit, x) for x in ('ucrt', 'um', 'shared')]
    libs = [os.path.join(vs, 'lib', 'x64'), os.path.join(klib, 'ucrt', 'x64'), os.path.join(klib, 'um', 'x64')]
    return incs, libs


def rc():
    """llvm-rc beside clang (Windows resources)."""
    p = r'C:\Program Files\LLVM\bin\llvm-rc.exe'
    return p if os.path.exists(p) else 'llvm-rc'


def cc():
    if WIN:
        p = r'C:\Program Files\LLVM\bin\clang.exe'
        if os.path.exists(p):
            return p
    return shlex.split(os.environ.get('CC', DEFAULT_CC))[0]


def cc_args():
    """the compiler's own arguments before any other: the rest of $CC, the cross target"""
    if WIN:
        return []
    return shlex.split(os.environ.get('CC', DEFAULT_CC))[1:] + (['--target=' + CROSS] if CROSS else [])


def sys_flags():
    """flags for files that use the host's C library (the platform layer)."""
    if WIN:
        incs, _ = msvc_env()
        out = []
        for i in incs:
            out += ['-isystem', i]
        return out + ['-D_CRT_SECURE_NO_WARNINGS']
    return []


def link_flags():
    if WIN:
        _, libs = msvc_env()
        return ['-L' + l for l in libs] + ['-fuse-ld=lld']
    if MAC:
        # The games' C is packed (#pragma pack(1), Borland's layout), so a struct with a pointer field (EOB1's
        # FileData) leaves pointers unaligned in initialised data. ARM64's chained fixups cannot rebase those and
        # ld64 refuses them; the classic rebase opcodes can (x86-64's ld64 falls back to them on its own).
        return ['-Wl,-no_fixup_chains']
    return ['-fuse-ld=lld'] if CROSS else []


def midi_flags():
    """(compile flags, link flags) of the system's MIDI output for EOB3's music (src/platform/host/eob3_main.c):
    Windows' winmm is linked with the other system libraries; macOS: CoreMIDI; Linux: ALSA's sequencer when its
    development files are installed (not for a cross build), else none and the host has no MIDI output."""
    if MAC:
        return [], ['-framework', 'CoreMIDI', '-framework', 'CoreFoundation']
    if WIN or CROSS or not shutil.which('pkg-config'):
        return [], []
    r = subprocess.run(['pkg-config', '--cflags', '--libs', 'alsa'], capture_output=True, text=True)
    if r.returncode:
        return [], []
    fl = r.stdout.split()
    return ['-DHAVE_ALSA'] + [f for f in fl if f.startswith('-I')], [f for f in fl if not f.startswith('-I')]


def math_lib():
    """the C library's mathematics, a library of its own on Linux"""
    return [] if WIN or MAC else ['-lm']


def run(cmd):
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode:
        sys.stderr.write(' '.join(cmd) + '\n' + r.stdout + r.stderr)
        raise SystemExit('native: command failed')
    return r.stderr


def compile_obj(src, obj, extra=(), host_lib=True):
    os.makedirs(os.path.dirname(obj), exist_ok=True)
    cmd = [cc()] + cc_args() + CFLAGS + (sys_flags() if host_lib else ['-nostdlibinc']) + list(extra) + \
        ['-c', src, '-o', obj]
    return run(cmd)


def compile_exe(srcs, exe, extra=()):
    """a small test program from host-library C (the probes)."""
    cmd = [cc()] + cc_args() + CFLAGS + sys_flags() + list(extra) + list(srcs) + link_flags() + math_lib() + \
        ['-o', exe]
    return run(cmd)


def link_shared(objs, out, extra=()):
    """a program library (.dll, .so, .dylib) from objects; on Windows with the static C library of MSVC. macOS: a
    dynamic library whose undefined symbols (none are expected) would be looked up when it is loaded."""
    os.makedirs(os.path.dirname(out), exist_ok=True)
    cmd = [cc()] + cc_args() + (['--target=' + TARGET] if TARGET else []) + ['-dynamiclib' if MAC else '-shared',
                                                                             '-g'] + \
        list(objs) + link_flags() + list(extra) + ['-o', out]
    if not WIN:
        cmd += ['-fPIC']
    return run(cmd)


def link_exe(objs, out, extra=(), gui=False):
    """gui (Windows): a program of the Windows subsystem, which gets no console window when started; its entry stays
    main (mainCRTStartup), not WinMain."""
    os.makedirs(os.path.dirname(out), exist_ok=True)
    cmd = [cc()] + cc_args() + (['--target=' + TARGET] if TARGET else []) + ['-g'] + list(objs) + link_flags() + \
        list(extra) + ['-o', out]
    if gui and WIN:
        cmd += ['-Wl,/subsystem:windows', '-Wl,/entry:mainCRTStartup']
    return run(cmd)


SDL_MIN = (3, 4)       # SDL_LoadPNG_IO (the launcher's pictures) came with 3.4


def sdl_local():
    """the prefix of an SDL3 built here by tools/port/sdl_build.py (Linux), or None"""
    p = os.path.join(ROOT, 'build', 'sdl3', CROSS or 'native')
    return p if not WIN and os.path.exists(os.path.join(p, 'lib', 'pkgconfig', 'sdl3.pc')) else None


def sdl_flags():
    """(compile flags, link flags) of SDL3: the release in tools/external on Windows; elsewhere pkg-config: the
    library tools/port/sdl_build.py built from the pinned source when there is one (the executable then looks for
    libSDL3 beside itself), else the system's (the distribution's libsdl3-dev, Homebrew's sdl3), which must be 3.4
    or later."""
    if WIN:
        return ['-I', os.path.join(SDL, 'include')], [os.path.join(SDL, 'lib', 'x64', 'SDL3.lib')]
    if not shutil.which('pkg-config'):
        raise SystemExit('native: pkg-config not found (Debian: pkgconf; macOS: brew install pkgconf sdl3)')
    env = dict(os.environ)
    local = sdl_local()
    if local:
        env['PKG_CONFIG_LIBDIR'] = os.path.join(local, 'lib', 'pkgconfig')
    elif CROSS:
        env['PKG_CONFIG_LIBDIR'] = '/usr/lib/%s/pkgconfig:/usr/share/pkgconfig' % CROSS
    v = subprocess.run(['pkg-config', '--modversion', 'sdl3'], capture_output=True, text=True, env=env)
    ver = tuple(int(x) for x in v.stdout.strip().split('.')[:2]) if v.returncode == 0 else None
    if ver is None or ver < SDL_MIN:
        raise SystemExit('native: SDL3 %s; %d.%d or later is needed. Linux: python3 -I tools/port/sdl_build.py builds '
                         'the pinned release; macOS: brew install sdl3' % (
                             'not found' if ver is None else v.stdout.strip() + ' found', *SDL_MIN))
    r = subprocess.run(['pkg-config', '--cflags', '--libs', 'sdl3'], capture_output=True, text=True, env=env)
    fl = r.stdout.split()
    link = [f for f in fl if not f.startswith('-I')]
    if local:
        link += ['-Wl,-rpath,$ORIGIN', '-Wl,-rpath-link,' + os.path.join(local, 'lib')]
    return [f for f in fl if f.startswith('-I')], link


def sdl_runtime(dest):
    """copies what a program linked with sdl_flags() needs next to it into dest: SDL3.dll on Windows, libSDL3.so.0
    of a local build on Linux; the copies' paths."""
    out = []
    if WIN:
        out.append(shutil.copy2(os.path.join(SDL, 'lib', 'x64', 'SDL3.dll'), dest))
    elif sdl_local():
        out.append(shutil.copy2(os.path.join(sdl_local(), 'lib', 'libSDL3.so.0'), os.path.join(dest, 'libSDL3.so.0')))
    return out
