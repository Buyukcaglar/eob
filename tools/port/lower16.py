# SPDX-License-Identifier: GPL-3.0-or-later
"""Borland's 16-bit integer semantics for the game's C on a 32/64-bit host (docs/98-phase4.md section 4.2, WP2).

Usage: python -I tools/port/lower16.py SRC.c OUT.c [-I dir ...] [-D name[=v] ...] [--sync names.txt] [--keep]

The game's C (derived/dec/) is the matching source of 16-bit programs: int is 16 bits, long 32. A host compiler gives
it other results (int is 32 bits, long 32 or 64). This tool writes a copy that a host compiler compiles to the
original's results, in three steps:

1. types (tokens): int -> short, unsigned [int] -> unsigned short, long [int] -> int, unsigned long -> unsigned int,
   in the C file and in the game's own headers (the -I directories under derived/dec/, written to OUT's directory
   by rewrite_headers()), so that every object has the original's size;
2. clang -E: the preprocessed text (no macros are left, every expression is in one buffer);
3. expressions (clang's JSON AST of that text): every expression gets its Borland type (C's rules with a 16-bit int:
   literals typed by value and radix, unsigned short operands make an operation unsigned, sizeof is unsigned);
   every operator whose Borland type is 16 bits is narrowed to it, the operands of comparisons, / % and >> are
   converted to the Borland type first, and switch labels are converted to the switch's type. With -fwrapv the
   host's arithmetic is then the original's for every expression.

--sync FILE lists variables (one per line) whose every access becomes a sync event of the platform (section 4.6). A
name is a file-scope variable; function:name is a local of a function. The access is the whole lvalue the name
starts (v, v.f, v[i], v.a[i].f), and it becomes
    (*({ __auto_type _dt_p = &(ACCESS); dt_sync_at(&v, _dt_p, sizeof *_dt_p, KIND); _dt_p; }))
KIND: 1 read, 2 write (the left of =), 3 read and write (++, --, op=), 0 anything else (its address taken, an array
passed on): the platform groups the accesses to one variable as tools/oracle/schedule.py groups the original's.

The rewrite is text insertion at the AST's byte offsets of the preprocessed file; nothing else changes. Warnings
(constructs whose semantics the pass does not give exactly) go to stderr as file:line: lower16: ...
"""
import json, os, re, subprocess, sys

CLANG = [r'C:\Program Files\LLVM\bin\clang.exe', '/usr/bin/clang', 'clang']

# ---------------------------------------------------------------------------------------------------- step 1: types

TOKEN = re.compile(r'''
    (?P<ws>\s+)
  | (?P<lc>//[^\n]*)
  | (?P<bc>/\*.*?\*/)
  | (?P<str>"(?:\\.|[^"\\\n])*")
  | (?P<chr>'(?:\\.|[^'\\\n])*')
  | (?P<pp>\#[ \t]*(?:include)[^\n]*)
  | (?P<id>[A-Za-z_][A-Za-z0-9_]*)
  | (?P<other>.)
''', re.S | re.X)


def tokens(text):
    pos = 0
    for m in TOKEN.finditer(text):
        if m.start() != pos:
            raise ValueError('tokenizer gap at %d' % pos)
        pos = m.end()
        yield m.lastgroup, m.group(), m.start(), m.end()


def rewrite_types(text):
    """int/long keywords to the host types of the same width as Borland's."""
    toks = list(tokens(text))
    ids = [i for i, t in enumerate(toks) if t[0] == 'id']
    out = []
    last = 0
    k = 0
    while k < len(ids):
        i = ids[k]
        word = toks[i][1]
        if word not in ('int', 'unsigned', 'signed', 'long', 'short'):
            k += 1
            continue
        # a run of type keywords (whitespace and comments between them are dropped)
        run = [k]
        j = k + 1
        while j < len(ids) and toks[ids[j]][1] in ('int', 'unsigned', 'signed', 'long', 'short', 'char') and \
                all(toks[x][0] in ('ws', 'lc', 'bc') for x in range(ids[j - 1] + 1, ids[j])):
            run.append(j)
            j += 1
        words = [toks[ids[x]][1] for x in run]
        if 'char' in words:
            k = j
            continue
        uns = 'unsigned' in words
        nlong = words.count('long')
        if nlong >= 2:
            raise ValueError('long long in game C')
        if nlong:
            new = 'unsigned int' if uns else 'int'
        elif uns:
            new = 'unsigned short'
        else:
            new = 'short'
        a = toks[ids[run[0]]][2]
        b = toks[ids[run[-1]]][3]
        out.append(text[last:a])
        out.append(new)
        last = b
        k = j
    out.append(text[last:])
    return ''.join(out)


