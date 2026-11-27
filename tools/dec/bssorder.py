# SPDX-License-Identifier: GPL-3.0-or-later
"""The order the Borland compilers give a module's uninitialised globals (docs/97-phase3.md WP7).

Usage: python -I tools/dec/bssorder.py [--tc tcpp100|bcpp20|bcpp31] <name>...
                                               the order the compiler gives these, defined in this order
       python -I tools/dec/bssorder.py [--tc ...] --check <name>...
                                               are these, in the original's order, in the compiler's order?
       python -I tools/dec/bssorder.py [--tc ...] --fit <name> <lo> <hi> [<word>...]
                                               names built from the words with a hash in lo..hi

TCC 1.00 and BCC 2.0 lay out _BSS by walking their identifier hash table, bucket 0 to 1023, each bucket's symbols
in the order they were defined. The hash, with n = strlen(name) (the C name, no underscore):

    n == 1:  the character, sign-extended
    n >= 2:  (k << 6) + word(name[0..1]) + (word(name[n-2..n-1]) << 3), masked to 10 bits,
             k = n for TCC 1.00 (TCC.EXE file offset 2a5c4), n + 1 for BCC 2.0 (BCC.EXE 44c49: it counts the NUL)

word() is the little-endian 16-bit word, so name[n-1] only reaches bit 11 and drops out, and the characters between
name[1] and name[n-2] take no part. So a name decides its place by its length, its first two characters and its
second-last. Checked against test compiles: 56 for TCC 1.00, 9 for BCC 2.0, every one exact.

BCC 3.1 lays them out in reverse definition order (the same 9 compiles).
"""
import sys


def tc_hash(name, toolchain='tcpp100'):
    if toolchain not in ('tcpp100', 'bcpp20'):
        raise ValueError('BSS order of %s not modelled' % toolchain)
    b = name.encode('latin-1')
    n = len(b)
    if n == 1:
        return b[0] if b[0] < 128 else b[0] - 256
    w0 = b[0] | b[1] << 8
    w1 = b[n - 2] | b[n - 1] << 8
    if toolchain == 'bcpp20':
        n += 1                                  # BCC 2.0 counts the NUL (file offset 44c49)
    return ((n << 6) + w0 + (w1 << 3)) & 0x3FF


def order(names, toolchain='tcpp100'):
    """The compiler's _BSS order of names defined in this order."""
    if toolchain == 'bcpp31':
        return list(reversed(names))
    return sorted(names, key=lambda x: (tc_hash(x, toolchain), names.index(x)))


def check(names, toolchain='tcpp100'):
    """[(a, b, hash a, hash b)] for each neighbour pair out of order, names given in the wanted order and defined
    in it (BCC 3.1: define them in reverse; nothing to check)."""
    if toolchain == 'bcpp31':
        return []
    out = []
    for a, b in zip(names, names[1:]):
        ha, hb = tc_hash(a, toolchain), tc_hash(b, toolchain)
        if ha > hb:
            out.append((a, b, ha, hb))
    return out


def fit(base, lo, hi, words=(), toolchain='tcpp100', limit=40):
    """Names from base and the words (base, base+word, word+base, camel-cased) with a hash in lo..hi."""
    cands = [base]
    for w in words:
        cap = w[:1].upper() + w[1:]
        cands += [base + cap, w + base[:1].upper() + base[1:], base + '_' + w, base + w]
    for k in range(2, 10):
        cands.append(base + str(k))
    seen, out = set(), []
    for c in cands:
        if c in seen:
            continue
        seen.add(c)
        h = tc_hash(c, toolchain)
        if lo <= h <= hi:
            out.append((h, c))
    return sorted(out)[:limit]


def main(argv):
    tc = 'tcpp100'
    if '--tc' in argv:
        i = argv.index('--tc')
        tc = argv[i + 1]
        argv = argv[:i] + argv[i + 2:]
    if not argv:
        print(__doc__)
        return 2
    if tc == 'bcpp31':
        print('BCC 3.1: reverse definition order')
        return 0
    if argv[0] == '--check':
        names = argv[1:]
        for n in names:
            print('  %-24s %4d' % (n, tc_hash(n, tc)))
        bad = check(names, tc)
        for a, b, ha, hb in bad:
            print('out of order: %s (%d) before %s (%d)' % (a, ha, b, hb))
        return 1 if bad else 0
    if argv[0] == '--fit':
        for h, c in fit(argv[1], int(argv[2], 0), int(argv[3], 0), argv[4:], tc):
            print('  %4d %s' % (h, c))
        return 0
    for n in order(argv, tc):
        print('  %-24s %4d' % (n, tc_hash(n, tc)))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
