# SPDX-License-Identifier: GPL-3.0-or-later
"""Differential test of tools/port/lower16.py (docs/98-phase4.md N3): random integer expressions, evaluated by an
original Borland compiler in headless DOSBox-X and by the host compiler after lowering; the results must be equal.

Usage: python -I tools/port/probe16.py [--toolchain tcpp100|bcpp20] [--n 600] [--seed 1] [--keep]

The probe declares variables of every integer type with edge values, prints out((long)(e)) for each expression e,
and avoids what is undefined on the 8086 too (division by zero, -32768 / -1, shifts by 16 or more). Exit status 0
when every line agrees. Only our own probe runs in DOSBox-X.
"""
import os, random, shutil, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, '..', '..'))
sys.path[:0] = [HERE, os.path.join(ROOT, 'tools', 'build')]
import dosrun  # noqa: E402
import lower16  # noqa: E402
import native  # noqa: E402

VARS = [  # name, type, value
    ('c1', 'char', '-100'), ('c2', 'char', '127'), ('uc1', 'unsigned char', '200'), ('uc2', 'unsigned char', '255'),
    ('i1', 'int', '-32768'), ('i2', 'int', '-1'), ('i3', 'int', '30000'), ('i4', 'int', '7'), ('i5', 'int', '0'),
    ('u1', 'unsigned', '65535'), ('u2', 'unsigned', '40000'), ('u3', 'unsigned', '3'), ('u4', 'unsigned', '32768'),
    ('l1', 'long', '-100000L'), ('l2', 'long', '70000L'), ('l3', 'long', '-1L'),
    ('ul1', 'unsigned long', '4000000000UL'), ('ul2', 'unsigned long', '65536UL'),
]
CONSTS = ['0', '1', '7', '255', '256', '0x7FFF', '0x8000', '0xFFFF', '32767', '40000', '65535', '-1', '0x10000L',
          '100000L', '1u', '0xFFFFu', '3L', "'a'", '0xFF']
BIN = ['+', '-', '*', '&', '|', '^', '==', '!=', '<', '>', '<=', '>=', '&&', '||']


def isconst(e):
    return not any(ch.isalpha() and ch not in 'xXuUL' for ch in e.replace("'a'", ''))


def gen(rng, d):
    r = rng.random()
    if d <= 0 or r < 0.25:
        if rng.random() < 0.7:
            return rng.choice(VARS)[0]
        return rng.choice(CONSTS)
    r = rng.random()
    if r < 0.55:
        a, b = gen(rng, d - 1), gen(rng, d - 1)
        if isconst(a) and isconst(b):       # Turbo C++ refuses constant expressions that overflow
            a = rng.choice(VARS)[0]
        return '(%s %s %s)' % (a, rng.choice(BIN), b)
    if r < 0.65:
        return '(%s %s %d)' % (gen(rng, d - 1), rng.choice(['<<', '>>']), rng.randrange(0, 16))
    if r < 0.75:
        div = rng.choice(['3', '7', 'i4', 'u3', '-3', '100', 'c2', 'uc1', 'l2', '0x100', 'u2'])
        a = gen(rng, d - 1)
        if isconst(a):
            a = rng.choice(VARS)[0]
        return '(%s %s %s)' % (a, rng.choice(['/', '%']), div)
    if r < 0.85:
        a = gen(rng, d - 1)
        if isconst(a):
            a = rng.choice(VARS)[0]
        return '(%s%s)' % (rng.choice(['-', '~', '!']), a)
    if r < 0.93:
        return '((%s)%s)' % (rng.choice(['char', 'unsigned char', 'int', 'unsigned', 'long', 'unsigned long']),
                             gen(rng, d - 1))
    return '(%s ? %s : %s)' % (gen(rng, d - 1), gen(rng, d - 1), gen(rng, d - 1))


