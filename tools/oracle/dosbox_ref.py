# SPDX-License-Identifier: GPL-3.0-or-later
"""Reference runs in DOSBox-X (docs/91-phase0.md WP9): boot a game with a pinned configuration, capture video
(AVI/ZMBV), reduce it to the sequence of distinct frames and write it in the oracle's frame-hash form.

Usage: python -I tools/oracle/dosbox_ref.py <variant> [--seconds N] [--keys "4 1 y"] [--wait S] [--pace S]
                                           [--out DIR] [--game-dir D] [--frames] [--keep-avi]
                                           [--machine M] [--seed FILE]
  The configuration is tools/dosbox/<variant>.conf; the game is a materialized copy (tools/gamedir.py) in
  DIR/game, so DOSBox-X never sees _references/ or _extracted/. Keys are DOSBox-X AUTOTYPE names, typed after
  --wait seconds, --pace seconds apart. Writes DIR/frames.tsv: index, first video frame, repeat count, SHA-1 of the
  320x200 RGB24 image (DOSBox-X captures 32-bit video, so frames are compared in RGB); DIR/frames/*.png with --frames.
Default DIR: build/dosbox/<variant>/
"""
import glob, hashlib, os, re, shutil, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path[:0] = [HERE, os.path.join(ROOT, 'tools'), os.path.join(ROOT, 'tests')]
import zmbv  # noqa: E402

DOSBOX = os.path.join(ROOT, 'tools', 'external', 'dosbox-x-2026.10.01', 'bin', 'x64', 'Release', 'dosbox-x.exe')
CONF_DIR = os.path.join(ROOT, 'tools', 'dosbox')
FRAME_HZ = 70                                  # mode 13h refresh; DOSBox-X captures one video frame per refresh


def rgb_of(pix, dac):
    """RGB24 image of an index buffer under a 6-bit DAC, expanded like the VGA (v << 2 | v >> 4)."""
    pal = bytes((c << 2) | (c >> 4) for c in dac)
    return b''.join(pal[3 * p:3 * p + 3] for p in pix)


def rgb_hash(rgb):
    return hashlib.sha1(rgb).hexdigest()


def downscale(rgb, w, h):
    """Reduce a capture to 320x200 when DOSBox-X doubled it (640x400)."""
    if (w, h) == (320, 200):
        return rgb
    if (w, h) == (640, 400):
        rows = [rgb[y * w * 3:(y + 1) * w * 3] for y in range(0, h, 2)]
        return b''.join(b''.join(r[x * 3:x * 3 + 3] for x in range(0, w, 2)) for r in rows)
    return None


def distinct(hashes):
    """Collapse consecutive duplicates: [[first video frame index, rgb hash, count]]."""
    out = []
    for i, h in enumerate(hashes):
        if out and out[-1][1] == h:
            out[-1][2] += 1
        else:
            out.append([i, h, 1])
    return out


