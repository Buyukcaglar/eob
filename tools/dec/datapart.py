# SPDX-License-Identifier: GPL-3.0-or-later
"""The owners of the game's data: cut points for the emitter's data modules (docs/97-phase3.md WP8).

Usage: python -I tools/dec/datapart.py <program> [--list] [--write]

The emitter writes the game's data as data modules (dgroup, fardata ...): the _DATA, _BSS and other data segments
of all the game's modules in one piece each. TLINK put each module's contribution to a segment after the
contributions of the modules linked before it, and the segments of one class (FAR_DATA) in the order the modules
first name them, so the data follows the link order. This tool finds the owner of each data label:

  * the namers of a label are the modules whose assembler names it (derived/asm/<program>/<module>.asm); a label
    only data names (a string in a table of pointers) takes the namers of the labels naming it; a far segment is
    named by the modules naming its labels or the segment;
  * owners follow the link order (a dynamic program over the labels in address order). An owner that does not
    name a label costs 1, a module without code (an empty code segment: a C file of tables) CHEAP; a label nobody
    names costs nothing and goes to the module after it (a module's data is its globals and then its literal pool,
    whose strings are named); a change of owner at an odd address costs ODD_CUT, as TC++ and BC++ align _DATA and
    _BSS to words;
  * the link order is the code's for the resident modules; the overlays' code lies apart, so their place among the
    resident modules is the one where the data costs least: first as a block, then each overlay alone (their own
    order stays: the stubs give it).

A hand-made row `dataowner<TAB>addr<TAB>module<TAB>evidence` in hints.tsv gives the label (or far segment) at addr
to module, for what no rule decides.

Each change of owner is a hint row `module<TAB>addr<TAB><owner>_d<TAB>evidence`, which the emitter's split_modules
reads (tools/build/emit.py): the owner's data goes into its data file <owner>_d.asm, linked right after the owner,
so the owner's code can be C while its data is still assembler (docs/97-phase3.md §4, step 1); the emitter puts
the objects in the order the pieces need, and the build stays byte-identical. --list prints every label with its
namers and owner ('~' a data-only owner that does not name it, '!' another such owner); --write replaces the
program's generated rows in hints.tsv (between the markers '# datapart.py begin/end').
"""
import collections, json, os, re, sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, '..', '..'))
ASM = os.path.join(ROOT, 'derived', 'asm')
RE_DIR = os.path.join(ROOT, 'derived', 're')
OBJ = os.path.join(ROOT, 'build', 'asm')
WORD = re.compile(r'[A-Za-z_@$?][\w@$?]*')
SEGLINE = re.compile(r'^(\S+) (SEGMENT|ENDS)\b')
PIECE = re.compile(r'^; (o?[0-9a-f]{4}):([0-9a-f]{4})-([0-9a-f]{4}), (\d+) bytes')
DATA_LABEL = re.compile(r'^([A-Za-z_@$?][\w@$?]*) label (?:byte|word|dword)\s*$')
BEGIN, END = '# datapart.py begin (generated: tools/dec/datapart.py --write)', '# datapart.py end'
CHEAP, ODD_CUT = 0.5, 3.0
INF = float('inf')


def is_data_module(m):
    return m.startswith(('dgroup', 'fardata', 'ovrdata'))


def is_data_file(m):
    return m.endswith('_d')


def is_game(m):
    return m != 'c0' and not m.startswith(('lib_', '@')) and not is_data_module(m) and not is_data_file(m)


def load(pid):
    """labels {name: (module, seg, space, lin)}, the DGROUP frame, the object order."""
    labels, dgroup = {}, None
    with open(os.path.join(OBJ, *pid.split('/'), 'labels.tsv'), encoding='utf-8') as fh:
        for line in fh:
            f = line.rstrip('\n').split('\t')
            if f[0] == '#dgroup':
                dgroup = int(f[1], 16) if f[1] != '-' else None
                continue
            labels[f[0]] = (f[1], f[2], f[3], int(f[4], 16))
    with open(os.path.join(ASM, *pid.split('/'), 'linkmap.json'), encoding='utf-8') as fh:
        objects = [os.path.splitext(o)[0] for o in json.load(fh)['objects']]
    return labels, dgroup, objects


