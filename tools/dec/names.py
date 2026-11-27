# SPDX-License-Identifier: GPL-3.0-or-later
"""Keep the names of the C and the analysis database in step (docs/97-phase3.md §4, WP4).

Usage: python -I tools/dec/names.py check [<program>...]
       python -I tools/dec/names.py sync <program>...

The database (derived/re/<program>/hints.tsv, rows 'name<TAB>addr<TAB>link name<TAB>evidence') is the registry of
names: the emitter writes the assembler with them and the Ghidra view shows them. In C every function, global and
extern of another module carries its address tag, `/*@ 0000:0239 */` (before the line of its head, or at the start
of its declaration's line); its link name is the C identifier with Borland's leading underscore. Static
definitions have no link name and are left out.

check  fails for each tagged definition whose address has no name row, or a row with another name, and for two
       tags at one address with different names. Without programs, every program with C (derived/dec/).
sync   writes the C's names into hints.tsv: a missing row is appended, a row with another name is renamed (its
       evidence kept). Then run tools/re/propagate.py _extracted --write, which the emitter reads (names.tsv).

A file of derived/dec/<game>/common/ is a module of several programs (common/uses.tsv, tools/build/build.py
dec_source); its tags give the addresses of the first program it lists. For another program the tags are moved to
that program's addresses through the generated assembler of the two modules (and their data files), which are the
same but for the names of the symbols: each symbol the one module uses or defines at a place has the other's at the
same place (twin_map). Two data files whose programs label other places of the same bytes split their db lines
differently; when their pieces have the same sizes, each label moves to its offset in the other's piece
(data_by_offset).
"""
import collections, glob, os, re, sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, '..', '..'))
DEC = os.path.join(ROOT, 'derived', 'dec')
RE_DIR = os.path.join(ROOT, 'derived', 're')
ASM_DIR = os.path.join(ROOT, 'derived', 'asm')
sys.path[:0] = [os.path.join(ROOT, 'tools', 'build')]
import build  # noqa: E402

TAG = re.compile(r'/\*@\s*((?:[0-9a-fA-F]{4}|DGROUP|o[0-9a-fA-F]{4}):[0-9a-fA-F]{4})\s*\*/')
FUNC = re.compile(r'\b([A-Za-z_]\w*)\s*\(')
VAR = re.compile(r'\b([A-Za-z_]\w*)\s*(?:\[[^\]]*\]\s*)*(?:=|;|,)')


def declared_name(text):
    """The identifier a declaration or function head declares: before its first '(' when that follows the name
    (a function, or a pointer to one), else the last name before '[', '=' , ';' or ','."""
    text = re.sub(r'/\*.*?\*/', ' ', text)
    text = re.sub(r'\b(?:DT_PLATFORM|extern|register|const|volatile|unsigned|signed|FAR|NEAR|HUGE)\b', ' ',
                  text)
    m = re.match(r'\s*(?:struct|union|enum)\s+\w+\s*(\*\s*)*([A-Za-z_]\w*)', text)
    p = re.compile(r'\(\s*\*+\s*([A-Za-z_]\w*)\s*\)').match(text, text.find('(')) if '(' in text else None
    if p and '=' not in text[:p.start()]:
        return p.group(1)                                 # a pointer to a function: (*name)(...)
    f = FUNC.search(text)
    if f and '=' not in text[:f.start()]:
        return f.group(1)
    v = VAR.search(text)
    if v:
        return v.group(1)
    return m.group(2) if m else None


def c_tags(path):
    """[(addr, C name, line)] of the tagged, non-static declarations of one C file."""
    out = []
    lines = open(path, encoding='utf-8').read().split('\n')
    for i, line in enumerate(lines):
        m = TAG.search(line)
        if not m:
            continue
        rest = line[m.end():].strip()
        if not rest:                                      # the tag on its own line: the head follows
            rest = lines[i + 1] if i + 1 < len(lines) else ''
        if re.search(r'\bstatic\b', rest):
            continue
        name = declared_name(rest)
        if name:
            out.append((m.group(1).lower().replace('dgroup', 'DGROUP'), name, i + 1))
    return out


