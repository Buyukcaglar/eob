# SPDX-License-Identifier: GPL-3.0-or-later
"""The host compiler for the native build (docs/98-phase4.md WP1): clang with the MSVC libraries and the Windows SDK
on Windows, the system's cc on Linux. compile_obj(), link_exe(), link_shared(), compile_exe()."""
import glob, os, shutil, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, '..', '..'))
WIN = sys.platform == 'win32'
SDL = os.path.join(ROOT, 'tools', 'external', 'sdl3-3.4.18', 'SDL3-3.4.18')
OPL = os.path.join(ROOT, 'tools', 'external', 'nuked-opl3-765ec96')
STB = os.path.join(ROOT, 'tools', 'external', 'stb-9f755b6')                # stb_truetype.h (the launcher's text)
FONT = os.path.join(ROOT, 'tools', 'external', 'source-sans-3.052R')        # Source Sans 3 (the launcher's faces)

TARGET = 'x86_64-pc-windows-msvc' if WIN else None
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
    return os.environ.get('CC', 'cc')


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
    return []


def run(cmd):
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode:
        sys.stderr.write(' '.join(cmd) + '\n' + r.stdout + r.stderr)
        raise SystemExit('native: command failed')
    return r.stderr


def compile_obj(src, obj, extra=(), host_lib=True):
    os.makedirs(os.path.dirname(obj), exist_ok=True)
    cmd = [cc()] + CFLAGS + (sys_flags() if host_lib else ['-nostdlibinc']) + list(extra) + ['-c', src, '-o', obj]
    return run(cmd)


def compile_exe(srcs, exe, extra=()):
    """a small test program from host-library C (the probes)."""
    cmd = [cc()] + CFLAGS + sys_flags() + list(extra) + list(srcs) + link_flags() + ['-o', exe]
    return run(cmd)


def link_shared(objs, out, extra=()):
    """a program library (.dll, .so) from objects; on Windows with the static C library of MSVC."""
    os.makedirs(os.path.dirname(out), exist_ok=True)
    cmd = [cc()] + (['--target=' + TARGET] if TARGET else []) + ['-shared', '-g'] + list(objs) + link_flags() + \
        list(extra) + ['-o', out]
    if not WIN:
        cmd += ['-fPIC']
    return run(cmd)


def link_exe(objs, out, extra=(), gui=False):
    """gui (Windows): a program of the Windows subsystem, which gets no console window when started; its entry stays
    main (mainCRTStartup), not WinMain."""
    os.makedirs(os.path.dirname(out), exist_ok=True)
    cmd = [cc()] + (['--target=' + TARGET] if TARGET else []) + ['-g'] + list(objs) + link_flags() + list(extra) + \
        ['-o', out]
    if gui and WIN:
        cmd += ['-Wl,/subsystem:windows', '-Wl,/entry:mainCRTStartup']
    return run(cmd)


def sdl_flags():
    """(compile flags, link flags) of SDL3: the release in tools/external on Windows, pkg-config on Linux."""
    if WIN:
        return ['-I', os.path.join(SDL, 'include')], [os.path.join(SDL, 'lib', 'x64', 'SDL3.lib')]
    if not shutil.which('pkg-config'):
        return None, None
    r = subprocess.run(['pkg-config', '--cflags', '--libs', 'sdl3'], capture_output=True, text=True)
    if r.returncode:
        return None, None
    fl = r.stdout.split()
    return [f for f in fl if f.startswith('-I')], [f for f in fl if not f.startswith('-I')]


def sdl_runtime():
    """files the host executable needs next to it (SDL3.dll on Windows)."""
    return [os.path.join(SDL, 'lib', 'x64', 'SDL3.dll')] if WIN else []