# --------------------------------------------------------------------------------------------- step 3: expressions

HOST_B = {
    'short': ('s', 16), 'unsigned short': ('u', 16), 'int': ('s', 32), 'unsigned int': ('u', 32),
    'char': ('s', 8), 'signed char': ('s', 8), 'unsigned char': ('u', 8), '_Bool': ('u', 8),
}
SPELL = {('s', 16): 'short', ('u', 16): 'unsigned short', ('s', 32): 'int', ('u', 32): 'unsigned int'}
ARITH = {'+', '-', '*', '/', '%', '&', '|', '^'}
CMP = {'==', '!=', '<', '>', '<=', '>='}


def btype_of(qt):
    """Borland integer type of a host type (after step 1), or None."""
    if qt is None:
        return None
    t = qt.get('desugaredQualType', qt.get('qualType', ''))
    t = re.sub(r'\b(const|volatile)\b', '', t).strip()
    t = re.sub(r'\s+', ' ', t)
    if t.startswith('enum '):
        return ('s', 16)
    return HOST_B.get(t)


def promote(b):
    if b is None:
        return None
    if b[1] < 16:
        return ('s', 16)
    return b


def usual(a, b):
    if a is None or b is None:
        return None
    a, b = promote(a), promote(b)
    if ('u', 32) in (a, b):
        return ('u', 32)
    if ('s', 32) in (a, b):
        return ('s', 32)
    if ('u', 16) in (a, b):
        return ('u', 16)
    return ('s', 16)


LIT = re.compile(r'^(0[xX][0-9a-fA-F]+|0[0-7]*|[1-9][0-9]*)([uUlL]*)$')


def literal_btype(tok):
    m = LIT.match(tok)
    if not m:
        raise ValueError('literal %r' % tok)
    digits, suf = m.groups()
    suf = suf.lower()
    v = int(digits, 0) if not (digits.startswith('0') and len(digits) > 1 and digits[1] not in 'xX') \
        else int(digits, 8)
    dec = not digits.startswith('0') or digits == '0'
    if 'l' in suf:
        cands = [('u', 32)] if 'u' in suf else [('s', 32), ('u', 32)]
    elif 'u' in suf:
        cands = [('u', 16), ('u', 32)]
    elif dec:
        cands = [('s', 16), ('s', 32), ('u', 32)]
    else:
        cands = [('s', 16), ('u', 16), ('s', 32), ('u', 32)]
    for c in cands:
        lim = (1 << c[1]) - 1 if c[0] == 'u' else (1 << (c[1] - 1)) - 1
        if v <= lim:
            return c, v
    raise ValueError('literal too large %r' % tok)


def conv(v, b):
    """value v converted to Borland type b."""
    m = (1 << b[1]) - 1
    v &= m
    if b[0] == 's' and v >= 1 << (b[1] - 1):
        v -= 1 << b[1]
    return v