def hint_rows(pid):
    path = os.path.join(RE_DIR, *pid.split('/'), 'hints.tsv')
    rows = []
    if not os.path.exists(path):                          # a program without hand-made hints (yet)
        return path, rows
    with open(path, encoding='utf-8', newline='') as fh:
        for line in fh.read().split('\n'):
            rows.append(line)
    return path, rows


def names_of(rows):
    out = {}
    for k, line in enumerate(rows):
        f = line.split('\t')
        if f[0] == 'name' and len(f) >= 3:
            out[f[1]] = (f[2], k)
    return out


def programs():
    return sorted(os.path.relpath(os.path.dirname(p), DEC).replace('\\', '/')
                  for p in glob.glob(os.path.join(DEC, '*', '*', 'modules.tsv')))


LABEL = re.compile(r'^[flc]_(o?[0-9a-f]{4})_([0-9a-f]{4})$|^d_([0-9a-f]{4})$')
TOKEN = re.compile(r'[A-Za-z_@$?][\w@$?]*|\S')


def program_names(pid):
    """{name: address} of a program's names.tsv (every named place: the hand-made names and the library's)."""
    out = {}
    path = os.path.join(RE_DIR, *pid.split('/'), 'names.tsv')
    if os.path.exists(path):
        with open(path, encoding='utf-8') as fh:
            for line in fh:
                f = line.rstrip('\n').split('\t')
                if len(f) >= 3 and not line.startswith('#') and ':' in f[1]:
                    out.setdefault(f[2], f[1])
    return out


def label_addr(token, names):
    """The tag address of a symbol of the generated assembler: from its generated name (f_1a47_0005, d_8100) or
    from names.tsv; None for anything else."""
    m = LABEL.match(token)
    if m:
        return 'DGROUP:' + m.group(3) if m.group(3) else '%s:%s' % (m.group(1), m.group(2))
    return names.get(token)


CODE_LABEL = re.compile(r'^([A-Za-z_@$?][\w@$?]*):$')


def asm_lines(path):
    """The token lines of a generated module, and {line index: [labels]} of the code labels before each line.
    EXTRN and PUBLIC lines are left out (which symbols a program exports), and the labels are apart: one program
    may have an entry more inside a function than the other (an address that its code takes)."""
    out, labels = [], collections.defaultdict(list)
    with open(path, encoding='utf-8') as fh:
        for line in fh:
            line = line.split(';')[0].rstrip()
            m = CODE_LABEL.match(line.strip())
            if m:
                labels[len(out)].append(m.group(1))
            elif line.strip() and not line.startswith(('EXTRN ', 'PUBLIC ')):
                out.append(TOKEN.findall(line))
    return out, labels


def label_kind(t):
    return 'local' if t.startswith('l_') else 'func'


SEG_HEAD = re.compile(r'^(\w+) SEGMENT$')
SEG_SPAN = re.compile(r'^; [0-9a-f]{4}:([0-9a-f]{4})-([0-9a-f]{4}), \d+ bytes$')
DATA_LABEL = re.compile(r'^([A-Za-z_@$?][\w@$?]*) label byte$')


def data_spans(path):
    """[(segment, start, end)] of a generated data file's pieces, and [(label, segment index)] of its labels."""
    spans, labels, seg = [], [], None
    with open(path, encoding='utf-8') as fh:
        for line in fh:
            line = line.strip()
            m = SEG_HEAD.match(line)
            if m:
                seg = m.group(1)
                continue
            m = SEG_SPAN.match(line)
            if m and seg:
                spans.append((seg, int(m.group(1), 16), int(m.group(2), 16)))
                continue
            m = DATA_LABEL.match(line)
            if m and spans:
                labels.append((m.group(1), len(spans) - 1))
    return spans, labels


