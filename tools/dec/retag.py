# SPDX-License-Identifier: GPL-3.0-or-later
"""The C of one program's module, retagged for the same module in another program (docs/97-phase3.md WP12, WP13).

Usage: python -I tools/dec/retag.py <src program> <src module> <dst program> <dst module> [--in file.c] [--out file.c]

Reads derived/dec/<src program>/<src module>.c (or --in) and writes its text with every address tag (/*@ ... */)
moved to the address the same symbol has in the destination program, to --out (default: stdout). A symbol is found
in the destination
  * by name, when the destination's labels (build/asm/<program>/labels.tsv) have the source's label: the functions
    keep their names across programs (tools/re/propagate.py);
  * else by the instructions: the two modules' generated assembler (derived/asm/<program>/<module>.asm) is aligned
    on its instructions with the symbols left out, and the symbol operands of equal instructions pair, with their
    displacements (`[_timerTicks+2]` and `[d_25b2]`; a numeric displacement `[bx+62A7h]` as a DGROUP address);
  * else, for a function of the module whose name the destination does not share, by its place among the module's
    entries (when both modules have as many), reported on stderr;
  * else, for an array the code names only at an offset (`&screenDims[k]`), by the nearest pair above it within
    200h, reported on stderr.
A tag in DGROUP's range is written DGROUP:offset. A tag it cannot move is kept and reported on stderr (exit 1), to place by hand. Both programs must have been built
(tools/build/build.py) so that their labels.tsv exist.
"""
import difflib, os, re, sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, '..', '..'))
ASM = os.path.join(ROOT, 'derived', 'asm')
DEC = os.path.join(ROOT, 'derived', 'dec')
OBJ = os.path.join(ROOT, 'build', 'asm')

TAG = re.compile(r'/\*@ ([^*]+?) \*/')
ADDR = re.compile(r';\s*(o?[0-9a-f]{4}):([0-9a-f]{4})\s*$')
LABEL = re.compile(r'^([A-Za-z_@$?][\w@$?]*)(?::| label | proc\b)')
SYM = re.compile(r'[A-Za-z_@$?][\w@$?]*(?:\+[0-9][0-9A-Fa-f]*h?(?![\w@$?]))?')
KEYWORDS = set('''byte word dword ptr offset near far short ss ds es cs ax bx cx dx si di bp sp al ah bl bh cl ch dl dh
seg dup st fword qword tbyte'''.split())


def read_labels(pid):
    """(space, linear) -> name, name -> (space, linear), DGROUP frame."""
    path = os.path.join(OBJ, *pid.split('/'), 'labels.tsv')
    if not os.path.exists(path):
        raise SystemExit('%s: no %s (run tools/build/build.py %s)' % (pid, os.path.relpath(path, ROOT), pid))
    by_addr, by_name, dgroup = {}, {}, None
    funcs = {}
    with open(path, encoding='utf-8') as fh:
        for line in fh:
            f = line.rstrip('\n').split('\t')
            if f[0] == '#dgroup':
                dgroup = int(f[1], 16)
                continue
            key = (f[3], int(f[4], 16))
            by_name[f[0]] = key
            by_addr.setdefault(key, f[0])
            if f[6] == '1' and not f[0].startswith('l_'):
                funcs.setdefault(f[1], set()).add(key)
    read_labels.funcs[pid] = {m: sorted(v, key=lambda k: k[1]) for m, v in funcs.items()}
    return by_addr, by_name, dgroup


read_labels.funcs = {}                                  # program -> {module: [(space, linear) of its entries]}


def code_frames(pid):
    """linear -> 'ffff:oooo' of every instruction of the program's 'r' space (the comments of its assembler)."""
    out = {}
    d = os.path.join(ASM, *pid.split('/'))
    for f in os.listdir(d):
        if f.endswith('.asm'):
            with open(os.path.join(d, f), encoding='utf-8') as fh:
                for line in fh:
                    m = PIECE.match(line)
                    if m:                       # a piece's header: its frame for the data it holds
                        fr = int(m.group(1), 16)
                        code_frames.pieces.append((fr * 16 + int(m.group(2), 16), fr * 16 + int(m.group(3), 16), fr))
                        continue
                    m = ADDR.search(line)
                    if m and not m.group(1).startswith('o'):
                        out[int(m.group(1), 16) * 16 + int(m.group(2), 16)] = '%s:%s' % (m.group(1), m.group(2))
    return out