class Lowerer:
    def __init__(self, text, sync=(), name='?'):
        self.text = text
        self.name = name
        self.ins = []           # (offset, order, text)
        self.sync = set(s for s in sync if ':' not in s)
        self.local_sync = set(tuple(s.split(':', 1)) for s in sync if ':' in s)
        self.globals = set()    # ids of the file-scope VarDecls: a plain name of the list is one of them
        self.func = None
        self.warnings = []
        self.lines = None
        self.seq = 0
        self.parent = {}        # id(node) -> its parent node (set by lower_text)

    # positions
    def rng(self, n):
        r = n.get('range')
        if not r:
            return None
        b, e = r.get('begin', {}), r.get('end', {})
        if 'offset' not in b or 'offset' not in e:
            return None
        return b['offset'], e['offset'] + e.get('tokLen', 0)

    def where(self, off):
        """file:line of offset by the preprocessor's line markers."""
        if self.lines is None:
            self.lines = []
            for m in re.finditer(r'^# (\d+) "([^"]*)"', self.text, re.M):
                self.lines.append((m.end() + 1, int(m.group(1)), m.group(2)))
        fname, line = self.name, 0
        for start, ln, f in self.lines:
            if start > off:
                break
            fname, line = f, ln + self.text.count('\n', start, off)
        return '%s:%d' % (fname, line)

    def warn(self, n, msg):
        r = self.rng(n)
        self.warnings.append('%s: lower16: %s' % (self.where(r[0]) if r else self.name, msg))

    def wrap(self, n, pre, post, depth):
        r = self.rng(n)
        if r is None:
            self.warn(n, 'no range for %s' % n.get('kind'))
            return
        # at one offset: suffixes before prefixes (adjacent nodes); prefixes outer first, suffixes inner first;
        # on one node, a later wrap (the parent's, registered after the child's) is outside an earlier one
        self.ins.append((r[0], (1, depth, -self.seq), pre))
        self.ins.append((r[1], (0, -depth, self.seq), post))
        self.seq += 1

    def wrap_sync(self, n, name, depth):
        """the access that DeclRefExpr n of a sync variable starts (section 4.6): climb through parentheses,
        members and subscripts of an array to the whole lvalue; its parent gives the kind of access."""
        top, d = n, depth
        while True:
            p = self.parent.get(id(top))
            if p is None:
                break
            k = p.get('kind')
            pin = p.get('inner', [])
            if k == 'ParenExpr' or (k == 'MemberExpr' and not p.get('isArrow')):
                top, d = p, d - 1
                continue
            if (k == 'ImplicitCastExpr' and p.get('castKind') == 'ArrayToPointerDecay'):
                q = self.parent.get(id(p))
                if q is not None and q.get('kind') == 'ArraySubscriptExpr' and q.get('inner', [None])[0] is p:
                    top, d = q, d - 2
                    continue
            break
        p = self.parent.get(id(top)) or {}
        k, pin = p.get('kind'), p.get('inner', [])
        kind = 0
        if k == 'ImplicitCastExpr' and p.get('castKind') == 'LValueToRValue':
            kind = 1
        elif k == 'BinaryOperator' and p.get('opcode') == '=' and pin and pin[0] is top:
            kind = 2
        elif k == 'CompoundAssignOperator' and pin and pin[0] is top:
            kind = 3
        elif k == 'UnaryOperator' and p.get('opcode') in ('++', '--'):
            kind = 3
        self.wrap(top, '(*({ __auto_type _dt_p = &(',
                  '); dt_sync_at(&%s, _dt_p, sizeof *_dt_p, %d); _dt_p; }))' % (name, kind), d)

    def cast(self, n, b, depth):
        self.wrap(n, '((%s)(' % SPELL[b], '))', depth)

    # Borland types
    def bt(self, n, depth=0):
        """Borland type of expression node n; also walks n's children and records the rewrites."""
        k = n.get('kind')
        inner = n.get('inner', [])
        if k == 'IntegerLiteral':
            r = self.rng(n)
            tok = self.text[r[0]:r[1]]
            b, _v = literal_btype(tok)
            return b
        if k == 'CharacterLiteral':
            return ('s', 16)
        if k in ('ParenExpr', 'ConstantExpr'):
            return self.bt(inner[0], depth + 1) if inner else None
        if k == 'DeclRefExpr':
            ref = n.get('referencedDecl', {})
            if ref.get('kind') == 'EnumConstantDecl':
                return ('s', 16)
            if ref.get('kind') == 'VarDecl' and (
                    (ref.get('name') in self.sync and ref.get('id') in self.globals) or
                    (self.func, ref.get('name')) in self.local_sync):
                self.wrap_sync(n, ref.get('name'), depth)
            return btype_of(n.get('type'))
        if k == 'ImplicitCastExpr':
            ck = n.get('castKind')
            sub = self.bt(inner[0], depth + 1)
            if ck in ('LValueToRValue', 'NoOp'):
                return sub
            if ck == 'IntegralCast':
                tb = btype_of(n.get('type'))
                if tb is not None and tb[1] <= 16:
                    return tb
                return sub
            if ck == 'IntegralToBoolean':
                return ('s', 16)
            if ck == 'PointerToIntegral' and btype_of(n.get('type')) is not None:   # DT_PTRVAL is the host's width
                self.warn(n, 'pointer converted to an integer')
            return btype_of(n.get('type'))
        if k == 'CStyleCastExpr':
            sub = self.bt(inner[0], depth + 1)
            if n.get('castKind') == 'PointerToIntegral' and btype_of(n.get('type')) is not None:   # DT_PTRVAL is the host's width
                self.warn(n, 'pointer cast to an integer')
            return btype_of(n.get('type'))
        if k == 'UnaryExprOrTypeTraitExpr' or k == 'OffsetOfExpr':
            if k == 'UnaryExprOrTypeTraitExpr' and n.get('name') == 'sizeof' and inner:
                # sizeof of an expression: its Borland type's size (sizeof(0x8000) is 2: unsigned int)
                b = self.bt(inner[0], depth + 1)
                if b is not None:
                    self.cast(inner[0], b, depth + 1)
                return ('u', 16)
            for c in inner:
                self.walk(c, depth + 1)
            return ('u', 16)
        if k == 'UnaryOperator':
            op = n.get('opcode')
            sub = self.bt(inner[0], depth + 1)
            if op in ('-', '+', '~'):
                b = promote(sub)
                if b and b[1] == 16:
                    self.cast(n, b, depth)
                return b
            if op == '!':
                return ('s', 16)
            if op in ('++', '--'):
                return sub
            return btype_of(n.get('type'))
        if k == 'BinaryOperator':
            op = n.get('opcode')
            if op in ('&&', '||'):
                self.bt(inner[0], depth + 1)
                self.bt(inner[1], depth + 1)
                return ('s', 16)
            if op == ',':
                self.bt(inner[0], depth + 1)
                return self.bt(inner[1], depth + 1)
            if op == '=':
                lb = self.bt(inner[0], depth + 1)
                self.bt(inner[1], depth + 1)
                return lb
            lb = self.bt(inner[0], depth + 1)
            rb = self.bt(inner[1], depth + 1)
            if op in ('<<', '>>'):
                b = promote(lb)
                if b is None:
                    return None
                self.cast(inner[0], b, depth + 1)
                if b[1] == 16:
                    self.cast(n, b, depth)
                return b
            c = usual(lb, rb)
            if c is None:
                return btype_of(n.get('type'))      # pointer arithmetic, floating point
            self.cast(inner[0], c, depth + 1)
            self.cast(inner[1], c, depth + 1)
            if op in CMP:
                return ('s', 16)
            if c[1] == 16:
                self.cast(n, c, depth)
            return c
        if k == 'CompoundAssignOperator':
            op = n.get('opcode')
            lb = self.bt(inner[0], depth + 1)
            rb = self.bt(inner[1], depth + 1)
            if lb is None or rb is None:
                return lb
            c = promote(lb) if op in ('<<=', '>>=') else usual(lb, rb)
            if op in ('/=', '%=') and c[0] == 'u' and lb[0] == 's':
                self.warn(n, '%s with an unsigned computation and a signed target' % op)
            if op in ('/=', '%=', '+=', '-=', '*=', '&=', '|=', '^='):
                self.cast(inner[1], c, depth + 1)
            return lb
        if k == 'ConditionalOperator':
            self.bt(inner[0], depth + 1)
            tb = self.bt(inner[1], depth + 1)
            fb = self.bt(inner[2], depth + 1)
            c = usual(tb, fb)
            if c is not None and c[1] == 16:
                self.cast(n, c, depth)
            return c if c is not None else btype_of(n.get('type'))
        if k in ('CallExpr',):
            for c in inner:
                self.bt(c, depth + 1)
            return btype_of(n.get('type'))
        if k in ('MemberExpr', 'ArraySubscriptExpr'):
            for c in inner:
                self.bt(c, depth + 1)
            return btype_of(n.get('type'))
        # anything else: walk children as statements/expressions
        for c in inner:
            self.walk(c, depth + 1)
        return btype_of(n.get('type'))

    def walk(self, n, depth=0):
        k = n.get('kind', '')
        if k == 'SwitchStmt':
            inner = n.get('inner', [])
            cond = inner[0]
            sb = promote(self.bt(cond, depth + 1))
            if sb is not None and sb[1] == 16:
                self.cast(cond, sb, depth + 1)
            for c in inner[1:]:
                self.walk_switch(c, sb, depth + 1)
            return
        if k.endswith('Expr') or k.endswith('Operator') or k.endswith('Literal'):
            self.bt(n, depth)
            return
        for c in n.get('inner', []):
            self.walk(c, depth + 1)

    def walk_switch(self, n, sb, depth):
        """case labels of a switch on a 16-bit value: the label's value as Borland converts it."""
        k = n.get('kind', '')
        if k == 'SwitchStmt':
            self.walk(n, depth)
            return
        if k == 'CaseStmt':
            inner = n.get('inner', [])
            lab = inner[0]
            if sb is not None and sb[1] == 16:
                v = self.const_value(lab)
                if v is not None:
                    nv = conv(v, sb)
                    if nv != v:
                        r = self.rng(lab)
                        self.ins.append((r[0], (1, depth, -self.seq), '%d /* ' % nv))
                        self.ins.append((r[1], (0, -depth, self.seq), ' */'))
                        self.seq += 1
            for c in inner[1:]:
                self.walk_switch(c, sb, depth + 1)
            return
        for c in n.get('inner', []):
            if c.get('kind', '').endswith('Expr') or c.get('kind', '').endswith('Operator'):
                self.walk(c, depth + 1)
            else:
                self.walk_switch(c, sb, depth + 1)

    def const_value(self, n):
        k = n.get('kind')
        inner = n.get('inner', [])
        if k == 'ConstantExpr' and 'value' in n:
            try:
                return int(n['value'])
            except ValueError:
                return None
        if k in ('ConstantExpr', 'ParenExpr', 'ImplicitCastExpr') and inner:
            return self.const_value(inner[0])
        if k == 'IntegerLiteral':
            r = self.rng(n)
            return literal_btype(self.text[r[0]:r[1]])[1]
        if k == 'CharacterLiteral':
            return int(n.get('value', 0))
        if k == 'UnaryOperator' and n.get('opcode') == '-' and inner:
            v = self.const_value(inner[0])
            return None if v is None else -v
        return None

    def apply(self):
        ins = sorted(self.ins, key=lambda x: (x[0],) + x[1])
        out = []
        last = 0
        for off, _o, t in ins:
            out.append(self.text[last:off])
            out.append(t)
            last = off
        out.append(self.text[last:])
        return ''.join(out)


