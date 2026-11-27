# SPDX-License-Identifier: GPL-3.0-or-later
"""Coverage map and report (docs/94-phase1.md WP5; exit criteria X1, X2, X5).

Usage: python -I tools/re/coverage.py <program or directory>... [--gaps] [--data [N]] [--unresolved] [--tsv]

Runs the analysis of tools/re/cfg.py on each program (for a directory: every *.EXE and *.OVL in it) and reports:
  * X1: code bytes by class (insn, body, table, pad, data, lib, unknown) and data bytes by evidence (cfg.DATA_WHY);
    --gaps lists the unknown runs with their first bytes;
  * provisional data: runs whose evidence is weaker than an exact operand ('extent', 'offset', 'between',
    'unreached'). A run whose bytes decode linearly as plausible code ending in a return or jump, or that holds a
    'push bp / mov bp,sp' prologue, is flagged 'code?': the places to look at first when a replay or the rebuild
    disagrees. --data lists the runs of N bytes or more (default 16) and the flagged ones;
  * X2: indirect jumps and calls without a target set (--unresolved lists them);
  * X5: relocated segment words in code that lie in no instruction, table or data item.
--tsv prints one summary row per program instead.
"""
import collections, glob, hashlib, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from image import Program  # noqa: E402
import cfg  # noqa: E402

PROVISIONAL = ('extent', 'offset', 'between', 'unreached')
JUMPS = cfg.RETURNS | {cfg.X.X86_INS_JMP, cfg.X.X86_INS_LJMP}


class Report:
    def __init__(self, path):
        self.p = p = Program(path)
        self.sha1 = hashlib.sha1(p.data).hexdigest()
        self.a = a = cfg.analyse(p)
        self.cov = a.coverage()
        self.total = sum(self.cov.values())
        self.why = collections.Counter()
        self.runs = []                                  # (space, start, end, evidence, looks like code)
        self.fixups = collections.Counter()             # class name of each relocated segment word in code
        self.unattributed = []                          # (space, offset, class)
        for space, lo, hi in a.code_ranges():
            c, w = a.cls[space], a.why[space]
            k = lo
            while k < hi:
                if c[k] != cfg.DATA:
                    k += 1
                    continue
                s, why = k, w[k]
                while k < hi and c[k] == cfg.DATA and w[k] == why:
                    k += 1
                name = cfg.DATA_WHY[why]
                self.why[name] += k - s
                if name in PROVISIONAL:
                    cs = p.code_seg_of(s) if space == 'r' else int(space[1:], 16)
                    run = a.plausible(space, s, k, cs)
                    self.runs.append((space, s, k, name, bool(run) and run[-1].id in JUMPS
                                      or b'\x55\x8b\xec' in p.space_bytes(space)[s:k]))
            for at in p.fixup_sites(space):
                if lo <= at < hi:
                    name = 'operand' if c[at] == cfg.BODY else cfg.CLASS_NAMES[c[at]]
                    self.fixups[name] += 1
                    if name not in ('operand', 'table', 'data', 'lib'):
                        self.unattributed.append((space, at, name))
        self.unresolved = a.unresolved()

    def pct(self, n):
        return 100.0 * n / self.total if self.total else 0.0

    def text(self, gaps=False, data=None, unresolved=False):
        p, a, cov = self.p, self.a, self.cov
        out = ['%s %s: code bytes %d, unknown %d (%.2f%%)' % (p.name, self.sha1[:8], self.total,
                                                            cov[cfg.UNKNOWN], self.pct(cov[cfg.UNKNOWN]))]
        out.append('  classes: ' + ', '.join('%s %d (%.1f%%)' % (cfg.CLASS_NAMES[k], v, self.pct(v))
                                             for k, v in sorted(cov.items()) if k != cfg.UNKNOWN))
        out.append('  data by evidence: ' + ', '.join('%s %d' % (n, self.why[n]) for n in cfg.DATA_WHY
                                                      if self.why[n]))
        prov = sum(e - s for _sp, s, e, _w, _c in self.runs)
        code = [r for r in self.runs if r[4]]
        out.append('  provisional data: %d runs, %d bytes; decoding as code: %d runs, %d bytes' % (
            len(self.runs), prov, len(code), sum(e - s for _sp, s, e, _w, _c in code)))
        out.append('  unresolved indirect: %d' % len(self.unresolved))
        out.append('  segment words in code: %d (%s), unattributed %d' % (
            sum(self.fixups.values()), ', '.join('%s %d' % kv for kv in sorted(self.fixups.items())),
            len(self.unattributed)))
        for sp, at, name in self.unattributed:
            out.append('    unattributed %s %s' % (p.fmt(sp, at), name))
        raw = lambda sp, o, n: p.space_bytes(sp)[o:o + n].hex()
        if gaps:
            for sp, s, e in a.gaps():
                out.append('  gap %s len %d: %s' % (p.fmt(sp, s), e - s, raw(sp, s, 16)))
        if data is not None:
            for sp, s, e, why, looks in self.runs:
                if e - s >= data or looks:
                    out.append('  data %s len %d %s%s: %s' % (p.fmt(sp, s), e - s, why, ' code?' if looks else '',
                                                             raw(sp, s, 16)))
        if unresolved:
            for sp, site, text in self.unresolved:
                out.append('  unresolved %s %s' % (p.fmt(sp, site), text))
        return '\n'.join(out)

    def row(self):
        cov = self.cov
        return '\t'.join(str(x) for x in (
            self.p.name, self.sha1[:8], self.total, cov[cfg.UNKNOWN], cov[cfg.DATA], cov[cfg.TABLE], cov[cfg.PAD],
            cov[cfg.LIB], sum(e - s for _sp, s, e, _w, _c in self.runs), len(self.unresolved),
            len(self.unattributed)))


TSV_HEAD = 'program\tsha1\tcode\tunknown\tdata\ttable\tpad\tlib\tprovisional\tunresolved\tsegwords_unattributed'


def programs(args):
    for a in args:
        if os.path.isdir(a):
            for f in sorted(glob.glob(os.path.join(a, '*'))):
                if f.upper().endswith(('.EXE', '.OVL')):
                    yield f
        else:
            yield a


def main(argv):
    data = None
    if '--data' in argv:
        k = argv.index('--data')
        data = 16
        if k + 1 < len(argv) and argv[k + 1].isdigit():
            data = int(argv.pop(k + 1))
    args = [a for a in argv if not a.startswith('--')]
    if '--tsv' in argv:
        print(TSV_HEAD)
    for path in programs(args):
        try:
            r = Report(path)
        except ValueError as e:
            print('skip %s: %s' % (path, e), file=sys.stderr)
            continue
        print(r.row() if '--tsv' in argv else r.text('--gaps' in argv, data, '--unresolved' in argv))


if __name__ == '__main__':
    main(sys.argv[1:])
