# SPDX-License-Identifier: GPL-3.0-or-later
"""SDL3 from the pinned source release, for a Linux whose own SDL3 is older than the host needs (3.4: Debian 13 has
3.2), and for the Linux package, which carries the library (docs/9d-phase10.md section 4.6).

Usage: python3 -I tools/port/sdl_build.py [--console] [--jobs N]
  Unpacks tools/external/_downloads/SDL3-<version>.tar.gz (tools/toolchain.lock, `sdl3-src`; its SHA-256 is checked)
  into build/sdl3/src/ and builds and installs it with CMake into build/sdl3/<target>/ (target: `native`, or
  $EOB_TARGET's triple for a cross build, tools/port/native.py). tools/port/build.py uses that SDL3 when it is there
  (native.sdl_flags) and copies libSDL3.so.0 beside the executable, which looks for it there ($ORIGIN).
  --console: a library without window systems (the dummy video and audio drivers only): enough for every check, and
  what a cross build gets, since the target's X11 and Wayland libraries are not installed for it.
  A full build needs the distribution's development packages SDL names in docs/README-linux.md; on Debian:
    cmake ninja-build pkgconf libx11-dev libxext-dev libxrandr-dev libxcursor-dev libxfixes-dev libxi-dev
    libxss-dev libxtst-dev libxkbcommon-dev libwayland-dev wayland-protocols libdecor-0-dev libegl-dev libgl-dev
    libgles-dev libdrm-dev libgbm-dev libasound2-dev libpulse-dev libpipewire-0.3-dev libdbus-1-dev libudev-dev
    libibus-1.0-dev liburing-dev
Not for Windows (the release's own SDL3.dll, tools/external) or macOS (Homebrew's sdl3).
"""
import hashlib, os, shutil, subprocess, sys, tarfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, '..', '..'))
sys.path.insert(0, HERE)
import native  # noqa: E402

OUT = os.path.join(ROOT, 'build', 'sdl3')


def pinned():
    """(archive path, sha256) of the lock's sdl3-src row"""
    for line in open(os.path.join(ROOT, 'tools', 'toolchain.lock'), encoding='utf-8'):
        f = line.rstrip('\n').split('\t')
        if f[0] == 'sdl3-src':
            return os.path.join(ROOT, 'tools', 'external', '_downloads', f[2]), f[3]
    raise SystemExit('sdl_build: no sdl3-src row in tools/toolchain.lock')


def main(argv):
    console, jobs = '--console' in argv or bool(native.CROSS), os.cpu_count() or 2
    if '--jobs' in argv:
        jobs = int(argv[argv.index('--jobs') + 1])
    archive, digest = pinned()
    if not os.path.exists(archive):
        raise SystemExit('sdl_build: %s missing (tools/toolchain.lock has its address)' % archive)
    with open(archive, 'rb') as f:
        if hashlib.sha256(f.read()).hexdigest() != digest:
            raise SystemExit('sdl_build: %s is not the pinned file' % archive)
    name = os.path.basename(archive)[:-len('.tar.gz')]
    src = os.path.join(OUT, 'src', name)
    if not os.path.isdir(src):
        with tarfile.open(archive) as t:
            for m in t:
                if m.name.startswith('/') or '..' in m.name.split('/'):
                    raise SystemExit('sdl_build: unexpected member %s' % m.name)
            t.extractall(os.path.join(OUT, 'src'), filter='data')
    target = native.CROSS or 'native'
    prefix, bdir = os.path.join(OUT, target), os.path.join(OUT, 'obj-' + target)
    shutil.rmtree(bdir, ignore_errors=True)
    cmd = ['cmake', '-S', src, '-B', bdir, '-G', 'Ninja', '-DCMAKE_BUILD_TYPE=Release',
           '-DCMAKE_INSTALL_PREFIX=' + prefix, '-DCMAKE_INSTALL_LIBDIR=lib', '-DSDL_SHARED=ON', '-DSDL_STATIC=OFF',
           '-DSDL_TEST_LIBRARY=OFF', '-DSDL_TESTS=OFF', '-DSDL_EXAMPLES=OFF']
    if console:
        cmd += ['-DSDL_UNIX_CONSOLE_BUILD=ON', '-DSDL_X11=OFF', '-DSDL_WAYLAND=OFF', '-DSDL_KMSDRM=OFF',
                '-DSDL_OPENGL=OFF', '-DSDL_OPENGLES=OFF', '-DSDL_VULKAN=OFF', '-DSDL_ALSA=OFF', '-DSDL_PULSEAUDIO=OFF',
                '-DSDL_PIPEWIRE=OFF', '-DSDL_JACK=OFF', '-DSDL_SNDIO=OFF', '-DSDL_DBUS=OFF', '-DSDL_IBUS=OFF',
                '-DSDL_LIBUDEV=OFF', '-DSDL_LIBURING=OFF', '-DSDL_CAMERA=OFF', '-DSDL_HIDAPI=OFF']
    if native.CROSS:
        cmd += ['-DCMAKE_SYSTEM_NAME=Linux', '-DCMAKE_SYSTEM_PROCESSOR=' + native.CROSS.split('-')[0],
                '-DCMAKE_C_COMPILER=clang', '-DCMAKE_C_COMPILER_TARGET=' + native.CROSS,
                '-DCMAKE_EXE_LINKER_FLAGS=-fuse-ld=lld', '-DCMAKE_SHARED_LINKER_FLAGS=-fuse-ld=lld']
    for c in (cmd, ['cmake', '--build', bdir, '-j', str(jobs)], ['cmake', '--install', bdir]):
        r = subprocess.run(c, capture_output=True, text=True, errors='replace')
        if r.returncode:
            sys.stderr.write(' '.join(c) + '\n' + r.stdout[-6000:] + r.stderr[-6000:])
            return 1
    print('SDL3 %s (%s%s): %s' % (name, target, ', console' if console else '', os.path.relpath(prefix, ROOT)))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
