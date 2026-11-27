# SPDX-License-Identifier: GPL-3.0-or-later
"""The automap's levels from the game's files (docs/9a-phase6.md WP5, exit criterion A2).

Usage: python -I tools/inspect/levels.py [--out DIR] [--update] [GAME[:LEVEL]...]
       python -I tools/inspect/levels.py --replays [DIR]

Builds amtool (src/automap/) and writes every level's model as text (DIR/<game>/levelNN.txt or levelNN.S.txt for
EOB2's sub-levels, default build/inspect/levels), each hashed against tests/golden/automap/<game>.levels (--update
writes them). GAME: eob1, eob2, eob3.

--replays: the replay consistency check. Every mark of the inspector's views that tools/inspect/check.py wrote (DIR,
default build/inspect/check: <replay>/native.inspect) has the party's square and the live walls; the model built with
those walls must draw that square walkable (a floor, an open door or an illusion).
"""
import hashlib, os, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, '..', '..'))
sys.path[:0] = [os.path.join(ROOT, 'tools', 'port')]
import native  # noqa: E402
sys.path.insert(0, HERE)

SRC = os.path.join(ROOT, 'src', 'automap')
EXE = os.path.join(ROOT, 'build', 'inspect', 'amtool' + ('.exe' if native.WIN else ''))
GAMES = {'eob1': (1, 'eob1-1.7-cd', 12), 'eob2': (2, 'eob2-1.1-gog-en', 16), 'eob3': (3, 'eob3-gog', 14)}
GOLDEN = os.path.join(ROOT, 'tests', 'golden', 'automap')


def build():
    srcs = [os.path.join(SRC, f) for f in ('amtool.c', 'model.c', 'eob12.c', 'eob3.c', 'wwfile.c')]
    deps = srcs + [os.path.join(SRC, f) for f in os.listdir(SRC) if f.endswith('.h')]
    if os.path.exists(EXE) and all(os.path.getmtime(s) <= os.path.getmtime(EXE) for s in deps):
        return EXE
    os.makedirs(os.path.dirname(EXE), exist_ok=True)
    rc = native.compile_exe(srcs, EXE, ['-O2', '-Wall', '-Wextra'])
    if rc:
        raise SystemExit('amtool: build failed')
    return EXE


def level_text(game, level, sub=0, live=None):
    """the model's text, None when the level has no such sub-level (EOB2); live: the text of the live walls (EOB1,
    EOB2) or objects (EOB3), as amtool reads them"""
    num, work, _n = GAMES[game]
    args = [build(), str(num), os.path.join(ROOT, 'build', 'work', work), str(level), str(sub)]
    if live is None:
        r = subprocess.run(args, capture_output=True, text=True)
    else:
        fd, path = tempfile.mkstemp(suffix='.live')
        with os.fdopen(fd, 'w') as f:
            f.write(live)
        try:
            r = subprocess.run(args + ['--objects' if game == 'eob3' else '--walls', path], capture_output=True,
                               text=True)
        finally:
            os.remove(path)
    if r.returncode:
        if sub:
            return None
        raise SystemExit(r.stderr.strip())
    return r.stdout


def level_texts(game, level):
    """[(name, text)] of the level and its sub-levels: 01, 01.1 ..."""
    out, sub = [], 0
    while True:
        t = level_text(game, level, sub)
        if t is None:
            return out
        out.append(('%02d' % level + ('.%d' % sub if sub else ''), t))
        if game != 'eob2':
            return out
        sub += 1


WALKABLE = '.OI'


def marks(path):
    """the marks of an inspector's views with a game: (mark, level, sub, x, y, the rows' cells [[cell text]], the
    EOB3 objects' text for amtool --objects)"""
    with open(path, encoding='utf-8') as f:
        lines = f.read().splitlines()
    cur = None
    for l in lines + ['mark -']:
        w = l.split()
        if w[:1] == ['mark']:
            if cur and len(cur[5]) == 32 and cur[1] > 0:       # level 0: the game not started (ending, intro)
                yield cur[0], cur[1], cur[2], cur[3], cur[4], cur[5], ''.join(cur[6])
            cur = [w[1] if len(w) > 1 else '-', 0, 0, 0, 0, [], []]
        elif w[:1] == ['pos'] and cur:
            cur[1:5] = [int(w[2]), int(w[4]), int(w[6]), int(w[8])]
        elif w[:1] == ['row'] and cur:
            cur[5].append(w[2:])
        elif w[:1] == ['object'] and cur and 'flags' in w:      # EOB3's features: index x y region decflags
            x, y = w[3].split(',')
            cur[6].append('%s %s %s %s %d\n' % (w[1], x, y, w[7], int(w[w.index('flags') + 1], 16)))


