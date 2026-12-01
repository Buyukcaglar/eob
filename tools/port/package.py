# SPDX-License-Identifier: GPL-3.0-or-later
"""The system's package of the native build (docs/9d-phase10.md section 4.6, exit criterion X7).

Usage: python -I tools/port/package.py [--out DIR] [--check [REPLAY]]
  From build/port/bin/ (tools/port/build.py built it), into DIR (default build/package/):
  Windows  EOB64-v<version>-Windows-x64.zip: eob.exe, SDL3.dll, the program libraries, LICENSE,
           THIRD-PARTY-LICENSES.txt, recomplauncher.json
  Linux    EOB64-v<version>-Linux-<arch>.tar.gz, one folder EOB64-v<version>/: eob, the program libraries,
           libSDL3.so.0 when the build used its own SDL3 (tools/port/sdl_build.py; the executable looks beside
           itself), LICENSE, THIRD-PARTY-LICENSES.txt, README.txt, eob64.png and eob64.desktop (a menu entry for the
           folder where it was unpacked: README.txt says how), recomplauncher.json
  macOS    EOB64-v<version>-macOS-<arch>.zip: EOB64.app (Contents/MacOS/eob and the program libraries,
           Contents/Frameworks/libSDL3.0.dylib with the executable's load path set to it, Contents/Resources/
           eob.icns and the licences, Info.plist), signed ad hoc (no developer identity: the first start needs the
           user's confirmation in Finder; a locally built bundle starts as it is), or with $EOB_CODESIGN_IDENTITY
           (a Developer ID Application identity: hardened runtime and a secure timestamp), then with
           $EOB_NOTARY_PROFILE notarised (xcrun notarytool's keychain profile), stapled and zipped again. The zip's
           top holds EOB64.app and recomplauncher.json (built in DIR/macOS/).
           <arch> is `universal` when the executable holds arm64 and x86_64 (CC="cc -arch arm64 -arch x86_64"
           with a universal SDL3)
  and <package>.sha256 beside each. The names carry the system and the processor (<arch> x64, arm64 or universal)
  as the game launchers that install from GitHub releases read them (RecompLauncher, Quiver: docs/9d-phase10.md
  section 4.8); recomplauncher.json (tools/port/recomplauncher.json) is RecompLauncher's description of the three
  games. No game files: the player's own copy is found by the launcher.
  eob.ini and the saves: beside the executable on Windows and in an unpacked Linux folder; in
  ~/Library/Application Support/EOB64 for the macOS bundle (src/frontend/settings.c data_directory).
  --check: the package is then unpacked into DIR/unpacked/ and its executable must name the games' working copies
  (eob --detect) and pass a replay's check against the oracle's schedule (tools/port/check.py --reuse with
  EOB_EXE; default eob1-intro, records in build/port/check/).
Prints the package's path. Exit status 0 when it was written (and checked).
"""
import hashlib, io, os, platform, plistlib, shutil, subprocess, sys, tarfile, zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, '..', '..'))
sys.path.insert(0, HERE)
import native  # noqa: E402

BIN = os.path.join(ROOT, 'build', 'port', 'bin')
RES = os.path.join(ROOT, 'src', 'platform', 'host', 'res')
PROGRAMS = ('eob1_start', 'eob1_intro', 'eob1_eob', 'eob2_start', 'eob3_chgen')
NAME = 'Eye of the Beholder Trilogy 64bit'
BUNDLE_ID = 'io.github.buyukcaglar.eob64'
MANIFEST = os.path.join(HERE, 'recomplauncher.json')
ARCH = {'x86_64': 'x64', 'amd64': 'x64', 'aarch64': 'arm64', 'arm64': 'arm64'}


def arch(machine):
    return ARCH.get(machine.lower(), machine.lower())

# SDL's licence (zlib), used when the SDL the build took has no licence file to copy
SDL_LICENCE = '''Copyright (C) 1997-2026 Sam Lantinga <slouken@libsdl.org>

This software is provided 'as-is', without any express or implied
warranty.  In no event will the authors be held liable for any damages
arising from the use of this software.

Permission is granted to anyone to use this software for any purpose,
including commercial applications, and to alter it and redistribute it
freely, subject to the following restrictions:

1. The origin of this software must not be misrepresented; you must not
   claim that you wrote the original software. If you use this software
   in a product, an acknowledgment in the product documentation would be
   appreciated but is not required.
2. Altered source versions must be plainly marked as such, and must not be
   misrepresented as being the original software.
3. This notice may not be removed or altered from any source distribution.
'''

