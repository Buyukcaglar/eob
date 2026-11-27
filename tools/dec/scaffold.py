# SPDX-License-Identifier: GPL-3.0-or-later
"""The starting C file of a game module (docs/97-phase3.md WP4).

Usage: python -I tools/dec/scaffold.py <program> <module> [--out file.c] [--no-asm]

Writes derived/dec/<program>/<module>.c (or --out), and never overwrites a file. Read from the generated
assembler of the module (derived/asm/<program>/<module>.asm) and the labels of the byte-identical build
(build/asm/<program>/labels.tsv, tools/build/build.py <program>):

  * an extern declaration with its address tag for every symbol of another module that the module uses;
  * the module's data in link order, each label a tagged definition sized to the next label, with the assembler's
    lines as the initialiser to write and the module's functions that name it (a string only one function names
    is likely a literal of it: the literal pool follows the initialised globals);
  * the module's functions in order, each with its address tag and an empty body, holding as comments the Ghidra
    draft (build/dec-draft/<game>/<program>/<frame>_<off>.c, tools/re/ghidra/view.py decompile) when there is one,
    and the original's instructions (unless --no-asm).

Names are the database's (the assembler's labels): a C identifier is the link name without Borland's leading
underscore. An object of a hints.tsv 'object' row (WP9) is declared with its type from the game's types.h
(derived/dec/<game>/include/, then included); other types and the prototypes are left to write ('TODO'). The dead
stack cleanup that follows a call of exit or abort, which the analysis takes as a function entry, stays with the
function before it, as does a label the code before it falls into (a second entry: C has none, so the C function
starts at the first). The file compiles as it is, so tools/dec/match.py can compare it from the start.
"""
import glob, os, re, sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, '..', '..'))
ASM = os.path.join(ROOT, 'derived', 'asm')
DEC = os.path.join(ROOT, 'derived', 'dec')
OBJ = os.path.join(ROOT, 'build', 'asm')
DRAFT = os.path.join(ROOT, 'build', 'dec-draft')
COMPILER = {'eob1': 'Turbo C++ 1.00', 'eob2': 'Borland C++ 2.0', 'eob3': 'Borland C++ 3.1'}

PIECE = re.compile(r'^; (o?[0-9a-f]{4}):([0-9a-f]{4})-([0-9a-f]{4}), (\d+) bytes')
LABEL = re.compile(r'^([A-Za-z_@$?][\w@$?]*):\s*$')
DATA_LABEL = re.compile(r'^([A-Za-z_@$?][\w@$?]*) label (?:byte|word|dword)\s*$')
SEGLINE = re.compile(r'^(\S+) (SEGMENT|ENDS)\b')
EXTRN = re.compile(r'^EXTRN ([^:]+):(\w+)')
NORETURN = re.compile(r'\bcall\s+(?:near|far)\s+ptr\s+_(?:exit|abort|_exit)\b')
WORD = re.compile(r'[A-Za-z_@$?][\w@$?]*')
TRANSFER = re.compile(r'^\s*(?:ret|retf|iret|jmp|db|dw|dd)\b|\blabel\b')    # no fall-through (data in code too)


def c_name(link):
    return link[1:] if link.startswith('_') and len(link) > 1 else link


def labels(pid):
    """name -> (module, seg, space, linear address, insn) and the DGROUP frame, from labels.tsv."""
    path = os.path.join(OBJ, *pid.split('/'), 'labels.tsv')
    if not os.path.exists(path):
        raise SystemExit('%s: no %s (run tools/build/build.py %s)' % (pid, os.path.relpath(path, ROOT), pid))
    out, dgroup = {}, None
    with open(path, encoding='utf-8') as fh:
        for line in fh:
            f = line.rstrip('\n').split('\t')
            if f[0] == '#dgroup':
                dgroup = int(f[1], 16)
                continue
            out[f[0]] = (f[1], f[2], f[3], int(f[4], 16), f[6] == '1')
    return out, dgroup