code_frames.pieces = []                                 # [(first linear, end linear, frame)] of the pieces' headers
PIECE = re.compile(r'^; ([0-9a-f]{4}):([0-9a-f]{4})-([0-9a-f]{4}), \d+ bytes')


def parse_tag(t, dgroup):
    """(space, linear) of a tag, or None."""
    m = re.match(r'^DGROUP:([0-9a-f]{4})$', t)
    if m:
        return 'r', dgroup * 16 + int(m.group(1), 16)
    m = re.match(r'^(o[0-9a-f]{4}):([0-9a-f]{4})$', t)
    if m:
        return m.group(1), int(m.group(2), 16)
    m = re.match(r'^([0-9a-f]{4}):([0-9a-f]{4})$', t)
    if m:
        return 'r', int(m.group(1), 16) * 16 + int(m.group(2), 16)
    return None


def fmt_tag(key, dgroup, frames):
    sp, lin = key
    if sp != 'r':
        return '%s:%04x' % (sp, lin)
    if dgroup * 16 <= lin < dgroup * 16 + 0x10000:     # DGROUP first: a data file's comments may use its own frame
        return 'DGROUP:%04x' % (lin - dgroup * 16)
    if lin in frames:
        return frames[lin]
    for first, end, fr in code_frames.pieces:          # data in a segment of its own (_OVRDATA_, far data)
        if first <= lin <= end:
            return '%04x:%04x' % (fr, lin - fr * 16)
    return None


def instructions(pid, module):
    """[(normalised text, [symbol operand tokens])] of the module's code, in order."""
    out = []
    with open(os.path.join(ASM, *pid.split('/'), module + '.asm'), encoding='utf-8') as fh:
        for line in fh:
            if not ADDR.search(line) or not line.startswith('    '):
                continue
            text = line.split(';')[0].strip()
            parts = text.split(None, 1)
            if not parts:
                continue
            ops = parts[1] if len(parts) > 1 else ''
            syms = []

            def rep(m):
                tok = m.group(0)
                base = re.split(r'\+', tok)[0]
                if base.lower() in KEYWORDS or re.match(r'^[0-9][0-9A-Fa-f]*h?$', base):
                    return tok
                syms.append(tok)
                return 'S'
            norm = SYM.sub(rep, ops)
            # a numeric displacement of 100h or more in a memory operand: a DGROUP address the analysis left a
            # number (an index displacement, [bx+62A7h]); it pairs as '#<offset>'
            nums = []

            def num(m):
                v = int(m.group(2), 16)
                if v < 0x100:
                    return m.group(0)
                nums.append('#%x' % ((-v if m.group(1) == '-' else v) & 0xffff))
                return m.group(1) + 'N'
            norm = re.sub(r'(?<=[\[\w])([+-])([0-9][0-9A-Fa-f]*)h(?=\])', num, norm)
            norm = re.sub(r'(?<=\[)()([0-9][0-9A-Fa-f]*)h(?=\])', num, norm)
            out.append((parts[0] + ' ' + norm, syms + nums))
    return out


def split_sym(tok):
    base, _, disp = tok.partition('+')
    if not disp:
        return base, 0
    return base, int(disp[:-1], 16) if disp.lower().endswith('h') else int(disp)


def pairs(src_pid, src_mod, dst_pid, dst_mod, src_names, dst_names, src_dg, dst_dg):
    """{src (space, linear): dst (space, linear)} from the symbol operands of the aligned instructions."""
    a = instructions(src_pid, src_mod)
    b = instructions(dst_pid, dst_mod)
    out = {}
    sm = difflib.SequenceMatcher(None, [x[0] for x in a], [x[0] for x in b], autojunk=False)
    for op, i1, i2, j1, j2 in sm.get_opcodes():
        if op != 'equal':
            continue
        for k in range(i2 - i1):
            for s, d in zip(a[i1 + k][1], b[j1 + k][1]):
                sk, dk = resolve(s, src_names, src_dg), resolve(d, dst_names, dst_dg)
                if sk and dk:
                    out.setdefault(sk, dk)
    return out


def resolve(tok, names, dgroup):
    """(space, linear) of a symbol operand token ('_x+2', or '#62a7', a DGROUP offset), or None."""
    if tok.startswith('#'):
        return 'r', dgroup * 16 + int(tok[1:], 16)
    base, disp = split_sym(tok)
    if base not in names:
        return None
    sp, lin = names[base]
    return sp, lin + disp