def run(variant, seconds, keys, wait, pace, out, game_dir=None, png_frames=False, keep_avi=False, machine=None, seed=None):
    import oracle
    out = os.path.abspath(out)
    src = oracle.game_dir_for(variant, game_dir)
    game = os.path.join(out, 'game')
    shutil.rmtree(game, ignore_errors=True)
    shutil.copytree(src, game)
    cap = os.path.join(out, 'capture')
    shutil.rmtree(cap, ignore_errors=True)
    os.makedirs(cap)
    conf = os.path.join(CONF_DIR, variant + '.conf')
    auto = ['@echo off', 'mount c "%s"' % game, 'c:', 'date 01-01-1992', 'time 12:00:00', 'config -avistart']
    seed = seed or os.path.join(CONF_DIR, variant + '.seed')     # --seed: another (EOB2's EGA prefs)
    if os.path.exists(seed):                   # files the game's setup program would write (hex dump per line)
        for line in open(seed, encoding='utf-8'):
            if line.strip() and not line.startswith('#'):
                name, hexdata = line.split()
                with open(os.path.join(game, name), 'wb') as f:
                    f.write(bytes.fromhex(hexdata))
    if keys:
        auto.append('autotype -w %s -p %s %s' % (wait, pace, keys))
    auto.append(open(os.path.join(CONF_DIR, variant + '.run'), encoding='utf-8').read().strip()
                if os.path.exists(os.path.join(CONF_DIR, variant + '.run')) else 'START.EXE')
    run_conf = os.path.join(out, 'run.conf')
    with open(run_conf, 'w', encoding='utf-8', newline='\r\n') as f:
        text = open(conf, encoding='utf-8').read()
        if machine:                            # another machine (tandy: EOB1's Tandy mode)
            text = re.sub(r'(?m)^machine=.*$', 'machine=' + machine, text)
        f.write(text)
        f.write('\n[capture]\ncaptures=%s\ncapture format=avi-zmbv\nskip encoding unchanged frames=false\n' % cap)
        f.write('\n[autoexec]\n' + '\n'.join(auto) + '\n')
    cmd = [DOSBOX, '-conf', run_conf, '-fastlaunch', '-nomenu', '-nogui', '-time-limit', str(seconds)]
    # Headless: SDL's dummy drivers open no window and no audio device; the AVI capture still records.
    env = dict(os.environ, SDL_VIDEODRIVER='dummy', SDL_AUDIODRIVER='dummy')
    subprocess.run(cmd, cwd=out, env=env, timeout=seconds + 60)
    avis = sorted(glob.glob(os.path.join(cap, '*.avi')))
    if not avis:
        raise SystemExit('DOSBox-X wrote no capture in %s' % cap)
    hashes = []
    pngdir = os.path.join(out, 'frames')
    if png_frames:
        shutil.rmtree(pngdir, ignore_errors=True)
        os.makedirs(pngdir)
    for avi in avis:
        for rgb, w, h in zmbv.decode(avi):
            small = downscale(rgb, w, h)
            hh = rgb_hash(small) if small is not None else 'size%dx%d' % (w, h)
            if png_frames and (not hashes or hashes[-1] != hh) and small is not None:
                oracle.png_rgb(os.path.join(pngdir, 'd%05d.png' % len(hashes)), small, 320, 200)
            hashes.append(hh)
    if not keep_avi:
        for a in avis:
            os.remove(a)
    d = distinct(hashes)
    with open(os.path.join(out, 'frames.tsv'), 'w', encoding='utf-8', newline='\n') as f:
        f.write('# distinct frames of a DOSBox-X capture (tools/oracle/dosbox_ref.py), SHA-1 of 320x200 RGB24\n')
        f.write('index\tvideo_frame\tcount\trgb_sha1\n')
        for k, (i, h, n) in enumerate(d):
            f.write('%d\t%d\t%d\t%s\n' % (k, i, n, h))
    print('%s: %d video frames, %d distinct -> %s' % (variant, len(hashes), len(d), os.path.join(out, 'frames.tsv')))
    return d


def main(argv):
    if not argv:
        print(__doc__)
        return 2
    import oracle
    pos, o = oracle.opts(argv, ('--frames', '--keep-avi'), ('--seconds', '--keys', '--wait', '--pace', '--out', '--game-dir', '--machine', '--seed'))
    variant = pos[0]
    out = o.get('--out', [os.path.join(ROOT, 'build', 'dosbox', variant)])[0]
    os.makedirs(out, exist_ok=True)
    run(variant, int(o.get('--seconds', ['60'])[0]), o.get('--keys', [''])[0], o.get('--wait', ['3'])[0],
        o.get('--pace', ['1'])[0], out, o.get('--game-dir', [None])[0], '--frames' in o, '--keep-avi' in o,
        o.get('--machine', [None])[0], o.get('--seed', [None])[0])
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