def module_bytes(pid, module):
    """Bytes of a module's code."""
    n, cls, cur = 0, {}, None
    with open(os.path.join(ASM, *pid.split('/'), module + '.asm'), encoding='utf-8') as fh:
        for line in fh:
            m = SEGLINE.match(line)
            if m:
                if "'" in line:
                    cls[m.group(1)] = line.split("'")[1]
                cur = m.group(1) if m.group(2) == 'SEGMENT' else None
                continue
            m = PIECE.match(line)
            if m and cls.get(cur) == 'CODE':
                n += int(m.group(4))
    return n


def data_pieces(pid, module):
    """[(segment, frame, start offset, end offset, [(label, body lines)])] of a data module's assembler."""
    out, cur, item = [], None, None
    with open(os.path.join(ASM, *pid.split('/'), module + '.asm'), encoding='utf-8') as fh:
        for line in fh:
            line = line.rstrip('\n')
            m = SEGLINE.match(line)
            if m:
                if m.group(2) == 'SEGMENT' and "'" not in line:
                    cur = [m.group(1), None, 0, 0, []]
                    out.append(cur)
                else:
                    cur = None
                item = None
                continue
            if cur is None:
                continue
            m = PIECE.match(line)
            if m and cur[1] is None:
                cur[1], cur[2], cur[3] = m.group(1), int(m.group(2), 16), int(m.group(3), 16)
                continue
            m = DATA_LABEL.match(line)
            if m:
                item = (m.group(1), [])
                cur[4].append(item)
                continue
            if item is not None and line.strip() and not line.startswith(('IFDEF', 'ELSE', 'ENDIF', ';')):
                item[1].append(line.split(';')[0])
    return [p for p in out if p[1] is not None]


def code_refs(pid, wanted):
    """{name: set of game modules naming it} for the names in wanted, from the modules' assembler."""
    refs = collections.defaultdict(set)
    d = os.path.join(ASM, *pid.split('/'))
    for fn in sorted(os.listdir(d)):
        mod, ext = os.path.splitext(fn)
        if ext != '.asm' or not is_game(mod):
            continue
        with open(os.path.join(d, fn), encoding='utf-8') as fh:
            for line in fh:
                if line.startswith((';', 'EXTRN', 'PUBLIC')):
                    continue
                for w in WORD.findall(line.split(';')[0]):
                    if w in wanted:
                        refs[w].add(mod)
    return refs


def _costs(namers, pos, base):
    if isinstance(namers, str):                        # a dataowner row: that module and no other
        c = [INF] * len(base)
        c[pos[namers]] = 0.0
        return c
    idx = [pos[m] for m in namers if m in pos]
    if not idx:
        return None
    c = list(base)
    for i in idx:
        c[i] = 0.0
    return c


def assign(items, order, cheap, back=False):
    """(cost, owners) for items [(label, namers, lin)] in address order: owners are indices into order and do not
    decrease. Owners only with back."""
    k_n = len(order)
    if not items:
        return 0.0, []
    pos = {m: i for i, m in enumerate(order)}
    base = [CHEAP if m in cheap else 1.0 for m in order]
    zero = [0.0] * k_n
    table, prev = [], None
    for _name, namers, lin in items:
        cost = _costs(namers, pos, base) or zero
        if prev is None:
            cur = list(cost)
        else:
            cut = ODD_CUT if lin & 1 else 0.0
            cur, run = [0.0] * k_n, INF
            for k in range(k_n):
                s, mv = prev[k], run + cut
                cur[k] = (s if s <= mv else mv) + cost[k]
                if s < run:
                    run = s
        if back:
            table.append(cur)
        prev = cur
    total = min(prev)
    if not back:
        return total, None
    k = prev.index(total)                              # the tail nobody names stays with the last owner
    owners = [k]
    for j in range(len(items) - 1, 0, -1):
        p = table[j - 1]
        cut = ODD_CUT if items[j][2] & 1 else 0.0
        before = min(p[:k]) if k else INF
        if p[k] > before + cut:                        # changed owner here; ties: stay (unnamed labels go later)
            k = max(x for x in range(k) if p[x] == before)
        owners.append(k)
    owners.reverse()
    return total, owners