_eyeres = []


def eob3_map(level):
    """EYE.RES's map of an EOB3 level (resources 5-18)"""
    if not _eyeres:
        import eyeres
        _eyeres.append(eyeres.Res(os.path.join(ROOT, 'build', 'work', GAMES['eob3'][1], 'EYE.RES')))
    return _eyeres[0].data(4 + level)[:1024]


def consistency(base):
    """the replay consistency check over base/<replay>/native.inspect; the number of squares not walkable"""
    cache, bad, n = {}, 0, 0
    for rep in sorted(os.listdir(base)) if os.path.isdir(base) else ():
        game = rep.split('-')[0]
        path = os.path.join(base, rep, 'native.inspect')
        if game not in GAMES or not os.path.exists(path):
            continue
        k = 0
        for mark, level, sub, x, y, rows, objects in marks(path):
            if game == 'eob3':
                # EYE.RES's map and the objects as they are now; the live map must be EYE.RES's
                live = bytes(int(c.split('.')[0], 16) for r in rows for c in r)
                if live != eob3_map(level):
                    bad += 1
                    print("%s mark %s: level %d: the live map is not EYE.RES's" % (rep, mark, level))
                live = objects
            else:
                live = '\n'.join(' '.join(c[:8] for c in r) for r in rows) + '\n'
            key = (game, level, sub, live)
            if key not in cache:
                cache[key] = level_text(game, level, sub, live)
            text = cache[key]
            row = text.splitlines()[1 + y] if text else ''
            kind = row[3 + 6 * x] if len(row) > 3 + 6 * x else '?'
            k += 1
            if kind not in WALKABLE:
                bad += 1
                print('%s mark %s: level %d.%d %d,%d drawn %r' % (rep, mark, level, sub, x, y, kind))
        n += k
        print('%s: %d marks' % (rep, k))
    print('%d marks, %d squares not walkable' % (n, bad))
    return bad if n else 1


def main(argv):
    out, update, want = os.path.join(ROOT, 'build', 'inspect', 'levels'), False, []
    it = iter(argv)
    for a in it:
        if a == '--out':
            out = next(it)
        elif a == '--update':
            update = True
        elif a == '--replays':
            rest = list(it)
            return 1 if consistency(rest[0] if rest else os.path.join(ROOT, 'build', 'inspect', 'check')) else 0
        elif a.startswith('-'):
            print(__doc__)
            return 2
        else:
            want.append(a)
    games = sorted({w.split(':')[0] for w in want}) or sorted(GAMES)
    bad = 0
    for game in games:
        rows = []
        levels = [int(w.split(':')[1]) for w in want if w.startswith(game + ':')] or \
            list(range(1, GAMES[game][2] + 1))
        os.makedirs(os.path.join(out, game), exist_ok=True)
        for lv in levels:
            for name, text in level_texts(game, lv):
                with open(os.path.join(out, game, 'level%s.txt' % name), 'w', encoding='utf-8', newline='\n') as f:
                    f.write(text)
                rows.append('%s %s' % (name, hashlib.sha1(text.encode()).hexdigest()))
        gpath = os.path.join(GOLDEN, game + '.levels')
        if update:
            os.makedirs(GOLDEN, exist_ok=True)
            with open(gpath, 'w', encoding='utf-8', newline='\n') as f:
                f.write('\n'.join(rows) + '\n')
            print('%s: %d levels written to %s' % (game, len(rows), os.path.relpath(gpath, ROOT)))
            continue
        golden = {}
        if os.path.exists(gpath):
            with open(gpath, encoding='utf-8') as f:
                golden = dict(l.split() for l in f if l.strip())
        for r in rows:
            lv, h = r.split()
            ok = golden.get(lv) == h
            bad += not ok
            print('%s level %s: %s' % (game, lv, 'EQUAL' if ok else 'DIFFERS' if lv in golden else 'NEW'))
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