def data_pieces(pid, module):
    """{segment: (first linear, end linear)} of the module's data file (<module>_d.asm), from its pieces' headers."""
    out, seg = {}, None
    path = os.path.join(ASM, *pid.split('/'), module + '_d.asm')
    if not os.path.exists(path):
        return out
    with open(path, encoding='utf-8') as fh:
        for line in fh:
            m = re.match(r'^(\w+) SEGMENT\s*$', line)
            if m:
                seg = m.group(1)
                continue
            m = PIECE.match(line)
            if m and seg:
                fr = int(m.group(1), 16)
                out[seg] = (fr * 16 + int(m.group(2), 16), fr * 16 + int(m.group(3), 16))
    return out


def main(argv):
    args = [a for a in argv if not a.startswith('--')]
    opts = {}
    for k in ('--in', '--out'):
        if k in argv:
            opts[k] = argv[argv.index(k) + 1]
            args.remove(opts[k])
    if len(args) != 4:
        print(__doc__)
        return 2
    src_pid, src_mod, dst_pid, dst_mod = args
    src_by_addr, src_names, src_dg = read_labels(src_pid)
    dst_by_addr, dst_names, dst_dg = read_labels(dst_pid)
    frames = code_frames(dst_pid)
    sfun = read_labels.funcs[src_pid].get(src_mod, [])
    dfun = read_labels.funcs[dst_pid].get(dst_mod, [])
    allfun = {k for v in read_labels.funcs[src_pid].values() for k in v}
    pmap = pairs(src_pid, src_mod, dst_pid, dst_mod, src_names, dst_names, src_dg, dst_dg)
    spieces, dpieces = data_pieces(src_pid, src_mod), data_pieces(dst_pid, dst_mod)
    path =opts.get('--in') or os.path.join(DEC, *src_pid.split('/'), src_mod + '.c')
    text = open(path, encoding='utf-8').read()
    bad = []

    def move(m):
        t = m.group(1)
        key = parse_tag(t, src_dg)
        if key is None:
            return m.group(0)
        name = src_by_addr.get(key)
        dst = None
        if name and not re.match(r'^[dlf]_', name) and name in dst_names:
            dst = dst_names[name]
        elif key in pmap:
            dst = pmap[key]
        elif key in sfun and len(sfun) == len(dfun):       # a function of the module: the same place in its order
            dst = dfun[sfun.index(key)]
            print('retag: %s (%s) by its place in the module' % (t, name or '?'), file=sys.stderr)
        elif key not in allfun:     # an array named only at an offset (&a[k]): the nearest pair above, within 200h
            near = sorted((k for k in pmap if k[0] == key[0] and 0 < k[1] - key[1] < 0x200), key=lambda k: k[1])
            if near:
                k = near[0]
                dst = (pmap[k][0], pmap[k][1] - (k[1] - key[1]))
                print('retag: %s (%s) by its neighbour +%x' % (t, name or '?', k[1] - key[1]), file=sys.stderr)
        if dst is None and key[0] == 'r':  # the module's own data: the same offset in its piece of the same segment
            for seg, (lo, hi) in spieces.items():
                if lo <= key[1] < hi and seg in dpieces:
                    dlo, dhi = dpieces[seg]
                    dst = ('r', dlo + key[1] - lo)
                    print('retag: %s (%s) by its offset in %s%s' % (t, name or '?', seg, '' if hi - lo == dhi - dlo
                          else ' (the pieces differ: %d and %d bytes)' % (hi - lo, dhi - dlo)), file=sys.stderr)
        if dst is None:
            bad.append('%s (%s)' % (t, name or '?'))
            return m.group(0)
        s = fmt_tag(dst, dst_dg, frames)
        if s is None:
            bad.append('%s (%s): no tag for %s:%x' % (t, name or '?', dst[0], dst[1]))
            return m.group(0)
        return '/*@ %s */' % s
    out = TAG.sub(move, text)
    if '--out' in opts:
        with open(opts['--out'], 'w', encoding='utf-8', newline='\n') as fh:
            fh.write(out)
    else:
        sys.stdout.write(out)
    for b in bad:
        print('retag: kept %s' % b, file=sys.stderr)
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
