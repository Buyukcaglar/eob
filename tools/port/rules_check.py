# SPDX-License-Identifier: GPL-3.0-or-later
"""The game rules' check (docs/9c-phase8.md E1), headless on the native build: tests/replays/eob1-newparty.txt (into
EOB.EXE and the dungeon) with --rules R --patch DIR for each rule and for all four, and once with none. The host's log
(--log) says what each rule took from the player's copy of the Unofficial Patch 1.9.2: the PAK members it serves in
place of the game's, the variables of EOB.EXE it changed. Each rule must take its part and nothing else; with no
rule nothing is taken. Nothing of the patch is in the repository: DIR is the player's (tests/local.cfg [paths]
eob1-patch, else _extracted/eob1/unofficial_patch_1.9.2/EotBv192).

Usage: python -I tools/port/rules_check.py [--patch DIR] [--out DIR]
"""
import os, re, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, '..', '..'))
sys.path.insert(0, os.path.join(ROOT, 'tests'))
REPLAY = os.path.join(ROOT, 'tests', 'replays', 'eob1-newparty.txt')
LEVELS = {'LEVEL1.MAZ', 'LEVEL2.MAZ', 'LEVEL3.MAZ', 'LEVEL4.MAZ', 'LEVEL9.MAZ'}
EXPECT = {                              # rule: (PAK members, variables of EOB.EXE)
    'levels': (LEVELS, set()),
    'items': ({'ITEM.DAT'}, set()),
    'npcs': (set(), {'npcPresets'}),
    'spellnames': (set(), {'mageSpellsList', 'clericSpellsList'}),
}


def patch_dir(argv):
    if '--patch' in argv:
        return argv[argv.index('--patch') + 1]
    try:
        import localcfg
        p = localcfg.path('eob1-patch')
        if p:
            return p
    except Exception:
        pass
    return os.path.join(ROOT, '_extracted', 'eob1', 'unofficial_patch_1.9.2', 'EotBv192')


def taken(rules, patch, out):
    """(members, variables) the host's log names for a run with these rules"""
    cmd = [sys.executable, '-I', os.path.join(HERE, 'run.py'), REPLAY, '--out', out, '--log']
    if rules:
        cmd += ['--host-arg', '--rules', '--host-arg', rules, '--host-arg', '--patch', '--host-arg', patch]
    subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    text = open(os.path.join(out, 'host.log'), encoding='utf-8', errors='replace').read()
    members = set(re.findall(r'rules: EOBDATA\d\.PAK (\S+), the patch\'s', text))
    variables = set(re.findall(r'rules: (\w+), \d+ changed', text))
    return members, variables


def main(argv):
    patch = patch_dir(argv)
    base = argv[argv.index('--out') + 1] if '--out' in argv else os.path.join(ROOT, 'build', 'port', 'rules')
    if not os.path.isdir(patch):
        print('rules: no copy of the Unofficial Patch 1.9.2 (%s): not checked' % patch)
        return 2
    ok = True
    runs = [(r, EXPECT[r]) for r in EXPECT] + [('', (set(), set())),
                                               (','.join(EXPECT), (set().union(*(m for m, _ in EXPECT.values())),
                                                                   set().union(*(v for _, v in EXPECT.values()))))]
    for rules, (want_m, want_v) in runs:
        m, v = taken(rules, patch, os.path.join(base, rules.replace(',', '+') or 'none'))
        good = m == want_m and v == want_v
        ok = ok and good
        print('%-32s %s members %s variables %s' % (rules or '(none)', 'OK  ' if good else 'FAIL',
                                                    ','.join(sorted(m)) or '-', ','.join(sorted(v)) or '-'))
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
