# SPDX-License-Identifier: GPL-3.0-or-later
"""The automap's scripted UI tests (docs/9a-phase6.md WP8, exit criterion A4).

Usage: python -I tools/inspect/automap_ui.py [--update] [--out DIR] [CASE...]

Each case reruns one replay's native side from tools/inspect/check.py's outputs (build/inspect/check/<replay>: the
EOB1/EOB2 hosts on the oracle's schedule, EOB3's vmrun on its VM schedule) and, when the replay ends, drives the
automap's UI with a script (src/automap/automap.h am_script: keys, typing, mouse moves, shots). Every screen it
draws is a PNG in DIR/<case>/ (default build/inspect/automap_ui), hashed (SHA-1) against
tests/golden/automap/ui.hashes; --update writes the hashes. The PNGs show the game's own level data and stay in
build/; only their hashes are kept. Sidecars go to DIR/<case>/automap/, never to the game's directories; the
sidecars the replays that save leave (exploration stored per slot and restored with it, A3) are hashed too.
"""
import hashlib, os, shutil, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, '..', '..'))
sys.path[:0] = [os.path.join(ROOT, 'tools', 'port'), os.path.join(ROOT, 'tools', 'oracle'),
                os.path.join(ROOT, 'tools', 'aesop')]
GOLDEN = os.path.join(ROOT, 'tests', 'golden', 'automap', 'ui.hashes')
CHECK = os.path.join(ROOT, 'build', 'inspect', 'check')

# What every case runs: the map opened, every layer and mode switched, a note written and shown, the zoom, the pan,
# the level browser and the side panel, a shot after each step.
SCRIPT = '''size 640 400
key tab
shot open
key m
key i
key w
key b
shot layers
key n
shot notes_off
key n
key a
type Secret door here
key enter
shot note
mouse party
shot hover_note
mouse 320 200
shot hover
key z
shot peek
key z
key pgup
key pgup
shot zoom
key left
key up
shot pan
key home
key pgdn
key pgdn
key ]
shot browse_next
key [
key [
shot browse_prev
key home
reveal 1
shot reveal
reveal 0
size 160 400
panel panel
size 320 200
shot small
key esc
shot closed
'''

# The cases: replays; those that save and restore (A3) also have their sidecars hashed. The first of each game
# also renders every level (tests/golden/automap/<game>.levels) revealed.
CASES = ('eob1-camp', 'eob1-saveload', 'eob2-combat', 'eob2-saveload', 'eob3-tomb', 'eob3-camp')
ALL_LEVELS = ('eob1-camp', 'eob2-combat', 'eob3-tomb')


def levels_script(game):
    out = ['reveal 1', 'size 640 400']
    for line in open(os.path.join(ROOT, 'tests', 'golden', 'automap', game + '.levels')):
        name = line.split()[0]
        level, _, sub = name.partition('.')
        tag = name.replace('.', '_')
        out += ['level %d %s' % (int(level), sub or '0'), 'shot level%s_plain' % tag]
    return '\n'.join(out + ['reveal 0', 'key home', '']) + '\n'


# The debug tools (A7) in a case of each game that ends in the dungeon: a character's fields changed by the game's rules (read back with
# "state"), healing, spells, identify, reveal, a teleport to the square ahead, then a save: its sidecar is marked.
DEBUG_CASES = {'eob1-camp': 'EOBDATA.SAV', 'eob2-combat': 'EOBDATA1.SAV', 'eob3-camp': 'SAVEGAME\\ITEMS_02.BIN'}
DEBUG = '''debug 1
key f2
key 1
state dbg_before
key left
key left
state dbg_hp
key h
key down
key down
key down
key right shift
key right
state dbg_str
key s
key i
key r
shot dbg_panel
key f2
mouse ahead
key f2
key g
state dbg_after
shot dbg_teleport
key f2
file %s 1
debug 0
'''


def script_for(case):
    s = SCRIPT
    if case in ALL_LEVELS:              # before the final close
        s = s.replace('key esc\nshot closed\n', levels_script(case[:4]) + 'key esc\nshot closed\n')
    if case in DEBUG_CASES:
        s = s.replace('key esc\nshot closed\n', DEBUG % DEBUG_CASES[case] + 'key esc\nshot closed\n')
    return s