README_LINUX = '''%(name)s %(version)s for Linux (%(machine)s)

Start ./eob: the launcher finds your own copies of the games ("Find games in a folder..."); no game files are in
this package. Settings (eob.ini) and saves (save/) are kept in this folder while it can be written, otherwise in
~/.local/share/EOB64.

Keys the window adds: Ctrl+F1 About, Alt+Enter full screen, Tab the automap, F12 quick-save, Ctrl+I (Eye of the
Beholder III) import an Eye of the Beholder II party.

A menu entry: copy eob64.desktop to ~/.local/share/applications/ and replace the two @DIR@ in it by this folder's
full path.

Built on %(built)s; it needs a C library at least as new as that system's%(sdl)s.
EOB3's MIDI music (Settings, Music: mt32 or gm) goes to an ALSA sequencer port (a synthesiser such as FluidSynth or
Munt, or an interface): midi_device in eob.ini names it, as `aconnect -o` lists it.

Licences: LICENSE (this port's own code, GNU GPL 3 or later) and THIRD-PARTY-LICENSES.txt.
Source and other systems: https://github.com/Buyukcaglar/eob
'''

DESKTOP = '''[Desktop Entry]
Type=Application
Name=Eye of the Beholder Trilogy 64bit
Comment=Eye of the Beholder I-III with your own game files
Exec=@DIR@/eob
Icon=@DIR@/eob64.png
Categories=Game;RolePlaying;
Terminal=false
'''


def version():
    import importlib.util
    spec = importlib.util.spec_from_file_location('port_build', os.path.join(HERE, 'build.py'))
    pb = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(pb)
    return '.'.join(map(str, pb.PORT_VERSION)), pb


def third_party():
    """THIRD-PARTY-LICENSES.txt: the components' notices and licence texts"""
    def text(path, fallback=''):
        if path and os.path.exists(path):
            with open(path, encoding='utf-8', errors='replace') as f:
                return f.read().replace('\f', '').replace('\r\n', '\n')
        return fallback
    sdl = None
    for p in (os.path.join(native.SDL, 'LICENSE.txt'),
              os.path.join(ROOT, 'build', 'sdl3', 'src', 'SDL3-3.4.18', 'LICENSE.txt')):
        if os.path.exists(p):
            sdl = p
    sep = '\n\n' + '-' * 60 + '\n\n'
    parts = [
        'Third-party components of Eye of the Beholder Trilogy 64bit\n\n'
        'SDL 3 (https://libsdl.org), under the zlib licence.\n'
        'Nuked-OPL3, Copyright (C) 2013-2020 Nuke.YKT (https://github.com/nukeykt/Nuked-OPL3), under the GNU Lesser '
        'General Public License 2.1 or later.\n'
        'Source Sans 3, Copyright 2010-2022 Adobe (https://github.com/adobe-fonts/source-sans), the launcher\'s '
        'typeface, under the SIL Open Font License 1.1.\n'
        'stb_truetype by Sean Barrett (https://github.com/nothings/stb), which draws it, public domain or MIT '
        'licence.\n',
        'SDL 3\n\n' + text(sdl, SDL_LICENCE),
        'Nuked-OPL3\n\n' + text(os.path.join(native.OPL, 'LICENSE')),
        'Source Sans 3\n\n' + text(os.path.join(native.FONT, 'LICENSE.md')),
    ]
    return sep.join(parts)


def files(pb):
    """(the executable, the program libraries) of build/port/bin, all present"""
    exe = os.path.join(BIN, 'eob' + native.EXE)
    libs = [os.path.join(BIN, p + native.LIB) for p in PROGRAMS]
    for f in [exe] + libs:
        if not os.path.exists(f):
            raise SystemExit('package: %s missing (run tools/port/build.py)' % f)
    return exe, libs


