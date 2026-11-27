# SPDX-License-Identifier: GPL-3.0-or-later
"""The MIDI music's check (docs/9c-phase8.md E6), without a MIDI device: EOB3's cut-scenes (their songs on the XMIDI
player of src/aesop/music.c) played by src/aesop/cinerun.c on the oracle's clock, twice each, the messages the music
sends to a device written to a file (EOB_CINE_MIDI): as music=mt32 and as music=gm. Checked:

* the MT-32 stream has notes, program changes and controllers; its system exclusive messages, if the song has any,
  are Roland's (F0 41 ... F7);
* the General MIDI stream is the MT-32 stream without system exclusive messages, each program change (not on the
  rhythm channel 10) through music.c's mt32_gm table, every other message the same, in the same order;
* both streams are the same on a second run (the player's time is the oracle's, not the wall clock).

Usage: python -I tools/aesop/midi_check.py [SCENE...] [--out DIR]     (scenes 1-4; default all)
"""
import os, re, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, HERE)
import cine_check  # noqa: E402


def gm_table():
    src = open(os.path.join(ROOT, 'src', 'aesop', 'music.c'), encoding='utf-8').read()
    body = re.search(r'mt32_gm\[128\] = \{([^}]*)\}', src).group(1)
    return [int(x) for x in re.findall(r'\d+', body)]


def stream(scene, path, gm):
    env = dict(os.environ, EOB_CINE_MIDI=path)
    env.pop('EOB_CINE_MIDI_GM', None)
    if gm:
        env['EOB_CINE_MIDI_GM'] = '1'
    gff = os.path.join(cine_check.WORK, cine_check.GFF[scene])
    subprocess.run([cine_check.build(), gff, str(scene), os.devnull], env=env, capture_output=True)
    if not os.path.exists(path):
        return []
    return [bytes.fromhex(l) for l in open(path, encoding='ascii').read().split('\n') if l.strip()]


def check(scene, out, table):
    mt = stream(scene, os.path.join(out, 'scene%d-mt32.txt' % scene), False)
    gm = stream(scene, os.path.join(out, 'scene%d-gm.txt' % scene), True)
    again = stream(scene, os.path.join(out, 'scene%d-mt32-again.txt' % scene), False)
    sysex = [m for m in mt if m[0] == 0xF0]
    want = []
    for m in mt:
        if m[0] == 0xF0:
            continue
        if m[0] & 0xF0 == 0xC0 and m[0] & 0x0F != 9:
            m = bytes((m[0], table[m[1] & 127]))
        want.append(m)
    kinds = {m[0] & 0xF0 for m in mt if m[0] != 0xF0}
    bad = next((i for i in range(min(len(want), len(gm))) if want[i] != gm[i]), None)
    return [
        ('notes, programs and controllers in the MT-32 stream (%d messages)' % len(mt),
         {0x90, 0xC0, 0xB0} <= kinds),
        ('its %d system exclusive messages are Roland\'s' % len(sysex),
         all(s[1] == 0x41 and s[-1] == 0xF7 for s in sysex)),
        ('the GM stream: no system exclusive, programs mapped, the rest equal (%d messages)' % len(gm),
         len(want) == len(gm) and bad is None),
        ('the same stream on a second run', again == mt),
    ]


def main(argv):
    scenes = [int(a) for a in argv if a.isdigit()] or sorted(cine_check.GFF)
    out = argv[argv.index('--out') + 1] if '--out' in argv else os.path.join(ROOT, 'build', 'aesop', 'midi')
    os.makedirs(out, exist_ok=True)
    table = gm_table()
    ok = True
    for s in scenes:
        for what, good in check(s, out, table):
            print('scene %d %s %s' % (s, 'ok  ' if good else 'FAIL', what))
            ok = ok and good
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