def data_refs(path):
    """The symbols a generated data file names in its dd and dw lines, in order."""
    out = []
    with open(path, encoding='utf-8') as fh:
        for line in fh:
            m = DATA_REF.match(line.split(';')[0].strip())
            if m:
                out.append(m.group(1))
    return out


DATA_REF = re.compile(r'^d[dw] (?:offset )?([A-Za-z_@$?][\w@$?]*)')


def data_by_offset(a, b, src_names, out, dst_names):
    """The twin data files a (src) and b (dst) when their lines differ (the two programs label other places of the
    same bytes, so a label splits the db lines elsewhere): when their pieces have the same segments and sizes, each
    label of a moves to the same offset in b's piece, and the symbols the data names pair in order. Fills out; False
    when the pieces differ."""
    (sa, la), (sb, _lb) = data_spans(a), data_spans(b)
    if not sa or [(s, e - st) for s, st, e in sa] != [(s, e - st) for s, st, e in sb]:
        return False
    ra, rb = data_refs(a), data_refs(b)                # the symbols the data names (far pointers), in order
    if len(ra) == len(rb):
        for t, u in zip(ra, rb):
            ta, ua = label_addr(t, src_names), label_addr(u, dst_names)
            if ta and ua and out.setdefault(ta, ua) != ua:
                return False
    for label, i in la:
        addr = label_addr(label, src_names)
        if not addr or not addr.startswith('DGROUP:'):
            continue
        off = int(addr.split(':')[1], 16) - sa[i][1]
        if not 0 <= off < sa[i][2] - sa[i][1]:
            return False
        moved = 'DGROUP:%04x' % (sb[i][1] + off)
        if out.setdefault(addr, moved) != moved:
            return False
    return True


def twin_map(src, smod, dst, dmod):
    """{address in src: address in dst} of the symbols that module smod of program src and its twin dmod of dst
    use or define, from their generated assembler (<module>.asm and <module>_d.asm): the two are the same module,
    so they differ only in the symbols' names."""
    sn, dn = program_names(src), program_names(dst)
    out = {}
    for suffix in ('', '_d'):
        a = os.path.join(ASM_DIR, *src.split('/'), smod + suffix + '.asm')
        b = os.path.join(ASM_DIR, *dst.split('/'), dmod + suffix + '.asm')
        if not os.path.exists(a) and not os.path.exists(b):
            continue
        if not os.path.exists(a) or not os.path.exists(b):
            raise build.emit.EmitError('%s %s and %s %s: only one has a data file' % (src, smod, dst, dmod))
        (la, ka), (lb, kb) = asm_lines(a), asm_lines(b)
        if len(la) != len(lb) or any(len(x) != len(y) for x, y in zip(la, lb)):
            if suffix == '_d' and data_by_offset(a, b, sn, out, dn):
                continue
            raise build.emit.EmitError('%s %s and %s %s: not the same module' % (src, smod, dst, dmod))
        pairs = [p for x, y in zip(la, lb) for p in zip(x, y)]
        for k in sorted(set(ka) & set(kb)):
            if len(ka[k]) == len(kb[k]):
                pairs += list(zip(ka[k], kb[k]))
            else:                                       # an entry more on one side: pair a kind found once on each
                for kind in ('func', 'local'):
                    x = [t for t in ka[k] if label_kind(t) == kind]
                    y = [t for t in kb[k] if label_kind(t) == kind]
                    if len(x) == len(y) == 1:
                        pairs.append((x[0], y[0]))
        for t, u in pairs:
            ta, ua = label_addr(t, sn), label_addr(u, dn)
            if ta and ua:
                if out.setdefault(ta, ua) != ua:
                    raise build.emit.EmitError('%s %s and %s %s: %s is %s and %s' % (
                        src, smod, dst, dmod, ta, out[ta], ua))
    return out