def objects(pid, dgroup):
    """linear address -> (type, count) of the program's hints.tsv 'object' rows (WP9)."""
    out = {}
    path = os.path.join(ROOT, 'derived', 're', *pid.split('/'), 'hints.tsv')
    if dgroup is None or not os.path.exists(path):
        return out
    with open(path, encoding='utf-8') as fh:
        for line in fh:
            f = line.split('#', 1)[0].strip().split('\t')
            if f[0] == 'object' and len(f) >= 4 and f[1].startswith('DGROUP:'):
                m = re.match(r'^(\w+)(?:\s+(FAR|NEAR)\s*\*)?(?:\[(\d+)\])?$', f[3])
                if m:
                    t = m.group(1) + (' %s *' % m.group(2) if m.group(2) else ' ')
                    out[dgroup * 16 + int(f[1][7:], 16)] = (t, int(m.group(3) or 1))
    return out


def declarator(obj, name):
    """'Type name[count]' of an object ('u8 FAR *name' of a pointer)."""
    return '%s%s%s' % (obj[0], name, '[%d]' % obj[1] if obj[1] > 1 else '')


def tag(sp, lin, frame, dgroup):
    if sp != 'r':
        return '%s:%04x' % (sp, lin)
    if frame == dgroup:
        return 'DGROUP:%04x' % (lin - dgroup * 16)
    return '%04x:%04x' % (frame, lin - frame * 16)


def parse(asm_path):
    """Pieces of the module in order: [{'seg', 'frame', 'start', 'size', 'code', 'items': [(label, kind, lines)]}],
    the externs [(name, kind)]. kind: 'func', 'frag' (dead code after a call of exit), 'entry' (a label the code
    before it falls into), 'local', 'data'."""
    lines = open(asm_path, encoding='utf-8').read().split('\n')
    pieces, externs = [], []
    cur, seg_is_code, last_insn = None, {}, ''
    for line in lines:
        m = EXTRN.match(line)
        if m:
            externs.append((m.group(1), m.group(2)))
            continue
        m = SEGLINE.match(line)
        if m:
            if m.group(2) == 'SEGMENT':
                if "'" in line:                                   # the declaration at the top: its class
                    seg_is_code[m.group(1)] = "'CODE'" in line
                    continue
                cur = {'seg': m.group(1), 'frame': None, 'start': 0, 'size': 0,
                       'code': seg_is_code.get(m.group(1), False), 'items': []}
                pieces.append(cur)
            else:
                cur = None
            continue
        if cur is None:
            continue
        m = PIECE.match(line)
        if m and cur['frame'] is None:
            cur['frame'], cur['start'], cur['size'] = m.group(1), int(m.group(2), 16), int(m.group(4))
            continue
        m = LABEL.match(line) if cur['code'] else DATA_LABEL.match(line)
        if m:
            name = m.group(1)
            if cur['code']:
                if name.startswith('l_'):
                    kind = 'local'
                elif NORETURN.search(last_insn):
                    kind = 'frag'
                elif cur['items'] and last_insn and not TRANSFER.match(last_insn):
                    kind = 'entry'                        # reached by falling through: a second entry, not a function
                else:
                    kind = 'func'
            else:
                kind = 'data'
            cur['items'].append([name, kind, []])
            continue
        if line.strip() and not line.startswith(('IFDEF', 'ELSE', 'ENDIF', ';')):
            if cur['items']:
                cur['items'][-1][2].append(line)
            last_insn = line
    return pieces, externs