def sha_file(path):
    with open(path, 'rb') as f:
        h = hashlib.sha256(f.read()).hexdigest()
    with open(path + '.sha256', 'w', encoding='ascii', newline='\n') as f:
        f.write('%s *%s\n' % (h, os.path.basename(path)))


def windows(out, ver, pb):
    exe, libs = files(pb)
    path = os.path.join(out, 'EOB64-v%s-Windows-%s.zip' % (ver, arch(platform.machine())))
    with zipfile.ZipFile(path, 'w', zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for f in [exe, os.path.join(BIN, 'SDL3.dll')] + libs + [os.path.join(ROOT, 'LICENSE')]:
            z.write(f, os.path.basename(f))
        z.writestr('THIRD-PARTY-LICENSES.txt', third_party().replace('\n', '\r\n'))
        z.write(MANIFEST, 'recomplauncher.json')
    return path


def os_name():
    try:
        for line in open('/etc/os-release', encoding='utf-8'):
            if line.startswith('PRETTY_NAME='):
                return line.split('=', 1)[1].strip().strip('"')
    except OSError:
        pass
    return platform.platform()


def linux(out, ver, pb):
    exe, libs = files(pb)
    machine = (native.CROSS or platform.machine()).split('-')[0]
    top = 'EOB64-v%s' % ver
    path = os.path.join(out, 'EOB64-v%s-Linux-%s.tar.gz' % (ver, arch(machine)))
    sdl = os.path.join(BIN, 'libSDL3.so.0')
    own_sdl = os.path.exists(sdl) and native.sdl_local()

    def add(t, name, data, mode=0o644):
        info = tarfile.TarInfo(top + '/' + name)
        info.size, info.mode, info.mtime = len(data), mode, int(os.path.getmtime(exe))
        t.addfile(info, io.BytesIO(data))
    with tarfile.open(path, 'w:gz') as t:
        for f in [exe] + libs + ([sdl] if own_sdl else []):
            with open(f, 'rb') as fh:
                add(t, os.path.basename(f), fh.read(), 0o755)
        with open(os.path.join(ROOT, 'LICENSE'), 'rb') as fh:
            add(t, 'LICENSE', fh.read())
        add(t, 'THIRD-PARTY-LICENSES.txt', third_party().encode())
        add(t, 'README.txt', (README_LINUX % dict(
            name=NAME, version=ver, machine=machine, built=os_name(),
            sdl=' (SDL 3 is in this folder)' if own_sdl else ', and SDL 3.4 or later (libSDL3.so.0)')).encode())
        add(t, 'eob64.png', pb.ico_png(os.path.join(RES, 'eob.ico')))
        add(t, 'eob64.desktop', DESKTOP.encode())
        with open(MANIFEST, 'rb') as fh:
            add(t, 'recomplauncher.json', fh.read())
    return path


def ico_pngs(path):
    """{size: PNG bytes} of an .ico file's PNG images"""
    with open(path, 'rb') as f:
        b = f.read()
    out = {}
    for i in range(int.from_bytes(b[4:6], 'little')):
        e = b[6 + 16 * i:22 + 16 * i]
        size, off = int.from_bytes(e[8:12], 'little'), int.from_bytes(e[12:16], 'little')
        if b[off:off + 8] == b'\x89PNG\r\n\x1a\n':
            out[e[0] or 256] = b[off:off + size]
    return out


def icns(ico):
    """an .icns file from the icon's PNG images: the types that hold a PNG as it is (ic07 128, ic08 256 pixels;
    icp4 16, icp5 32, icp6 64)"""
    pngs = ico_pngs(ico)
    body = b''
    for kind, size in ((b'icp4', 16), (b'icp5', 32), (b'icp6', 64), (b'ic07', 128), (b'ic08', 256)):
        if size in pngs:
            body += kind + (len(pngs[size]) + 8).to_bytes(4, 'big') + pngs[size]
    return b'icns' + (len(body) + 8).to_bytes(4, 'big') + body


def run(cmd):
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode:
        raise SystemExit('package: %s failed\n%s%s' % (' '.join(cmd), r.stdout, r.stderr))
    return r.stdout


def macos(out, ver, pb):
    exe, libs = files(pb)
    archs = run(['lipo', '-archs', exe]).split()
    machine = 'universal' if len(archs) > 1 else archs[0] if archs else platform.machine()
    stage = os.path.join(out, 'macOS')                 # the zip's top: EOB64.app and recomplauncher.json
    shutil.rmtree(stage, ignore_errors=True)
    app = os.path.join(stage, 'EOB64.app')
    mac, res, fw = (os.path.join(app, 'Contents', d) for d in ('MacOS', 'Resources', 'Frameworks'))
    for d in (mac, res, fw):
        os.makedirs(d)
    for f in [exe] + libs:
        shutil.copy2(f, mac)
    # SDL3 into the bundle: the library the executable was linked with, under one name, and the load path to it
    target = os.path.join(mac, 'eob')
    linked = [l.split()[0] for l in run(['otool', '-L', target]).splitlines()[1:] if 'libSDL3' in l or 'SDL3.framework' in l]
    for old in linked:
        src = old
        if old.startswith('@rpath/'):           # a framework or a library found by the run path
            for rp in [l.split()[1] for l in run(['otool', '-l', target]).splitlines() if l.strip().startswith('path ')]:
                cand = os.path.join(rp, old[len('@rpath/'):])
                if os.path.exists(cand):
                    src = cand
        if not os.path.exists(src):
            raise SystemExit('package: SDL3 (%s) not found' % old)
        dst = os.path.join(fw, 'libSDL3.0.dylib')
        shutil.copy2(os.path.realpath(src), dst)
        os.chmod(dst, 0o755)
        run(['install_name_tool', '-id', '@executable_path/../Frameworks/libSDL3.0.dylib', dst])
        run(['install_name_tool', '-change', old, '@executable_path/../Frameworks/libSDL3.0.dylib', target])
    if not linked:
        raise SystemExit('package: eob is not linked with SDL3 as a dynamic library')
    # the build machine's run paths (SDL's library folder) are not needed now and would name its folders
    for rp in sorted(set(l.split()[1] for l in run(['otool', '-l', target]).splitlines()
                         if l.strip().startswith('path '))):
        run(['install_name_tool', '-delete_rpath', rp, target])
    with open(os.path.join(res, 'eob.icns'), 'wb') as f:
        f.write(icns(os.path.join(RES, 'eob.ico')))
    shutil.copy2(os.path.join(ROOT, 'LICENSE'), res)
    with open(os.path.join(res, 'THIRD-PARTY-LICENSES.txt'), 'w', encoding='utf-8', newline='\n') as f:
        f.write(third_party())
    with open(os.path.join(app, 'Contents', 'Info.plist'), 'wb') as f:
        plistlib.dump({
            'CFBundleName': 'EOB64', 'CFBundleDisplayName': NAME, 'CFBundleIdentifier': BUNDLE_ID,
            'CFBundleExecutable': 'eob', 'CFBundleIconFile': 'eob', 'CFBundlePackageType': 'APPL',
            'CFBundleShortVersionString': ver, 'CFBundleVersion': ver, 'CFBundleInfoDictionaryVersion': '6.0',
            'NSHighResolutionCapable': True, 'LSApplicationCategoryType': 'public.app-category.role-playing-games',
            'NSHumanReadableCopyright': 'Copyright (c) 2026 Onur BUYUKCAGLAR; GNU GPL 3 or later',
        }, f)
    # changed load commands end the linker's own signature: sign again (ARM64 needs a signature to run), ad hoc or
    # with the developer's identity (hardened runtime, timestamp: what notarisation asks for), inside out
    ident = os.environ.get('EOB_CODESIGN_IDENTITY')
    sign = ['codesign', '--force', '-s', ident, '--options', 'runtime', '--timestamp'] if ident else \
        ['codesign', '--force', '-s', '-']
    for f in [os.path.join(fw, 'libSDL3.0.dylib')] + [os.path.join(mac, os.path.basename(l)) for l in libs] + [target]:
        run(sign + [f])
    run(sign + [app])
    if ident:
        run(['codesign', '--verify', '--deep', '--strict', app])
    # RecompLauncher's description beside the bundle (outside it: the bundle's signature stays whole)
    shutil.copy2(MANIFEST, os.path.join(stage, 'recomplauncher.json'))
    path = os.path.join(out, 'EOB64-v%s-macOS-%s.zip' % (ver, arch(machine)))

    def pack():
        if os.path.exists(path):
            os.remove(path)
        # the folder's contents at the top, modes kept; no extended attributes (._ files in the zip)
        run(['ditto', '-c', '-k', '--norsrc', '--noextattr', '--noqtn', '--noacl', stage, path])
    pack()
    profile = os.environ.get('EOB_NOTARY_PROFILE')
    if profile:
        # Apple's notary service (a keychain profile of xcrun notarytool store-credentials), then the ticket
        # stapled to the bundle and the zip made again with it
        if not ident:
            raise SystemExit('package: EOB_NOTARY_PROFILE needs EOB_CODESIGN_IDENTITY')
        r = subprocess.run(['xcrun', 'notarytool', 'submit', path, '--keychain-profile', profile, '--wait',
                            '--timeout', '30m'], capture_output=True, text=True)
        sub = [l.split(':', 1)[1].strip() for l in r.stdout.splitlines() if l.strip().startswith('id:')]
        status = [l.split(':', 1)[1].strip() for l in r.stdout.splitlines() if l.strip().startswith('status:')]
        print('  notarisation %s: %s' % (sub[0] if sub else '?', status[-1] if status else r.stderr.strip()))
        if r.returncode or not status or status[-1] != 'Accepted':
            raise SystemExit('package: notarisation failed\n' + r.stdout + r.stderr)
        run(['xcrun', 'stapler', 'staple', app])
        pack()
    return path


def check(path, out, replay):
    """the unpacked package's executable: --detect on a working copy, and a replay against the oracle's schedule"""
    un = os.path.join(out, 'unpacked')
    shutil.rmtree(un, ignore_errors=True)
    os.makedirs(un)
    if native.MAC:
        run(['ditto', '-x', '-k', path, un])
        exe = os.path.join(un, 'EOB64.app', 'Contents', 'MacOS', 'eob')
    elif native.WIN:
        with zipfile.ZipFile(path) as z:
            z.extractall(un)
        exe = os.path.join(un, 'eob.exe')
    else:
        with tarfile.open(path) as t:
            t.extractall(un, filter='data')
        exe = os.path.join(un, os.listdir(un)[0], 'eob')
    work = os.path.join(ROOT, 'build', 'work', 'eob1-1.7-cd')
    r = subprocess.run([exe, '--detect', work], capture_output=True, text=True)
    print('  detect: %s' % (r.stdout.strip().splitlines() or ['(nothing)'])[0])
    ok = r.returncode == 0 and 'eob1' in r.stdout
    rec = os.path.join(ROOT, 'build', 'port', 'check', replay, 'oracle')    # the oracle's record, not run again
    if not os.path.exists(os.path.join(rec, replay + '.sched')):
        raise SystemExit('package: no oracle record %s (run tools/port/check.py first)' % rec)
    shutil.rmtree(os.path.join(out, 'check'), ignore_errors=True)
    shutil.copytree(rec, os.path.join(out, 'check', replay, 'oracle'))
    c = subprocess.run([sys.executable, '-I', os.path.join(HERE, 'check.py'), '--reuse', '--out',
                        os.path.join(out, 'check'), os.path.join(ROOT, 'tests', 'replays', replay + '.txt')],
                       capture_output=True, text=True, env=dict(os.environ, EOB_EXE=exe))
    print('  ' + (c.stdout.strip().splitlines() or ['(no output)'])[0])
    return ok and c.returncode == 0


def main(argv):
    out = os.path.join(ROOT, 'build', 'package')
    if '--out' in argv:
        out = os.path.abspath(argv[argv.index('--out') + 1])
    os.makedirs(out, exist_ok=True)
    ver, pb = version()
    path = (windows if native.WIN else macos if native.MAC else linux)(out, ver, pb)
    sha_file(path)
    print('%s (%d bytes)' % (os.path.relpath(path, ROOT), os.path.getsize(path)))
    if '--check' in argv:
        i = argv.index('--check')
        replay = argv[i + 1] if i + 1 < len(argv) and not argv[i + 1].startswith('-') else 'eob1-intro'
        if not check(path, out, replay):
            print('package: the unpacked package failed its check')
            return 1
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