def by_name(src, dst):
    """{address in src: address in dst} of the names both programs' hints.tsv give: the move of a shared file's tags
    to another game's program (derived/dec/ww/, docs/9b-phase7.md section 4.6), whose compiler differs, so its
    generated assembler does not pair with the first's (twin_map)."""
    a = {row[0]: addr for addr, row in names_of(hint_rows(src)[1]).items()}
    b = {row[0]: addr for addr, row in names_of(hint_rows(dst)[1]).items()}
    return {a[n]: b[n] for n in a if n in b}


def program_tags(pid):
    """[(addr, C name, file, line)] of the tagged names of a program's C: its own files and the common files
    that are its modules, their tags moved to its addresses. A tag with no place in the program has addr None."""
    tags = []
    for c in sorted(glob.glob(os.path.join(DEC, *pid.split('/'), '*.c'))):
        rel = os.path.relpath(c, ROOT).replace('\\', '/')
        tags += [(a, n, rel, ln) for a, n, ln in c_tags(c)]
    game = pid.split('/')[0]
    for f, p, m in build.dec_uses(game):
        if p != pid:
            continue
        path, (tp, tm) = build.dec_source(p, m)
        rel = os.path.relpath(path, ROOT).replace('\\', '/')
        if (tp, tm) == (p, m):
            moved = None
        elif tp.split('/')[0] != p.split('/')[0]:
            moved = by_name(tp, p)                      # another game's compiler: the assembler differs
        else:
            moved = twin_map(tp, tm, p, m)
        tags += [(a if moved is None else moved.get(a), n, rel, ln) for a, n, ln in c_tags(path)]
    return tags


def check(pid):
    _path, rows = hint_rows(pid)
    have = names_of(rows)
    bad = []
    seen = {}
    for addr, name, rel, ln in program_tags(pid):
        link = '_' + name
        if addr is None:
            bad.append('%s:%d: %s has no place in %s (twin_map)' % (rel, ln, name, pid))
            continue
        if addr in seen and seen[addr] != name:
            bad.append('%s:%d: %s at %s, also tagged as %s' % (rel, ln, name, addr, seen[addr]))
        seen[addr] = name
        row = have.get(addr)
        if row is None:
            bad.append('%s:%d: %s at %s has no name row in hints.tsv' % (rel, ln, name, addr))
        elif row[0] != link:
            bad.append('%s:%d: %s at %s, hints.tsv names it %s' % (rel, ln, name, addr, row[0]))
    return bad, len(seen)


def sync(pid):
    path, rows = hint_rows(pid)
    have = names_of(rows)
    added = renamed = 0
    for addr, name, rel, _ln in program_tags(pid):
        link = '_' + name
        if addr is None:
            continue
        row = have.get(addr)
        if row is None:
            if rows and rows[-1] == '':
                rows.insert(len(rows) - 1, 'name\t%s\t%s\tC name (%s)' % (addr, link, rel))
            else:
                rows.append('name\t%s\t%s\tC name (%s)' % (addr, link, rel))
            have[addr] = (link, len(rows) - 1)
            added += 1
        elif row[0] != link:
            f = rows[row[1]].split('\t')
            f[2] = link
            rows[row[1]] = '\t'.join(f)
            have[addr] = (link, row[1])
            renamed += 1
    with open(path, 'w', encoding='utf-8', newline='') as fh:
        fh.write('\n'.join(rows))
    return added, renamed


def main(argv):
    if not argv or argv[0] not in ('check', 'sync'):
        print(__doc__)
        return 2
    pids = argv[1:] or (programs() if argv[0] == 'check' else [])
    if not pids:
        print('sync: name the programs')
        return 2
    bad = 0
    for pid in pids:
        if argv[0] == 'check':
            problems, n = check(pid)
            print('%s: %d tagged names, %s' % (pid, n, '%d problems' % len(problems) if problems else 'in step'))
            for p in problems:
                print('  ' + p)
            bad += bool(problems)
        else:
            added, renamed = sync(pid)
            print('%s: %d name rows added, %d renamed%s' % (
                pid, added, renamed, '; now run tools/re/propagate.py _extracted --write' if added or renamed else ''))
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
