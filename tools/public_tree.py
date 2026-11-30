# SPDX-License-Identifier: GPL-3.0-or-later
"""The public repository's tree, written from this (private, development) repository's last commit.

Usage: python -I tools/public_tree.py OUT_DIR
  OUT_DIR must not exist or be empty. It receives what is public: LICENSE, docs/, src/, tools/, tests/ and the
  repository's dot files, as they are in HEAD (uncommitted changes are not taken).

Left out (owner, 2026-11-28): derived/ (the code derived from the games' executables, which the project cannot
license) and _references/, _extracted/ (the games' files, which only the development repository carries). Changed on
the way: README.md, the .recomp*.json files and launcher/ are tools/public/'s; .gitignore loses the development repository's exceptions for the
games' folders (so that there no game file can be added again); .gitattributes loses the lines about them.

The script only writes the directory. Committing it to the public repository (github.com/Buyukcaglar/eob) is done by
hand, as one commit a release, with the owner's public author address; the binaries go up as that release's files.
Exit status 1 if a file of the result breaks tools/check_tree.py's rules or lies under a path that is never public.
"""
import io, os, subprocess, sys, tarfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PUBLIC = ['.gitattributes', '.gitignore', 'LICENSE', 'docs', 'src', 'tests', 'tools']
NEVER = ('derived/', '_references/', '_extracted/')
IGNORE_FROM = '# User-supplied originals and everything extracted from them.'
IGNORE_TO = '# Game data must never enter the repository'
IGNORE_TAIL = "# The games' own files"
PUBLIC_IGNORE = ('# User-supplied originals and everything extracted from them: never committed\n'
                 '/_references/\n/_extracted/\n\n')


def write(path, text):
    with open(path, 'w', encoding='utf-8', newline='\n') as f:
        f.write(text)


def main(argv):
    if len(argv) != 1:
        print(__doc__)
        return 2
    out = os.path.abspath(argv[0])
    if os.path.exists(out) and os.listdir(out):
        print('public_tree: %s is not empty' % out)
        return 2
    os.makedirs(out, exist_ok=True)
    data = subprocess.run(['git', '-C', ROOT, 'archive', 'HEAD', '--'] + PUBLIC, capture_output=True,
                          check=True).stdout
    with tarfile.open(fileobj=io.BytesIO(data)) as tar:
        tar.extractall(out, filter='data')

    # the public README, the game launchers' files (docs/9d-phase10.md section 4.8): recomp.fyi's .recomp*.json and
    # sp00nznet's launcher/ at the root
    pub = os.path.join(out, 'tools', 'public')
    for name in os.listdir(pub):
        os.replace(os.path.join(pub, name), os.path.join(out, name))
    os.rmdir(pub)

    # .gitignore: the two folders wholly ignored again
    p = os.path.join(out, '.gitignore')
    s = open(p, encoding='utf-8').read()
    a, b, c = s.index(IGNORE_FROM), s.index(IGNORE_TO), s.index(IGNORE_TAIL)
    write(p, PUBLIC_IGNORE + s[b:c].rstrip('\n') + '\n')

    # .gitattributes: without the games' folders
    p = os.path.join(out, '.gitattributes')
    lines = open(p, encoding='utf-8').read().split('\n')
    keep = [l for l in lines if '_references' not in l and '_extracted' not in l and "the games' files" not in l]
    write(p, '\n'.join(keep).rstrip('\n') + '\n')

    # nothing that is never public, and every file within the tree's rules
    sys.path.insert(0, os.path.join(ROOT, 'tools'))
    import check_tree
    bad = 0
    count = 0
    for d, _, files in os.walk(out):
        for f in files:
            full = os.path.join(d, f)
            rel = os.path.relpath(full, out).replace('\\', '/')
            count += 1
            probs = list(check_tree.problems(rel, open(full, 'rb').read()))
            if rel.startswith(NEVER):
                probs.append('never public')
            for pr in probs:
                print('public_tree: %s: %s' % (rel, pr))
                bad += 1
    print('public_tree: %d files in %s%s' % (count, out, ', %d problem(s)' % bad if bad else ''))
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