def scaffold(pid, module, with_asm=True):
    game, prog = pid.split('/')
    lab, dgroup = labels(pid)
    pieces, externs = parse(os.path.join(ASM, game, prog, module + '.asm'))
    src = 'derived/asm/%s/%s.asm' % (pid, module)
    dpath = os.path.join(ASM, game, prog, module + '_d.asm')
    if os.path.exists(dpath):                         # its data file (tools/dec/datapart.py, WP8)
        dpieces, dexterns = parse(dpath)
        pieces = pieces + dpieces
        own = {name for p in pieces for name, _k, _b in p['items']}
        externs = sorted({e for e in externs + dexterns if e[0] not in own})
        src += ' and %s_d.asm' % module
    out = ['/* %s %s: TODO what the module does. %s. */' % (prog.upper(), module, COMPILER.get(game, '')),
           '/* Scaffold written by tools/dec/scaffold.py from %s. */' % src, '',
           '#include "dt.h"', '']
    objs = objects(pid, dgroup)
    named = {lab[n][3] for n, _k in externs if n in lab} | {lab[n][3] for p in pieces for n, _k, _b in p['items']
                                                             if n in lab}
    if named & set(objs):
        out[-1:] = ['#include "types.h"', '']
    index = piece_index(game, prog)
    if externs:
        out.append('/* symbols of other modules */')
        for name, kind in sorted(externs, key=lambda x: c_name(x[0]).lower()):
            l = lab.get(name)
            t = extern_tag(l, index, dgroup) if l else None
            prefix = '/*@ %s */ ' % t if t else '/* address unknown */ '
            if l and l[4]:
                out.append('%sextern void %s();     /* TODO prototype */' % (prefix, c_name(name)))
            elif l and l[3] in objs:
                out.append('%sextern %s;' % (prefix, declarator(objs[l[3]], c_name(name))))
            else:
                out.append('%sextern char %s[];     /* TODO type */' % (prefix, c_name(name)))
        out.append('')
    nfunc = nfrag = nentry = ndata = 0
    funcs = []
    for p in pieces:
        if p['frame'] is None or not p['items'] or not p['code']:
            continue
        frame = int(p['frame'][1:] if p['frame'].startswith('o') else p['frame'], 16)
        current = None
        for name, kind, body in p['items']:
            l = lab.get(name)
            if kind == 'func' and l:
                current = {'name': name, 'tag': tag(l[2], l[3], frame, dgroup), 'lines': list(body),
                           'draft': draft(game, prog, l, frame)}
                funcs.append(current)
                nfunc += 1
            elif current:
                if kind == 'frag':
                    nfrag += 1
                elif kind == 'entry':
                    nentry += 1
                current['lines'].append('%s:' % name)
                current['lines'] += body
    users = {}                                            # data label -> the functions naming it
    for f in funcs:
        for b in f['lines']:
            for ref in WORD.findall(b.split(';')[0]):
                u = users.setdefault(ref, [])
                if c_name(f['name']) not in u:
                    u.append(c_name(f['name']))
    for p in pieces:                                      # and the data naming it (a table of pointers)
        for name, kind, body in (p['items'] if not p['code'] else ()):
            for b in body:
                for ref in set(WORD.findall(b.split(';')[0])) & set(lab) - {name}:
                    u = users.setdefault(ref, [])
                    if c_name(name) not in u:
                        u.append(c_name(name))
    for p in pieces:
        if p['frame'] is None or not p['items'] or p['code']:
            continue
        frame = int(p['frame'], 16)
        out.append('/* %s: %d bytes */' % (p['seg'], p['size']))
        items = p['items']
        for k, (name, _kind, body) in enumerate(items):
            l = lab[name]
            nxt = lab[items[k + 1][0]][3] if k + 1 < len(items) else frame * 16 + p['start'] + p['size']
            size = nxt - l[3]
            t = tag(l[2], l[3], frame, dgroup)
            uninit = all('dup(?)' in b for b in body)
            used = users.get(name, [])
            note = ('used by ' + ', '.join(used)) if used else 'no function of the module names it'
            string = (not uninit and body and all(b.strip().startswith('db ') for b in body)
                      and "'" in ''.join(body) and re.search(r'(?:^|[ ,])0\s*$', body[-1].split(';')[0]))
            if string and len(used) == 1:
                note += '; a string: a literal of it?'
            if l[3] in objs:
                out.append('/*@ %s */ %s;     /* %s%s */' % (t, declarator(objs[l[3]], c_name(name)),
                                                           '' if uninit else 'TODO initialiser; ', note))
            else:
                out.append('/*@ %s */ char %s[%d];     /* TODO type%s; %s */' % (
                    t, c_name(name), size, '' if uninit else ' and initialiser', note))
            if not uninit:
                for b in body[:12]:
                    out.append('    /* %s */' % b.strip().replace('*/', '* /'))
                if len(body) > 12:
                    out.append('    /* ... %d lines more */' % (len(body) - 12))
            ndata += 1
        out.append('')
    for f in funcs:
        out += close_func(f, with_asm)
    return '\n'.join(out) + '\n', nfunc, nfrag, nentry, ndata