def clang():
    for c in CLANG:
        if os.path.isabs(c) and os.path.exists(c):
            return c
    return 'clang'


def lower_text(itext, ast, sync=(), name='?'):
    lo = Lowerer(itext, sync, name)
    lo.globals = set(d.get('id') for d in ast.get('inner', []) if d.get('kind') == 'VarDecl')
    stack = [ast]
    while stack:
        node = stack.pop()
        for c in node.get('inner', []) or ():
            if isinstance(c, dict):
                lo.parent[id(c)] = node
                stack.append(c)
    for d in ast.get('inner', []):
        if d.get('isImplicit'):
            continue
        if d.get('kind') == 'VarDecl' and d.get('init') and d.get('storageClass') != 'extern' and \
                '*' not in d.get('type', {}).get('qualType', '*'):
            # The original's initialised data follow each other in DGROUP without gaps, and the games index past
            # an array's end into the next variable (EOB2's wllVmpMap[46] runs on into illusionWallsShown and
            # wllVmpMapRest). Each system pads differently (x86-64 aligns an array of 16 bytes or more to 16,
            # ARM64 does not), so the overrun would land elsewhere on each: alignment 1 keeps the original's
            # neighbours on all of them (with -fno-zero-initialized-in-bss, tools/port/build.py, which keeps the
            # zeros among the others). Variables holding pointers differ in size from the original's anyway.
            r = lo.rng(d)
            if r:
                lo.ins.append((r[0], (1, -1, -1), '__attribute__((aligned(1))) '))
        if d.get('kind') in ('FunctionDecl', 'VarDecl'):
            lo.func = d.get('name') if d.get('kind') == 'FunctionDecl' else None
            lo.walk(d)
    return lo.apply(), lo.warnings


