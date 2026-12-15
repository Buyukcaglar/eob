# SPDX-License-Identifier: GPL-3.0-or-later
"""Repository hygiene check: no game data, no user originals, no large or binary blobs.

Usage: python -I tools/check_tree.py [--all] [paths...]
  (default)  check the files staged in the git index (what the next commit would contain)
  --all      check every tracked file plus every staged one
  paths      check these working-tree files instead (used by the unit test)
Exit status 0 when clean, 1 when a file breaks a rule. Installed as the pre-commit hook by
`git config core.hooksPath tools/hooks` (see tools/hooks/pre-commit).

Rules (docs/91-phase0.md WP10): a file fails if it
  * lies under _extracted/ (everything extracted from the user's originals), other than the three games' own
    folders there, or under tools/external/; all of _references/ and those three folders are GAME_DIRS: this private
    development repository carries them (owner 2026-11-28), no rule applies inside them, and tools/public_tree.py
    leaves them out of the public repository,
  * has a game-data or binary-program extension (GAME_EXT),
  * is larger than 1 MB,
  * contains more than BINARY_LIMIT bytes that are not text (UTF-8 text with tabs/newlines passes).
"""
import os, subprocess, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FORBIDDEN_DIRS = ('_references/', '_extracted/', 'tools/external/')
GAME_DIRS = ('_references/',) + tuple('_extracted/eob%d/' % n for n in (1, 2, 3))
# Westwood/SSI data formats (docs/20 §5, docs/10), program files and archives the originals come in
GAME_EXT = {
    '.pak', '.res', '.sav', '.gff', '.cps', '.cmp', '.maz', '.inf', '.vcn', '.vmp', '.ecn', '.emp', '.dat',
    '.pal', '.col', '.fnt', '.adl', '.snd', '.dec', '.dcr', '.ega', '.shp', '.wsa', '.voc', '.xmi', '.ad', '.mt',
    '.ovl', '.exe', '.com', '.dll', '.drv', '.adv', '.tmp', '.bmp', '.lbm', '.pcx', '.mht',
    '.lha', '.lzh', '.7z', '.zip', '.img', '.ima', '.iso', '.adf', '.bin',
}
MAX_SIZE = 1 << 20
BINARY_LIMIT = 4096
# Committed files that are allowed despite a matching extension or their binary content; paths relative to ROOT,
# '/' separated. The native executables' icons: the owner's artwork (2026-11-13, src/platform/host/res/README.md).
ALLOW = {'src/platform/host/res/eob1.ico', 'src/platform/host/res/eob2.ico', 'src/platform/host/res/eob3.ico',
         'src/platform/host/res/eob.ico'}   # the program's own (tools/port/make_icon.py)
# The README's screenshots of the games and the launcher in their windows (owner, 2026-11-30; tools/port/readme_shots.py)
ALLOW |= {'docs/images/%s.png' % n for n in ('eob1', 'eob2', 'eob3', 'automap-eob1', 'automap-eob2', 'launcher-games', 'launcher-settings',
                                              'launcher-saves', 'launcher-transfer')}


def binary_bytes(data):
    """Number of bytes that are not part of UTF-8 text (control characters other than TAB/LF/CR/FF count)."""
    try:
        text = data.decode('utf-8')
    except UnicodeDecodeError:
        return sum(1 for b in data if b < 0x09 or 0x0E <= b < 0x20 or b >= 0x80)
    return sum(1 for ch in text if ch < '\t' or '\x0e' <= ch < ' ')


def problems(path, data):
    p = path.replace('\\', '/')
    out = []
    low = p.lower()
    if low.startswith(GAME_DIRS):
        return out
    if any(low.startswith(d) or ('/' + d) in low for d in FORBIDDEN_DIRS):
        out.append('lies under a user-original/extraction/toolchain directory')
    if p not in ALLOW and os.path.splitext(low)[1] in GAME_EXT:
        out.append('game-data or program extension %s' % os.path.splitext(p)[1])
    if len(data) > MAX_SIZE:
        out.append('larger than 1 MB (%d bytes)' % len(data))
    nb = binary_bytes(data)
    if nb > BINARY_LIMIT and p not in ALLOW:
        out.append('%d non-text bytes' % nb)
    return out


def git(*args):
    return subprocess.run(['git', '-C', ROOT, *args], capture_output=True, check=True).stdout


def staged():
    """(path, blob bytes) for every added/copied/modified/renamed file in the index."""
    names = git('diff', '--cached', '--name-only', '--diff-filter=ACMR', '-z').split(b'\0')
    for n in filter(None, names):
        path = n.decode('utf-8')
        yield path, git('show', ':' + path)


def tracked():
    for n in filter(None, git('ls-files', '-z').split(b'\0')):
        path = n.decode('utf-8')
        full = os.path.join(ROOT, path)
        if os.path.exists(full):
            yield path, open(full, 'rb').read()


def main(argv):
    if argv and argv[0] == '--all':
        items = list(tracked()) + list(staged())
    elif argv:
        items = [(os.path.relpath(os.path.abspath(a), ROOT).replace('\\', '/'), open(a, 'rb').read()) for a in argv]
    else:
        items = list(staged())
    bad = 0
    for path, data in items:
        for pr in problems(path, data):
            print('check_tree: %s: %s' % (path, pr))
            bad += 1
    if bad:
        print('check_tree: %d problem(s); game data and user originals must never be committed' % bad)
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
