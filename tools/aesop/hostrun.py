# SPDX-License-Identifier: GPL-3.0-or-later
"""Runs the native eob3 executable (tools/port/build.py eob3) on a replay's input without showing a window (SDL's
dummy video and audio drivers): a smoke test of the host (docs/99-phase5.md WP12). The replay's mouse and key events
are delivered at their 70 Hz ticks of the wall clock; at each `mark` the screen is written to OUT/<name>.png.
The saves go to a scratch copy (OUT/save), so the user's own are not touched. With --chgen, the character
generator the game launches (WP11, in process) takes its input from EVENTS (tools/port/run.py's events.txt of a CHGEN
replay, at the PC's 18.2 Hz ticks from its start), and its last screen is OUT/chgen.png. A replay that seeds
TRANSFER.SAV (CHARCOPY's copy of an EOB2 save, eob3-summon) hands it to the host's EOB2 import: the seed is written
to OUT/EOB2.SAV and the host started with --import-eob2 on it.

    python tools/aesop/hostrun.py REPLAY OUT [--chgen EVENTS] [--host-arg ARG]...

--host-arg passes ARG on to the host as it is (--quicksave TICK ...).
"""
import os, shutil, struct, subprocess, sys, zlib

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, os.path.join(ROOT, 'tools', 'oracle'))
import replay as rp  # noqa: E402

EXE = os.path.join(ROOT, 'build', 'port', 'bin', 'eob' + ('.exe' if os.name == 'nt' else ''))    # --play eob3
SCAN_ASCII = {0x01: 0x1B, 0x0E: 0x08, 0x0F: 0x09, 0x1C: 0x0D, 0x39: 0x20}


def bios_codes(codes):
    """a key-down's set-1 codes as the BIOS code INTRFACE reads (E0 keys: E0 as the character)"""
    if codes[0] == 0xE0:
        return codes[1] << 8 | 0xE0
    sc = codes[0]
    return sc << 8 | SCAN_ASCII.get(sc, 0)


def events(path):
    out, end = [], None
    rep = rp.load(path)
    for ev in rep.events:
        tick, kind, args = ev[0], ev[2], ev[3]
        if kind == 'mouse':
            out.append('%d m %d %d %d' % (tick, args[0], args[1], args[2]))
        elif kind == 'key' and args[0] == 'down' and args[1][0] not in (0x2A, 0x36, 0x1D, 0x38):
            out.append('%d k %x' % (tick, bios_codes(args[1])))
        elif kind == 'mark':
            out.append('%d mark %s' % (tick, args[0]))
    end = rep.end
    if end is not None:
        out.append('%d end' % end)
    return out


def ppm_to_png(src, dst):
    with open(src, 'rb') as f:
        data = f.read()
    parts = data.split(b'\n', 3)
    w, h = map(int, parts[1].split())
    px = parts[3]
    raw = b''.join(b'\0' + px[y * w * 3:(y + 1) * w * 3] for y in range(h))
    chunk = lambda t, d: struct.pack('>I', len(d)) + t + d + struct.pack('>I', zlib.crc32(t + d) & 0xFFFFFFFF)
    with open(dst, 'wb') as f:
        f.write(b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', w, h, 8, 2, 0, 0, 0)) +
                chunk(b'IDAT', zlib.compress(raw, 9)) + chunk(b'IEND', b''))


def main(argv):
    if len(argv) < 2:
        raise SystemExit(__doc__)
    path, out = argv[0], argv[1]
    chgen = argv[argv.index('--chgen') + 1] if '--chgen' in argv else None
    os.makedirs(out, exist_ok=True)
    ev = os.path.join(out, 'events.txt')
    with open(ev, 'w', encoding='utf-8', newline='\n') as f:
        f.write('\n'.join(events(path)) + '\n')
    save = os.path.join(out, 'save')
    shutil.rmtree(save, ignore_errors=True)
    env = dict(os.environ, SDL_VIDEODRIVER='dummy', SDL_AUDIODRIVER='dummy', SDL_RENDER_DRIVER='software')
    if chgen:
        env.update(EOB3_CHGEN_EVENTS=os.path.abspath(chgen), EOB3_CHGEN_SHOT=os.path.join(out, 'chgen.ppm'))
    cmd = [EXE, '--play', 'eob3', '--save', save, '--events', ev, '--shots', out]
    cmd += [argv[i + 1] for i, a in enumerate(argv) if a == '--host-arg']
    for name, data in rp.load(path).seed:
        if name == 'TRANSFER.SAV':
            with open(os.path.join(out, 'EOB2.SAV'), 'wb') as f:
                f.write(data)
            cmd += ['--import-eob2', os.path.join(out, 'EOB2.SAV')]
    r = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=600)
    sys.stderr.write(r.stderr)
    for f in sorted(os.listdir(out)):
        if f.endswith('.ppm'):
            ppm_to_png(os.path.join(out, f), os.path.join(out, f[:-4] + '.png'))
            os.remove(os.path.join(out, f))
            print('screen', os.path.join(out, f[:-4] + '.png'))
    print('exit', r.returncode)
    return r.returncode


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