def add_hooks(text, hooks, src='?'):
    """rtl_hook(id) at the start of each named function's body (derived/port/<game>/hooks.tsv: the safe points where
    the host may call the game's own functions, docs/9c-phase8.md section 4.6). The definition is found by its
    header line and the brace on the next. A hook (function, id, 'skip') returns from the function (a void one) when the
    host says so."""
    for func, hid, *mode in hooks:
        m = re.search(r'^[^\n;(){}]*\b%s\s*\([^;{}]*\)\s*\n\{\n' % re.escape(func), text, re.M)
        if not m:
            raise SystemExit('lower16: %s: no definition of %s for its hook' % (src, func))
        call = '    if (rtl_skip(%d))\n        return;\n' if mode == ['skip'] else '    rtl_hook(%d);\n'
        text = text[:m.end()] + call % hid + text[m.end():]
    if hooks:
        text = 'extern void rtl_hook(int);\nextern int rtl_skip(int);\n' + text
    return text


def run(src, out, incs, defs, sync=(), cc=None, extra=(), keep=False, target=None, hooks=()):
    cc = cc or clang()
    base = os.path.splitext(out)[0]
    with open(src, encoding='utf-8') as f:
        text = f.read()
    text = add_hooks(text, hooks, src)
    t1 = base + '.t1.c'
    with open(t1, 'w', encoding='utf-8', newline='\n') as f:
        f.write('#line 1 "%s"\n' % src.replace('\\', '/'))
        f.write(rewrite_types(text))
    flags = [] if target is None else ['--target=' + target]
    flags += ['-std=gnu11', '-nostdlibinc', '-fsigned-char', '-fno-builtin'] + list(extra)
    for d in defs:
        flags += ['-D', d]
    for i in incs:
        flags += ['-I', i]
    ifile = base + '.i'
    r = subprocess.run([cc] + flags + ['-E', t1, '-o', ifile], capture_output=True, text=True)
    if r.returncode:
        sys.stderr.write(r.stderr)
        raise SystemExit('lower16: preprocessing %s failed' % src)
    r = subprocess.run([cc] + flags + ['-fsyntax-only', '-Wno-everything', '-Xclang', '-ast-dump=json', ifile],
                       capture_output=True)
    if r.returncode:
        sys.stderr.write(r.stderr.decode('utf-8', 'replace'))
        raise SystemExit('lower16: parsing %s failed' % src)
    ast = json.loads(r.stdout)
    with open(ifile, encoding='utf-8', newline='') as f:
        itext = f.read()
    lowered, warns = lower_text(itext, ast, sync, src)
    with open(out, 'w', encoding='utf-8', newline='\n') as f:
        f.write(lowered)
    if not keep:
        for p in (t1, ifile):
            os.remove(p)
    return warns


def rewrite_headers(src_dir, out_dir):
    """the game's own headers (types.h ...) with step 1 applied."""
    os.makedirs(out_dir, exist_ok=True)
    for name in sorted(os.listdir(src_dir)):
        if name.endswith('.h'):
            with open(os.path.join(src_dir, name), encoding='utf-8') as f:
                text = f.read()
            with open(os.path.join(out_dir, name), 'w', encoding='utf-8', newline='\n') as f:
                f.write('#line 1 "%s"\n' % os.path.join(src_dir, name).replace('\\', '/'))
                f.write(rewrite_types(text))


def main(argv):
    incs, defs, sync, rest, keep = [], [], [], [], False
    it = iter(argv)
    for a in it:
        if a == '-I':
            incs.append(next(it))
        elif a == '-D':
            defs.append(next(it))
        elif a == '--sync':
            with open(next(it)) as f:
                sync = [l.strip() for l in f if l.strip() and not l.startswith('#')]
        elif a == '--keep':
            keep = True
        else:
            rest.append(a)
    if len(rest) != 2:
        print(__doc__)
        return 2
    for w in run(rest[0], rest[1], incs, defs, sync, keep=keep):
        print(w, file=sys.stderr)
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