def piece_index(game, prog):
    """(module, segment) -> [(frame, linear start, linear end)] from the piece headers of every module's assembler:
    the frame of a label of another module, for its address tag."""
    out = {}
    for path in glob.glob(os.path.join(ASM, game, prog, '*.asm')):
        mod = os.path.splitext(os.path.basename(path))[0]
        seg = None
        with open(path, encoding='utf-8') as fh:
            for line in fh:
                m = SEGLINE.match(line)
                if m:
                    seg = m.group(1) if m.group(2) == 'SEGMENT' and "'" not in line else None
                    continue
                m = PIECE.match(line) if seg else None
                if m:
                    f = m.group(1)
                    base = 0 if f.startswith('o') else int(f, 16) * 16
                    out.setdefault((mod, seg), []).append((f, base + int(m.group(2), 16), base + int(m.group(3), 16)))
                    seg = None
    return out


def extern_tag(l, index, dgroup):
    mod, seg, sp, lin, _insn = l
    if sp != 'r':
        return tag(sp, lin, None, dgroup)
    for f, a, b in index.get((mod, seg), ()):
        if a <= lin <= b and not f.startswith('o'):
            return tag(sp, lin, int(f, 16), dgroup)
    return None


def draft(game, prog, l, frame):
    sp, lin = l[2], l[3]
    name = ('%s_%04x' % (sp, lin)) if sp != 'r' else ('%04x_%04x' % (frame, lin - frame * 16))
    path = os.path.join(DRAFT, game, prog, name + '.c')
    if not os.path.exists(path):
        return None
    return open(path, encoding='utf-8').read().split('\n')


def close_func(f, with_asm):
    out = ['/*@ %s */' % f['tag'], 'void %s()     /* TODO prototype */' % c_name(f['name']), '{']
    if f['draft']:
        out.append('    /* Ghidra draft:')
        for d in f['draft']:
            if d.startswith('/*@'):
                continue
            out.append('       ' + d.replace('*/', '* /'))
        out.append('    */')
    if with_asm:
        out.append('    /* original:')
        for b in f['lines']:
            if b.endswith(':'):
                out.append('     ' + b)
            else:
                out.append('       ' + b.split(';')[0].rstrip().replace('*/', '* /'))
        out.append('    */')
    out += ['}', '']
    return out


def main(argv):
    args = [a for a in argv if not a.startswith('--')]
    outp = argv[argv.index('--out') + 1] if '--out' in argv else None
    if outp in args:
        args.remove(outp)
    if len(args) != 2:
        print(__doc__)
        return 2
    pid, module = args
    path = outp or os.path.join(DEC, *pid.split('/'), module + '.c')
    if os.path.exists(path):
        print('%s exists: scaffold.py never overwrites a file' % os.path.relpath(path, ROOT))
        return 1
    text, nfunc, nfrag, nentry, ndata = scaffold(pid, module, '--no-asm' not in argv)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w', encoding='utf-8', newline='\n') as fh:
        fh.write(text)
    print('%s: %d functions (with %d dead fragments and %d second entries), %d data labels' % (
        os.path.relpath(path, ROOT), nfunc, nfrag, nentry, ndata))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