def item_lists(pid):
    """The labels to own: [(kind, segment, first address, [(label, namers, lin)])] ('near' one per DGROUP segment,
    'far' one for the far segments, an item each), the game modules in link order, the data-only ones."""
    labels, dgroup, objects = load(pid)
    stop = next((i for i, m in enumerate(objects) if is_data_module(m) or m.startswith('lib_')), len(objects))
    if not any(is_data_module(m) for m in objects):     # partitioned already: the emitter has placed the library's
        stop = len(objects)                             # objects among the game's (a second run, dataowner rows)
    game = [m for m in objects[:stop] if is_game(m)]
    cheap = {m for m in game if module_bytes(pid, m) == 0}
    sources = [m for m in objects if (is_data_module(m) and not m.startswith('ovrdata')) or is_data_file(m)]
    pieces = []
    for dm in sources:
        for seg, frame, start, end, items in data_pieces(pid, dm):
            pieces.append((dm, seg, frame, start, end, items))
    wanted = {name for p in pieces for name, _b in p[5]} | {p[1] for p in pieces}
    refs = code_refs(pid, wanted)
    by_data = collections.defaultdict(set)              # a label only data names: the namers of the labels naming it
    for p in pieces:
        for name, body in p[5]:
            for line in body:
                for w in WORD.findall(line):
                    if w in wanted and w != name:
                        by_data[w].add(name)
    namers = {name: set(refs.get(name, ())) for name in wanted}
    for _round in range(3):
        for w, srcs in by_data.items():
            if not namers[w]:
                namers[w] = set().union(*(namers[s] for s in srcs))
    forced = dataowner_rows(pid, dgroup, game)
    near, far, source = collections.OrderedDict(), {}, {}
    for dm, seg, frame, start, end, items in pieces:
        f = int(frame, 16)
        lin0 = f * 16 + start
        for name, _b in items:
            source[name] = dm
        if f == dgroup:
            first, its = near.setdefault(seg, [lin0, []])
            near[seg][0] = min(first, lin0)
            its.extend((name, forced.get(labels[name][3], namers[name]), labels[name][3]) for name, _b in items)
        else:
            nm = far.setdefault(seg, [lin0, set()])[1]
            nm.update(refs.get(seg, ()), *(namers[name] for name, _b in items))
    lists = [('near', seg, first, sorted(its, key=lambda x: x[2]))
             for seg, (first, its) in sorted(near.items(), key=lambda kv: kv[1][0])]
    if far:
        lists.append(('far', None, None, sorted(((seg, forced.get(lin, nm), lin) for seg, (lin, nm) in far.items()),
                                                key=lambda x: x[2])))
    return lists, game, cheap, source, dgroup


def dataowner_rows(pid, dgroup, game):
    """{linear address: module} of the hand-made rows 'dataowner<TAB>addr<TAB>module<TAB>evidence' in hints.tsv: the
    label (or far segment) at addr belongs to module, whatever the rules say."""
    out = {}
    path = os.path.join(RE_DIR, *pid.split('/'), 'hints.tsv')
    if not os.path.exists(path):
        return out
    with open(path, encoding='utf-8') as fh:
        for line in fh:
            f = line.split('#', 1)[0].strip().split('\t')
            if f[0] != 'dataowner' or len(f) < 3:
                continue
            seg, off = f[1].split(':')
            lin = (dgroup if seg == 'DGROUP' else int(seg, 16)) * 16 + int(off, 16)
            if f[2] not in game:
                raise SystemExit('hints.tsv: dataowner %s: %s is no game module' % (f[1], f[2]))
            out[lin] = f[2]
    return out


def link_order(lists, game, cheap):
    """The resident modules in code order with the overlays where the data costs least; (order, cost, notes)."""
    ovl = [m for m in game if m.startswith('ovl')]
    res = [m for m in game if m not in ovl]

    def total(order):
        return sum(assign(x[3], order, cheap)[0] for x in lists)

    if not ovl:
        order = list(game)
        return order, total(order), []
    costs = []
    for p in range(len(res) + 1):
        order = res[:p] + ovl + res[p:]
        costs.append((total(order), -p, order))
    costs.sort()                                       # ties: as late as the data allows, as the emitter has it
    best, _p, order = costs[0]
    ties = [res[-c[1] - 1] if c[1] else '-' for c in costs[1:] if c[0] == best]
    worse = next((c for c in costs if c[0] > best), None)
    notes = ['overlays as a block after %s: cost %.1f%s%s' % (
        res[-costs[0][1] - 1] if costs[0][1] else '-', best,
        ' (the same after %s)' % ', '.join(ties) if ties else '',
        ' (next best %.1f, after %s)' % (worse[0], res[-worse[1] - 1] if worse[1] else '-') if worse else '')]
    moved = True
    while moved:
        moved = False
        for o in ovl:
            i = order.index(o)
            rest = order[:i] + order[i + 1:]
            lo = rest.index(ovl[ovl.index(o) - 1]) + 1 if ovl.index(o) else 0
            hi = rest.index(ovl[ovl.index(o) + 1]) if ovl.index(o) + 1 < len(ovl) else len(rest)
            for q in range(lo, hi + 1):
                cand = rest[:q] + [o] + rest[q:]
                if cand == order:
                    continue
                c = total(cand)
                if c < best:
                    notes.append('%s moved after %s: cost %.1f' % (o, cand[q - 1] if q else '-', c))
                    best, order, moved = c, cand, True
                    break
    return order, best, notes


