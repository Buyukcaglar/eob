# SPDX-License-Identifier: GPL-3.0-or-later
"""The launcher's scripted test (docs/9b-phase7.md WP5, exit criteria U2-U6).

Usage: python -I tools/frontend/launcher_ui.py [--update] [--out DIR]

Builds a settings directory under DIR (default build/frontend/launcher_ui): eob.ini naming the working copies of
the three games (build/work/, by relative paths so that the screens are the same on every machine), save folders
seeded with an EOB1 save (the CD's EOBDATA.SAV), an EOB2 save (the replays' seed EOBDATA0.SAV, build/seeds/) and
EOB3's SAVEGAME\\ of the GOG copy, their times set to one fixed time. Then build/port/bin/eob runs the launcher on
SCRIPT in that directory (`--settings-dir`, `--launcher-script`): the pages, two settings changed, a folder of an
unsupported version chosen and the right one again, the Keys page (the WASD template chosen, a key added in a copy
of it, the copy renamed), the saves backed up, a slot deleted, the two transfers, Play.
Every screen is a PNG in DIR/shots/, hashed (SHA-1) against tests/golden/launcher/ui.hashes (--update writes
them); the files the actions must leave are checked: eob.ini's changed setting, the backup, the deleted slot and
its copy, EOB2's EOBDATA.SAV and EOB3's TRANSFER.SAV equal to the saves they came from, Play's command."""
import glob, hashlib, os, shutil, subprocess, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, '..', '..'))
EXE = os.path.join(ROOT, 'build', 'port', 'bin', 'eob' + ('.exe' if os.name == 'nt' else ''))
GOLDEN = os.path.join(ROOT, 'tests', 'golden', 'launcher', 'ui.hashes')
WORK = os.path.join(ROOT, 'build', 'work')
EOB2_SEED = 'f5280573f9a301d9917b63b3e7e2699efafa8d2d'     # EOBDATA0.SAV of tests/replays/eob2-*.txt
FIXED = time.mktime((2026, 1, 1, 12, 0, 0, 0, 0, -1))

SCRIPT = '''shot games
key down
shot games_eob2
key 2
shot settings_eob2
key down
key enter
shot settings_sound_off
key down
key down
key down
key down
key down
key down
key down
key down
key down
key down
key down
key down
key enter
shot settings_copy_protection
key up
key up
key up
key up
key up
key up
key up
key up
key up
key up
key up
key up
key pgup
shot settings_eob1
key up
key up
key up
shot settings_folder_row
key up
key enter
shot keys_original
key right
shot keys_wasd
key down
key down
key down
key down
key down
key down
key down
key enter
key r
key up
shot keys_copy
key down
key down
key down
key down
key enter
key backspace
key backspace
key backspace
key backspace
key backspace
key backspace
key backspace
key m
key o
key v
key e
shot keys_typing
key enter
shot keys_renamed
key esc
key esc
key down
key f
pick ../../../../_extracted/eob2/floppy_1.0
shot games_eob2_floppy
key f
pick ../../../work/eob2-1.1-gog-en
clear
shot games_eob2_back
key 3
shot saves_eob2
key b
clear
key delete
shot saves_delete_ask
key delete
clear
shot saves_eob2_deleted
key pgup
shot saves_eob1
key pgdn
key pgdn
shot saves_eob3
key 4
shot transfer
key enter
shot transfer_eob1_done
key down
key enter
shot transfer_eob2_done
key 1
key up
key up
key enter
shot played
end
'''


def sha1(path):
    with open(path, 'rb') as f:
        return hashlib.sha1(f.read()).hexdigest()


def setup(out):
    cfg = os.path.join(out, 'cfg')
    shutil.rmtree(out, ignore_errors=True)
    os.makedirs(cfg)
    with open(os.path.join(cfg, 'eob.ini'), 'w', encoding='utf-8', newline='\n') as f:
        f.write('[eob1]\ngame=../../../work/eob1-1.7-cd\n[eob2]\ngame=../../../work/eob2-1.1-gog-en\n'
                '[eob3]\ngame=../../../work/eob3-gog\n')
    seeds = []
    d1 = os.path.join(cfg, 'save', 'eob1')
    os.makedirs(d1)
    shutil.copy2(os.path.join(WORK, 'eob1-1.7-cd', 'EOBDATA.SAV'), d1)
    seeds.append(os.path.join(d1, 'EOBDATA.SAV'))
    d2 = os.path.join(cfg, 'save', 'eob2')
    os.makedirs(d2)
    src2 = os.path.join(ROOT, 'build', 'seeds', EOB2_SEED)
    for slot in (0, 3):                 # two slots, so that one can go
        shutil.copyfile(src2, os.path.join(d2, 'EOBDATA%d.SAV' % slot))
        seeds.append(os.path.join(d2, 'EOBDATA%d.SAV' % slot))
    d3 = os.path.join(cfg, 'save', 'eob3', 'SAVEGAME')
    os.makedirs(d3)
    for p in glob.glob(os.path.join(WORK, 'eob3-gog', 'SAVEGAME', '*')):
        b = os.path.basename(p).upper()
        if b == 'SAVEGAME.DIR' or (b.endswith('.BIN') and '_' in b and not b.endswith('_00.BIN')):
            shutil.copyfile(p, os.path.join(d3, os.path.basename(p)))
            seeds.append(os.path.join(d3, os.path.basename(p)))
    for p in seeds:
        os.utime(p, (FIXED, FIXED))
    return cfg


