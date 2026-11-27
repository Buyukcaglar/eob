# SPDX-License-Identifier: GPL-3.0-or-later
"""The map of what EOB1's and EOB2's C have in common (docs/9b-phase7.md section 4.6): docs/data/ww_functions.tsv.

Usage: python -I tools/dec/wwmap.py [--check]

Every function defined in derived/dec/ and derived/port/ of EOB1 and EOB2 (their game trees and the shared ww/
trees), compared by name and by text (comments, address tags and white space aside). Rows:
name<TAB>status<TAB>EOB1 file<TAB>EOB2 file, status `shared` (one file in ww/ for both games), `same` (the same text,
in modules that differ elsewhere: candidates for a function-level merge), `differs` (one name, two texts),
`eob1`/`eob2` (only one game has it). --check fails when the TSV is not what the trees give."""
import glob, os, re, sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, '..', '..'))
OUT = os.path.join(ROOT, 'docs', 'data', 'ww_functions.tsv')
HEAD_RE = re.compile(r'^([A-Za-z_][^\n;{}()=]*?\b(\w+)\s*\([^;{}]*\))\s*\{', re.M)


def functions(paths):
    out = {}
    for f in paths:
        t = open(f, encoding='utf-8', errors='replace').read()
        t = re.sub(r'/\*.*?\*/', '', t, flags=re.S)
        t = re.sub(r'//[^\n]*', '', t)
        for m in HEAD_RE.finditer(t):
            name = m.group(2)
            if name in ('if', 'while', 'for', 'switch'):
                continue
            depth, j = 0, m.end() - 1
            for j in range(m.end() - 1, len(t)):
                if t[j] == '{':
                    depth += 1
                elif t[j] == '}':
                    depth -= 1
                    if depth == 0:
                        break
            body = re.sub(r'\s+', ' ', t[m.start():j + 1]).strip()
            out.setdefault(name, []).append((os.path.relpath(f, ROOT).replace('\\', '/'), body))
    return out


def tree(game):
    return sorted(glob.glob(os.path.join(ROOT, 'derived', 'dec', game, '**', '*.c'), recursive=True) +
                  glob.glob(os.path.join(ROOT, 'derived', 'port', game, '**', '*.c'), recursive=True))


def generate():
    shared = functions(sorted(glob.glob(os.path.join(ROOT, 'derived', '*', 'ww', '*.c'))))
    a, b = functions(tree('eob1')), functions(tree('eob2'))
    rows = []
    for n in sorted(shared):
        rows.append((n, 'shared', shared[n][0][0], shared[n][0][0]))
    for n in sorted(set(a) | set(b)):
        if n in shared:
            continue
        if n in a and n in b:
            pair = next(((x, y) for x in a[n] for y in b[n] if x[1] == y[1]), None)
            if pair:
                rows.append((n, 'same', pair[0][0], pair[1][0]))
            else:
                rows.append((n, 'differs', a[n][0][0], b[n][0][0]))
        elif n in a:
            rows.append((n, 'eob1', a[n][0][0], ''))
        else:
            rows.append((n, 'eob2', '', b[n][0][0]))
    lines = ['# tools/dec/wwmap.py: the functions of EOB1 and EOB2 by name and text (docs/9b-phase7.md section 4.6)',
             'name\tstatus\teob1\teob2'] + ['\t'.join(r) for r in rows]
    return '\n'.join(lines) + '\n', rows


def main(argv):
    text, rows = generate()
    if '--check' in argv:
        ok = os.path.exists(OUT) and open(OUT, encoding='utf-8', newline='').read() == text
        print('ww_functions.tsv: %s' % ('up to date' if ok else 'STALE (run tools/dec/wwmap.py)'))
        return 0 if ok else 1
    with open(OUT, 'w', encoding='utf-8', newline='\n') as f:
        f.write(text)
    count = {}
    for r in rows:
        count[r[1]] = count.get(r[1], 0) + 1
    print('wrote %s: %s' % (os.path.relpath(OUT, ROOT), ', '.join('%d %s' % (v, k) for k, v in sorted(count.items()))))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