def probe_source(n, seed):
    rng = random.Random(seed)
    lines = ['extern void out(long v);']
    for name, t, v in VARS:
        lines.append('%s %s = %s;' % (t, name, v))
    exprs = []
    while len(exprs) < n:
        e = gen(rng, 3)
        exprs.append(e)
    # statements in chunks: Turbo C++ limits a function's size
    for k in range(0, n, 100):
        lines.append('void p%d(void) {' % (k // 100))
        for e in exprs[k:k + 100]:
            lines.append('    out((long)(%s));' % e)
        lines.append('}')
    lines.append('void probe(void) {')
    for k in range(0, n, 100):
        lines.append('    p%d();' % (k // 100))
    lines.append('}')
    # compound assignments and switches
    lines.append('void q(void) { int a; unsigned b; long c; char d;')
    rng2 = random.Random(seed + 1)
    nq = 0
    for k in range(200):
        t = rng2.choice(['a', 'b', 'c', 'd'])
        op = rng2.choice(['+=', '-=', '*=', '&=', '|=', '^=', '<<=', '>>=', '/=', '%='])
        rhs = rng2.choice(['3', 'u2', 'i3', 'uc2', 'l2', '0xFFFF', '-7', 'c2']) if op not in ('<<=', '>>=') else \
            str(rng2.randrange(0, 16))
        if t == 'd' and rhs == 'uc2':
            rhs = 'c2'                      # Turbo C++ 1.00: "Irreducible expression tree"
        if op in ('/=', '%=') and t in ('a', 'd') and rhs in ('u2', '0xFFFF', 'l2'):
            continue                        # a signed target, an unsigned or long division: lower16 warns
        lines.append('    a = i3; b = u2; c = l1; d = c1; %s %s %s; out((long)%s);' % (t, op, rhs, t))
        nq += 1
    lines.append('    switch (i2) { case 0xFFFF: out(1L); break; default: out(2L); }')
    lines.append('    switch (u1) { case -1: out(3L); break; default: out(4L); }')
    lines.append('}')
    return '\n'.join(lines) + '\n', exprs, nq


MAIN_DOS = '''#include <stdio.h>
extern void probe(void);
extern void q(void);
void out(long v) { printf("%ld\\n", v); }
int main(void) { probe(); q(); return 0; }
'''
MAIN_HOST = '''#include <stdio.h>
extern void probe(void);
extern void q(void);
void out(int v) { printf("%d\\n", v); }
int main(void) { probe(); q(); return 0; }
'''


def main(argv):
    tc = 'tcpp100'
    n, seed, keep = 600, 1, False
    it = iter(argv)
    for a in it:
        if a == '--toolchain':
            tc = next(it)
        elif a == '--n':
            n = int(next(it))
        elif a == '--seed':
            seed = int(next(it))
        elif a == '--keep':
            keep = True
    work = os.path.join(ROOT, 'build', 'port', 'probe16-%s-%d' % (tc, seed))
    if os.path.isdir(work):
        shutil.rmtree(work)
    os.makedirs(work)
    src, exprs, nq = probe_source(n, seed)
    with open(os.path.join(work, 'PROBE.C'), 'w', newline='\r\n') as f:
        f.write(src)
    with open(os.path.join(work, 'PMAIN.C'), 'w', newline='\r\n') as f:
        f.write(MAIN_DOS)
    cc = {'tcpp100': 'TCC', 'bcpp20': 'BCC'}[tc]
    flags = '-ml -O' if tc == 'tcpp100' else '-ml -O -G'
    log = dosrun.run(work, tc, [r'%s %s -ID:\INCLUDE -LD:\LIB -ePROBE.EXE PMAIN.C PROBE.C' % (cc, flags),
                                'PROBE.EXE'], timeout=300)
    parts = dosrun.split(log, 2)
    dos = parts[1].split()
    if not dos:
        print(parts[0])
        return 1
    # host
    lowered = os.path.join(work, 'probe_l.c')
    warns = lower16.run(os.path.join(work, 'PROBE.C'), lowered, [], [], keep=keep)
    for w in warns:
        print(w)
    with open(os.path.join(work, 'hmain.c'), 'w') as f:
        f.write(MAIN_HOST)
    exe = os.path.join(work, 'probe_host.exe')
    native.compile_exe([lowered, os.path.join(work, 'hmain.c')], exe, extra=['-w'])
    host = subprocess.run([exe], capture_output=True, text=True).stdout.split()
    bad = 0
    total = n + nq + 2
    if len(dos) != total or len(host) != total:
        print('probe16: %d lines from DOS, %d from the host, %d expected' % (len(dos), len(host), total))
        bad += 1
    for k, (a, b) in enumerate(zip(dos, host)):
        if a != b:
            bad += 1
            if bad <= 20:
                what = exprs[k] if k < n else 'q() line %d' % (k - n)
                print('differs: %s: DOS %s, host %s' % (what, a, b))
    print('probe16 %s seed %d: %d of %d differ' % (tc, seed, bad, total))
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