def main(argv):
    update = '--update' in argv
    out = argv[argv.index('--out') + 1] if '--out' in argv else os.path.join(ROOT, 'build', 'frontend', 'launcher_ui')
    out = os.path.abspath(out)
    if not os.path.exists(EXE):
        print('launcher UI: %s missing (tools/port/build.py eob)' % EXE)
        return 2
    cfg = setup(out)
    shots = os.path.join(out, 'shots')
    os.makedirs(shots)
    script = os.path.join(out, 'script.txt')
    with open(script, 'w', newline='\n') as f:
        f.write(SCRIPT)
    r = subprocess.run([EXE, '--settings-dir', cfg, '--launcher-script', script, '--launcher-shots', shots],
                       cwd=cfg, capture_output=True, text=True)
    errors = []
    if r.returncode:
        errors.append('the launcher ended with %d: %s' % (r.returncode, r.stderr.strip()))
    if r.stderr.strip():
        errors.append('the launcher said: %s' % r.stderr.strip())
    # the files the actions leave
    ini = open(os.path.join(cfg, 'eob.ini'), encoding='utf-8').read()
    if '[eob2]' not in ini or 'sound=off' not in ini.split('[eob2]')[1].split('[eob3]')[0]:
        errors.append('eob.ini: [eob2] sound=off missing')
    # Disable Copy Protection (GitHub issue #4): off by default, switched on for EOB2 alone
    for n, v in (('eob1', 0), ('eob2', 1), ('eob3', 0)):
        if 'disable_copy_protection=%d\n' % v not in ini.split('[%s]' % n)[1].split('\n[')[0] + '\n':
            errors.append('eob.ini: [%s] disable_copy_protection=%d missing' % (n, v))
    if 'last=eob1' not in ini:
        errors.append('eob.ini: [launcher] last=eob1 missing')
    # the key schemes (GitHub issue #3): WASD chosen, a key added (in a copy of the template), the copy renamed
    eob1 = ini.split('[eob1]')[1].split('[eob2]')[0]
    if 'keys=move' not in eob1:
        errors.append('eob.ini: [eob1] keys=move missing')
    if '[keys.1]\nname=move\nkey.W=Keypad 8\n' not in ini or 'key.R=Up\n' not in ini:
        errors.append('eob.ini: [keys.1] (move: WASD\'s rows and R=Up) missing')
    d2 = os.path.join(cfg, 'save', 'eob2')
    if os.path.exists(os.path.join(d2, 'EOBDATA0.SAV')):
        errors.append('the deleted slot 0 is still there')
    if not os.path.exists(os.path.join(d2, 'EOBDATA3.SAV')):
        errors.append('slot 3 went with slot 0')
    if not glob.glob(os.path.join(d2, 'backup', 'eob2-*', 'EOBDATA0.SAV')):
        errors.append('no backup of EOB2 holds EOBDATA0.SAV')
    if not glob.glob(os.path.join(d2, 'backup', 'eob2-*-slot0', 'EOBDATA0.SAV')):
        errors.append('the deleted slot has no copy')
    moved = os.path.join(d2, 'EOBDATA.SAV')
    if not os.path.exists(moved) or sha1(moved) != sha1(os.path.join(cfg, 'save', 'eob1', 'EOBDATA.SAV')):
        errors.append('the EOB1 party is not EOB2\'s EOBDATA.SAV')
    moved = os.path.join(cfg, 'save', 'eob3', 'TRANSFER.SAV')
    if not os.path.exists(moved) or sha1(moved) != sha1(os.path.join(d2, 'EOBDATA3.SAV')):
        errors.append("the EOB2 party is not EOB3's TRANSFER.SAV")
    if 'launcher: play eob1' not in r.stdout:
        errors.append('Play did not start eob1: %r' % r.stdout)
    # the screens
    got = {os.path.splitext(os.path.basename(p))[0]: sha1(p) for p in sorted(glob.glob(os.path.join(shots, '*.png')))}
    want = {}
    if os.path.exists(GOLDEN):
        for line in open(GOLDEN, encoding='utf-8'):
            if line.strip() and not line.startswith('#'):
                h, n = line.split()
                want[n] = h
    if update:
        os.makedirs(os.path.dirname(GOLDEN), exist_ok=True)
        with open(GOLDEN, 'w', encoding='utf-8', newline='\n') as f:
            f.write('# tools/frontend/launcher_ui.py: SHA-1 of every scripted launcher screen (the PNGs stay in build/)\n')
            for n, h in got.items():
                f.write('%s %s\n' % (h, n))
        print('launcher UI: %d hashes written' % len(got))
    else:
        for n in sorted(set(got) | set(want)):
            if got.get(n) != want.get(n):
                errors.append('screen %s: %s, golden %s' % (n, got.get(n), want.get(n)))
    for e in errors:
        print('  ' + e)
    print('launcher UI: %s (%d screens)' % ('FAIL' if errors else 'PASS', len(got)))
    return 1 if errors else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
