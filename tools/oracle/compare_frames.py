# SPDX-License-Identifier: GPL-2.0-or-later
"""Oracle cross-check against DOSBox-X (docs/91-phase0.md WP9, exit criterion E3).

Usage: python -I tools/oracle/compare_frames.py <replay.txt> <dosbox frames.tsv> [--until-mark NAME] [--game-dir D]
                                               [--stable SECONDS] [--out DIR]
  Runs the replay in the harness up to the mark (or its end), converts every distinct mode-13h frame to 320x200 RGB24
  the way the VGA DAC expands it, and looks for those images in a DOSBox-X capture reduced by dosbox_ref.py.
  Timing differs between the two (the harness counts instructions, DOSBox-X counts cycles), and the games draw
  effects a few lines or palette steps at a time, so a frame caught while drawing is in progress depends on timing.
  The check therefore uses stable frames: images shown for at least --stable seconds (default 0.2) in one run must
  appear in the other, in the same order (ordered subsequence: each is searched for after the previous match).
  DOSBox-X frames after the one matching the last stable harness frame are left out (the capture runs for whole
  seconds and usually goes on past the replay's end).
  All frames are counted too, for information. Exit status 0 when every stable frame was found in order both ways.
  With --out, the stable harness frames not found are written as DIR/miss_<tick>.png.
Text-mode frames are skipped (DOSBox-X captures them at a different size).
GPL-2.0-or-later because it runs the harness, which links Unicorn.
"""
import os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path[:0] = [HERE, os.path.join(ROOT, 'tools'), os.path.join(ROOT, 'tests')]
import dosbox_ref  # noqa: E402
import oracle  # noqa: E402
import replay as rp  # noqa: E402


def harness_frames(replay_path, until_mark=None, game_dir=None):
    """[(tick, rgb sha1, rgb bytes, seconds shown)] of the distinct graphics frames up to the mark."""
    r = rp.load(replay_path)
    out = os.path.join(ROOT, 'build', 'oracle', 'compare-' + os.path.splitext(os.path.basename(replay_path))[0])
    s = oracle.Session(r, oracle.game_dir_for(r.game, game_dir), out, quiet=True)
    frames = []
    done = []

    def listen(kind, payload):
        if kind == 'frame':
            k, data = s.screen()
            if k == 'G':
                rgb = dosbox_ref.rgb_of(data[:64000], data[64000:])
                h = dosbox_ref.rgb_hash(rgb)
                if not frames or frames[-1][1] != h:
                    frames.append([s.m.tick, h, rgb, s.m.now])
        elif kind == 'mark' and until_mark and payload.split()[0] == until_mark:
            done.append(True)

    s.listeners.append(listen)
    s.run(stop=lambda: bool(done) or s.m.tick >= r.end)
    s.close()
    if until_mark and not done:
        raise SystemExit('mark %r not reached' % until_mark)
    for k, f in enumerate(frames):              # instruction count when shown -> seconds shown
        f[3] = ((frames[k + 1][3] if k + 1 < len(frames) else s.m.now) - f[3]) / r.ips
    return [tuple(f) for f in frames]


def load_tsv(path):
    """[(first video frame, rgb sha1, seconds shown)] from dosbox_ref.py's frames.tsv."""
    rows = []
    for line in open(path, encoding='utf-8'):
        if line.startswith('#') or line.startswith('index'):
            continue
        _i, vf, n, h = line.split('\t')
        rows.append((int(vf), h.strip(), int(n) / dosbox_ref.FRAME_HZ))
    return rows


def match(seq, ref):
    """Ordered subsequence match of seq [(key, hash)] in ref [(key, hash)]: [(key, hash, ref key or None)]."""
    pos = {}
    for k, (_key, h) in enumerate(ref):
        pos.setdefault(h, []).append(k)
    at = 0
    out = []
    for key, h in seq:
        nxt = next((k for k in pos.get(h, ()) if k >= at), None)
        if nxt is None:
            out.append((key, h, None))
        else:
            out.append((key, h, ref[nxt][0]))
            at = nxt + 1
    return out


def compare(frames, ref, stable=0.2):
    """Statistics for harness frames against DOSBox-X rows; see the module docstring."""
    h_all = [(t, h) for t, h, _rgb, _sec in frames]
    d_all = [(vf, h) for vf, h, _sec in ref if not h.startswith('size')]
    h_st = [(t, h) for t, h, _rgb, sec in frames if sec >= stable]
    d_st = [(vf, h) for vf, h, sec in ref if sec >= stable and not h.startswith('size')]
    hm = match(h_st, d_all)
    last = max((v for _k, _h, v in hm if v is not None), default=None)
    if last is not None:                        # DOSBox-X ran on past the harness: compare only the common span
        d_st = [(vf, h) for vf, h in d_st if vf <= last]
    dm = match(d_st, h_all)
    res = dict(harness_frames=len(h_all), dosbox_frames=len(d_all),
               all_found=sum(1 for _k, _h, v in match(h_all, d_all) if v is not None),
               harness_stable=len(h_st), harness_stable_found=sum(1 for _k, _h, v in hm if v is not None),
               dosbox_stable=len(d_st), dosbox_stable_found=sum(1 for _k, _h, v in dm if v is not None),
               harness_misses=[(k, h) for k, h, v in hm if v is None],
               dosbox_misses=[(k, h) for k, h, v in dm if v is None])
    res['ok'] = not res['harness_misses'] and not res['dosbox_misses']
    return res


def main(argv):
    if len(argv) < 2:
        print(__doc__)
        return 2
    pos, o = oracle.opts(argv, (), ('--until-mark', '--game-dir', '--out', '--stable'))
    frames = harness_frames(pos[0], o.get('--until-mark', [None])[0], o.get('--game-dir', [None])[0])
    stable = float(o.get('--stable', ['0.2'])[0])
    r = compare(frames, load_tsv(pos[1]), stable)
    print('all frames: harness %d, DOSBox-X %d; harness frames found in order: %d'
          % (r['harness_frames'], r['dosbox_frames'], r['all_found']))
    print('stable frames (>= %.2f s): harness %d/%d found in DOSBox-X, DOSBox-X %d/%d found in harness'
          % (stable, r['harness_stable_found'], r['harness_stable'], r['dosbox_stable_found'], r['dosbox_stable']))
    for t, h in r['harness_misses'][:10]:
        print('  harness frame not in DOSBox-X: tick %d %s' % (t, h))
    for vf, h in r['dosbox_misses'][:10]:
        print('  DOSBox-X frame not in harness: video frame %d %s' % (vf, h))
    print('OK' if r['ok'] else 'MISMATCH')
    out = o.get('--out', [None])[0]
    if out:
        os.makedirs(out, exist_ok=True)
        by_tick = {t: rgb for t, _h, rgb, _sec in frames}
        for t, _h in r['harness_misses'][:20]:
            oracle.png_rgb(os.path.join(out, 'miss_%06d.png' % t), by_tick[t], 320, 200)
    return 0 if r['ok'] else 1


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