def partition(pid):
    lists, game, cheap, source, dgroup = item_lists(pid)
    order, cost, notes = link_order(lists, game, cheap)
    rows, report = [], []
    for kind, seg, first, its in lists:
        _c, owners = assign(its, order, cheap, back=True)
        prev = None
        for j, ((name, nm, lin), k) in enumerate(zip(its, owners)):
            m = order[k]
            if isinstance(nm, str):
                nm = {nm}
            ok = '' if not nm or m in nm else '~' if m in cheap else '!'
            report.append((source.get(name, 'fardata'), seg or name, name, lin, sorted(nm), m, ok))
            if kind == 'far':
                rows.append((fmt(lin, lin >> 4, dgroup), m, name, name))
                continue
            if m == prev:
                continue
            at = lin
            if j == 0 and not (first & 1 and lin == first + 1):  # else an alignment gap: the linker writes it
                at = first
            rows.append((fmt(at, dgroup, dgroup), m, seg, name))
            prev = m
    return rows, report, order, cost, notes, cheap


def fmt(lin, frame, dgroup):
    f = frame if isinstance(frame, int) else int(frame, 16)
    if f == dgroup:
        return 'DGROUP:%04x' % (lin - dgroup * 16)
    return '%04x:%04x' % (f, lin - f * 16)


def write_rows(pid, rows):
    path = os.path.join(RE_DIR, *pid.split('/'), 'hints.tsv')
    text = open(path, encoding='utf-8').read() if os.path.exists(path) else ''
    lines = text.split('\n')
    if BEGIN in lines:
        a, b = lines.index(BEGIN), lines.index(END)
        lines = lines[:a] + lines[b + 1:]
    while lines and lines[-1] == '':
        lines.pop()
    block = [BEGIN]
    for addr, m, seg, name in rows:
        block.append('module\t%s\t%s_d\t%s from %s (datapart.py)' % (addr, m, seg, name))
    block.append(END)
    with open(path, 'w', encoding='utf-8', newline='\n') as fh:
        fh.write('\n'.join(lines + block) + '\n')
    return len(rows)


def main(argv):
    args = [a for a in argv if not a.startswith('--')]
    if len(args) != 1:
        print(__doc__)
        return 2
    pid = args[0]
    rows, report, order, cost, notes, cheap = partition(pid)
    if '--list' in argv:
        for dm, seg, name, lin, nm, m, ok in report:
            print('%-8s %-8s %-28s %05x %-8s %s%s' % (dm, seg, name, lin, m, ' '.join(nm) or '-',
                                                      '  ' + ok if ok else ''))
    owned = collections.Counter(r[5] for r in report)
    print('%s: %d data labels, %d owners, %d rows, cost %.1f; %d labels owned by a data-only module (%s) that does '
          'not name them, %d by another module' % (
              pid, len(report), len(owned), len(rows), cost, sum(r[6] == '~' for r in report),
              ' '.join(sorted(cheap)) or '-', sum(r[6] == '!' for r in report)))
    for n in notes:
        print('  ' + n)
    print('  link order: ' + ' '.join(order))
    runs = []
    for r in report:
        if not r[6]:
            continue
        if runs and runs[-1][-1][1] == r[1] and runs[-1][-1][5] == r[5]:
            runs[-1].append(r)
        else:
            runs.append([r])
    for run in runs:
        if run[0][6] == '~' and '--list' not in argv:
            continue
        print('  %s %s %05x..%05x owner %s%s, named by %s (%d labels)' % (
            run[0][0], run[0][1], run[0][3], run[-1][3], run[0][5], ' (data only)' if run[0][6] == '~' else '',
            ' '.join(sorted(set().union(*(set(x[4]) for x in run)))), len(run)))
    if '--write' in argv:
        print('%d rows written to hints.tsv' % write_rows(pid, rows))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