def run_case(case, out):
    """The case's PNGs and sidecars ({name: path}) after its replay and the script."""
    replay = case
    base = os.path.join(CHECK, replay)
    shutil.rmtree(out, ignore_errors=True)
    shots = os.path.join(out, 'shots')
    os.makedirs(shots)
    script = os.path.join(out, 'script.txt')
    with open(script, 'w', newline='\n') as fh:
        fh.write(script_for(case))
    am = ['--automap-dir', out, '--automap-script', script, '--automap-shots', shots]
    if case.startswith('eob3'):
        import vm
        root = os.path.join(out, 'root')               # the game's files as the oracle found them, a scratch copy
        shutil.copytree(os.path.join(os.path.dirname(vm.RES), 'SAVEGAME'), os.path.join(root, 'SAVEGAME'))
        if os.path.isdir(os.path.join(base, 'seeds')):
            shutil.copytree(os.path.join(base, 'seeds'), root, dirs_exist_ok=True)
        cmd = [vm.build(), vm.RES, 'start', '--sched', os.path.join(base, 'vmsched.txt'),
               '--trace', os.path.join(out, 'vmtrace.txt'), '--root', root]
        if os.path.exists(os.path.join(base, 'helpers.txt')):
            cmd += ['--helpers', os.path.join(base, 'helpers.txt')]
    else:
        import run
        import replay as rp
        r = rp.load(os.path.join(ROOT, 'tests', 'replays', replay + '.txt'))
        cmd = run.host_command(r, os.path.join(out, 'native'))
        cmd += ['--schedule', os.path.join(base, 'oracle', replay + '.sched'),
                '--digests', os.path.join(out, 'native.digests'), '--stride', '1']
    if not os.path.exists(os.path.join(base, 'vmsched.txt' if case.startswith('eob3') else 'oracle')):
        raise SystemExit('%s: no %s; run tools/inspect/check.py %s first' % (case, base, replay))
    r = subprocess.run(cmd + am, capture_output=True, text=True, cwd=ROOT)
    with open(os.path.join(out, 'stderr.txt'), 'w') as fh:
        fh.write(r.stderr)
    if 'automap script' in r.stderr:
        raise SystemExit('%s: %s' % (case, r.stderr.strip()[-400:]))
    got = {f[:-4]: os.path.join(shots, f) for f in sorted(os.listdir(shots)) if f.endswith('.png')}
    got.update({f: os.path.join(shots, f) for f in sorted(os.listdir(shots)) if f.endswith('.txt')})
    side = os.path.join(out, 'automap')
    for f in sorted(os.listdir(side)) if os.path.isdir(side) else ():
        got['sidecar/' + f] = os.path.join(side, f)
    return got


def sha1(path):
    with open(path, 'rb') as fh:
        return hashlib.sha1(fh.read()).hexdigest()


def load_golden():
    out = {}
    if os.path.exists(GOLDEN):
        for line in open(GOLDEN):
            if line.strip() and not line.startswith('#'):
                k, h = line.split()
                out[k] = h
    return out


def main(argv):
    update = '--update' in argv
    out = os.path.join(ROOT, 'build', 'inspect', 'automap_ui')
    names = []
    i = 0
    while i < len(argv):
        if argv[i] == '--out':
            out = argv[i + 1]
            i += 1
        elif argv[i] != '--update':
            names.append(argv[i])
        i += 1
    names = names or sorted(CASES)
    golden = load_golden()
    got, bad = {}, 0
    for case in names:
        expected = sum(1 for line in script_for(case).splitlines() if line.split()[:1] in (['shot'], ['panel']))
        pngs = run_case(case, os.path.join(out, case))
        if sum(1 for k in pngs if not k.startswith('sidecar/') and not k.endswith('.txt')) != expected:
            print('%s: %d of %d screens written' % (case, len(pngs), expected))
            bad += 1
        for name, path in pngs.items():
            k = '%s/%s' % (case, name)
            got[k] = sha1(path)
            if not update and golden.get(k) != got[k]:
                print('%s: %s (%s)' % (k, 'differs' if k in golden else 'no golden hash', path))
                bad += 1
        print('%s: %d files' % (case, len(pngs)))
    # a golden hash of a case that ran and no longer writes that file is stale: dropped by --update, else a failure
    stale = [k for k in golden if k.split('/')[0] in names and k not in got]
    if update:
        for k in stale:
            del golden[k]
        golden.update(got)
        os.makedirs(os.path.dirname(GOLDEN), exist_ok=True)
        with open(GOLDEN, 'w', newline='\n') as fh:
            fh.write('# tools/inspect/automap_ui.py: SHA-1 of every scripted automap screen (the PNGs stay in build/)\n')
            for k in sorted(golden):
                fh.write('%s %s\n' % (k, golden[k]))
        print('written', GOLDEN)
        return 0
    for k in stale:
        print('%s: not written (a stale golden hash)' % k)
        bad += 1
    print('automap UI: %s' % ('PASS' if not bad else 'FAIL (%d)' % bad))
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
