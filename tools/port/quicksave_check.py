# SPDX-License-Identifier: GPL-3.0-or-later
"""The quick-save's check (docs/9c-phase8.md E5) for EOB1 and EOB2, headless on the native build:

1. the camp replay (tests/replays/<game>-camp.txt) played with --quicksave N: the host saves through the game's own
   saveGame at the N-th turn of the dungeon, after the replay's own save and load (EOB1 EOBDATA.SAV; EOB2 slot 5,
   EOBDATA5.SAV, named QUICK SAVE);
2. that save loaded by the game's own Load: the save-and-load replay (<game>-saveload.txt), its seed replaced by the
   quick-save (EOB2: as slot 0, with the run's LEVELS.TMP), cut after its mark `loaded`, played with --quicksave 1;
3. the second quick-save, at the first turn after the load, must equal the first byte for byte.

Usage: python -I tools/port/quicksave_check.py [eob1] [eob2] [--out DIR]     (default: both, build/port/quicksave)
"""
import os, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, '..', '..'))
REPLAYS = os.path.join(ROOT, 'tests', 'replays')
GAMES = {'eob1': ('EOBDATA.SAV', 'EOBDATA.SAV', 20000), 'eob2': ('EOBDATA5.SAV', 'EOBDATA0.SAV', 20000)}


def run(replay, out, turn):
    cmd = [sys.executable, '-I', os.path.join(HERE, 'run.py'), replay, '--out', out, '--host-arg', '--quicksave',
           '--host-arg', str(turn), '--log']
    subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    log = os.path.join(out, 'host.log')
    text = open(log, encoding='utf-8', errors='replace').read() if os.path.exists(log) else ''
    return 'quick-save: saved' in text


def seeded(game, save, levels, path):
    """the save-and-load replay with the quick-save as its save, cut after the load"""
    seed_name = GAMES[game][1]
    out, cut = [], None
    for line in open(os.path.join(REPLAYS, game + '-saveload.txt'), encoding='utf-8').read().splitlines():
        if line.startswith('seed'):
            name = line.split()[1]
            if name == seed_name:
                line = 'seed  %s %s' % (name, save.hex().upper())
            elif name == 'LEVELS.TMP' and levels is not None:
                line = 'seed  LEVELS.TMP %s' % levels.hex().upper()
        elif line.startswith('@'):
            tick = int(line[1:].split()[0])
            if cut is not None and tick > cut:
                continue
            if line.split()[1:3] == ['mark', 'loaded']:
                cut = tick
        elif line.startswith('end'):
            line = 'end   @%d' % (cut + 100)
        out.append(line)
    with open(path, 'w', encoding='utf-8', newline='\n') as fh:
        fh.write('\n'.join(out) + '\n')


def check(game, base):
    name, _seed, turn = GAMES[game]
    first = os.path.join(base, game, 'quicksave')
    if not run(os.path.join(REPLAYS, game + '-camp.txt'), first, turn):
        return False, 'no quick-save in %s-camp at turn %d' % (game, turn)
    save = open(os.path.join(first, 'overlay', name), 'rb').read()
    lv = os.path.join(first, 'overlay', 'LEVELS.TMP')
    levels = open(lv, 'rb').read() if game == 'eob2' and os.path.exists(lv) else None
    if game == 'eob2' and not save.startswith(b'QUICK SAVE'):
        return False, '%s is not named QUICK SAVE' % name
    replay = os.path.join(base, game, 'load.txt')
    seeded(game, save, levels, replay)
    second = os.path.join(base, game, 'load')
    if not run(replay, second, 1):
        return False, 'no quick-save after the load'
    again = open(os.path.join(second, 'overlay', name), 'rb').read()
    if again != save:
        diff = sum(1 for a, b in zip(again, save) if a != b) + abs(len(again) - len(save))
        return False, 'the quick-save after the load differs from the one loaded (%d bytes)' % diff
    return True, '%s (%d bytes) saved, loaded by the game, saved again: equal' % (name, len(save))


def main(argv):
    games = [a for a in argv if a in GAMES] or sorted(GAMES)
    base = argv[argv.index('--out') + 1] if '--out' in argv else os.path.join(ROOT, 'build', 'port', 'quicksave')
    ok = True
    for g in games:
        good, msg = check(g, base)
        print('%s: %s %s' % (g, 'OK' if good else 'FAIL', msg))
        ok = ok and good
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
